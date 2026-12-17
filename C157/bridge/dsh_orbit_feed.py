#!/usr/bin/env python3
"""DSH -> Orbit C157 feeder (reference implementation, v1).

Turns DSH `--json` NDJSON (stdin) or the plugin TCP stream (127.0.0.1:9080)
into the producer-agnostic `O2` frames that orbit.py and the flashed P4
firmware already understand. No DSH source change and no firmware reflash
needed for display-only operation.

Usage:
  dsh headless --json "<task>" 2>/dev/null | python3 dsh_orbit_feed.py --source stdin
  python3 dsh_orbit_feed.py --source tcp --tcp-port 9080
  python3 dsh_orbit_feed.py --demo --no-orbit          # self test, no board needed

Control page (local only): http://127.0.0.1:9081/state and POST /control.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import socket
import sys
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE_CODE = {"run": 0, "wait": 1, "done": 2, "fail": 3,
              "paused": 4, "stopped": 5, "idle": 6}
STATE_PRIORITY = {"run": 0, "fail": 1, "wait": 2, "paused": 3,
                  "stopped": 4, "done": 5, "idle": 6}
TOOL_ACTIVITY = [
    ("todo_write", 5), ("web_", 6), ("mcp_", 4), ("subagent", 1),
    ("bash", 2), ("terminal", 2), ("execute_code", 2), ("shell", 2),
    ("write", 3), ("edit", 3), ("patch", 3), ("read", 1), ("grep", 1),
    ("glob", 1), ("skill", 1),
]
FAIL_REASONS = ("error", "abort", "reject", "unavailable", "interrupted", "failed")
DONE_REASONS = ("completed", "done", "success", "ok")


def activity_for(tool: str | None) -> int:
    name = (tool or "").lower()
    for prefix, code in TOOL_ACTIVITY:
        if name.startswith(prefix) or name == prefix:
            return code
    return 1


def reason_status(reason) -> str:
    if reason is None:
        return "done"
    if isinstance(reason, dict):
        reason = reason.get("kind", "")
    text = str(reason).lower()
    if any(word in text for word in FAIL_REASONS):
        return "fail"
    if any(word in text for word in DONE_REASONS):
        return "done"
    return "done" if not text else "wait"


class Feeder:
    def __init__(self, base: str, client: str, poll: float, stall: float,
                 use_orbit: bool, control_cb=None, emit_final: bool = True):
        self.base = base.rstrip("/")
        self.client = client
        self.poll = poll
        self.stall = stall
        self.use_orbit = use_orbit
        self.control_cb = control_cb
        # With `--json`, stdout no longer carries the final answer. Pass it through
        # so the existing WeChat bridge still gets its reply.
        self.emit_final = emit_final
        self.token: str | None = None
        self.session: str | None = None
        self.seq = 0
        self.default_sid = "session-live"
        self.jobs: dict[str, dict] = {}
        self.lock = threading.RLock()
        self.events: queue.Queue = queue.Queue(maxsize=4096)
        self.controls: queue.Queue = queue.Queue(maxsize=256)
        self.inbox: queue.Queue = queue.Queue(maxsize=256)
        self.log = lambda *a: print(*a, file=sys.stderr, flush=True)
        if use_orbit:
            self._fetch_token()

    # ---------- orbit.py HTTP relay ----------
    def _fetch_token(self) -> None:
        try:
            req = urllib.request.Request(self.base + "/", headers={"Host": "127.0.0.1:8765"})
            html = urllib.request.urlopen(req, timeout=3).read().decode("utf-8", "replace")
            # orbit.py:114-115 replaces `/*LOCAL_TOKEN*/null` with json.dumps(token),
            # yielding `const localToken="<random>";` in the served page.
            m = re.search(r'const localToken\s*=\s*"([^"]+)"', html)
            self.token = m.group(1) if m else None
            if not self.token:
                # Last resort: ask orbit.py itself is impossible; report and run read-only.
                self.log("[orbit] token 未从页面解析到，将以 --no-orbit 方式运行")
        except Exception as exc:  # noqa: BLE001
            self.log(f"[orbit] 无法连接 {self.base}: {exc}")
        if self.token:
            self.log("[orbit] token 已获取")

    def _post(self, lines: list[str]) -> list[str]:
        if not self.token:
            return []
        body = json.dumps({"client": self.client, "session": self.session,
                           "lines": lines}).encode()
        req = urllib.request.Request(
            self.base + "/exchange", data=body, method="POST",
            headers={"Content-Type": "application/json", "Host": "127.0.0.1:8765",
                     "Origin": self.base, "X-Orbit": self.token})
        try:
            with urllib.request.urlopen(req, timeout=3) as resp:
                data = json.loads(resp.read())
        except Exception as exc:  # noqa: BLE001
            self.log(f"[orbit] POST 失败: {exc}")
            return []
        if data.get("busy"):
            self.log("[orbit] 另一个看板占着 owner 槽（关掉浏览器 Orbit.html 标签页）")
            return []
        self.session = data.get("session")
        return data.get("lines", [])

    # ---------- event model ----------
    def _job(self, sid: str) -> dict:
        with self.lock:
            if sid not in self.jobs:
                self.jobs[sid] = {
                    "session": sid, "state": "idle", "turn": 0, "step": 0,
                    "done": 0, "total": 0, "calls": set(), "activity": 0,
                    "text": "", "reason": None, "updated": time.time(),
                }
            return self.jobs[sid]

    def on_event(self, obj: dict) -> None:
        if not isinstance(obj, dict):
            return
        # Native --json only puts sessionId on its opening `session` event;
        # every later event must attach to that same job.
        sid = str(obj.get("sessionId") or self.default_sid)
        etype = obj.get("type") or obj.get("kind") or ""
        if etype in ("session", "hello") and obj.get("sessionId"):
            self.default_sid = sid
        job = self._job(sid)
        job["updated"] = time.time()
        with self.lock:
            if etype in ("session", "hello"):
                job["state"] = "idle"
            elif etype == "status":
                phase = obj.get("phase", "")
                if obj.get("turn"):
                    job["turn"] = obj["turn"]
                if obj.get("step"):
                    job["step"] = obj["step"]
                    job["total"] = max(job["total"], obj["step"])
                if phase == "turn_end":
                    job["reason"] = obj.get("reason")
                    job["state"] = reason_status(obj.get("reason"))
                    job["activity"] = 8 if job["state"] == "done" else 9
                elif phase in ("step_start", "step_end", "turn_start"):
                    job["state"] = "run"
                    job["activity"] = 1
            elif etype == "tool_call":
                cid = obj.get("callId")
                if cid:
                    job["calls"].add(str(cid))
                job["activity"] = activity_for(obj.get("tool"))
                if job["state"] in ("idle", "wait"):
                    job["state"] = "run"
                job["text"] = str(obj.get("tool") or "")[:120]
            elif etype == "tool_result":
                if obj.get("status") == "error" or obj.get("isError"):
                    job["state"] = "fail"
                    job["activity"] = 9
            elif etype in ("text", "thinking"):
                job["activity"] = 1
                job["text"] = str(obj.get("text") or "")[:120]
            elif etype == "plan":
                progress = obj.get("progress") or {}
                job["done"] = int(progress.get("done") or 0)
                job["total"] = int(progress.get("total") or 0)
                job["activity"] = 5
            elif etype == "approval":
                approval = obj.get("approval") or {}
                outcome = approval.get("outcome", "asked")
                job["text"] = str(approval.get("toolName") or "等待审批")[:120]
                if outcome in ("asked", None):
                    job["state"] = "wait"
                    job["activity"] = 10
                elif outcome in ("rejected", "unavailable", "cancelled"):
                    job["state"] = "fail"
                    job["activity"] = 9
                else:
                    job["state"] = "run"
                    job["activity"] = 1
            elif etype == "job":
                job["activity"] = 2
                if obj.get("jobId"):
                    job["text"] = str(obj["jobId"])[:120]
                if obj.get("status") in ("completed",):
                    job["state"] = "done"
                elif obj.get("status") in ("failed", "killed"):
                    job["state"] = "stopped" if obj["status"] == "killed" else "fail"
                else:
                    job["state"] = "run"
            elif etype in ("error", "stall"):
                job["state"] = "fail" if etype == "error" else "wait"
                job["activity"] = 9 if etype == "error" else 10
                job["text"] = str(obj.get("message") or "长时间无事件")[:120]
            elif etype == "final":
                job["state"] = reason_status(obj.get("reason"))
                job["activity"] = 8 if job["state"] == "done" else 9
                job["text"] = str(obj.get("text") or "")[:120]
                if self.emit_final and obj.get("text"):
                    print(obj["text"], flush=True)

    def on_control(self, obj: dict) -> None:
        if not isinstance(obj, dict):
            return
        sid = str(obj.get("sessionId") or "session-live")
        job = self._job(sid)
        action = str(obj.get("action") or "")
        with self.lock:
            if action == "cancel":
                job["state"] = "stopped"
            elif action == "pause_goal":
                job["state"] = "paused"
            elif action == "resume_goal":
                job["state"] = "run"
            elif action in ("approve", "deny"):
                job["state"] = "run" if action == "approve" else "fail"
                path = "/opt/data/.orbit-m5/decisions.jsonl"
                try:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps({
                            "ts": int(time.time() * 1000), "sessionId": sid,
                            "approvalId": obj.get("approvalId"),
                            "outcome": "allowed-once" if action == "approve" else "rejected",
                        }, ensure_ascii=False) + "\n")
                except OSError as exc:
                    self.log(f"[control] 决策写入失败: {exc}")
        if self.control_cb:
            try:
                self.control_cb(obj)
            except Exception as exc:  # noqa: BLE001
                self.log(f"[control] callback: {exc}")
        self.log(f"[control] {action} -> {sid}")

    def on_device(self, line: str) -> None:
        m = re.fullmatch(r"ORBIT (\d+) (\d+)", line.strip())
        if not m:
            return
        op, index = int(m.group(1)), int(m.group(2))
        if op == 4:
            self.log(f"[device] slot {index} 请求打开电脑详情 -> http://127.0.0.1:9081/control")
        elif 5 <= op <= 9:
            action = {5: "cancel", 6: "approve", 7: "deny",
                      8: "pause_goal", 9: "resume_goal"}[op]
            candidates = self._slots()
            sid = candidates[index]["session"] if index < len(candidates) else "session-live"
            self.on_control({"action": action, "sessionId": sid, "source": "device"})

    # ---------- O2 projection ----------
    def _slots(self) -> list[dict]:
        with self.lock:
            return sorted(self.jobs.values(),
                          key=lambda j: (STATE_PRIORITY.get(j["state"], 6), -j["updated"]))[:8]

    def o2_line(self) -> str:
        now = time.time()
        slots = self._slots()
        rows = []
        for job in slots:
            with self.lock:
                state = job["state"]
                activity = job["activity"]
                if state == "run" and now - job["updated"] > self.stall:
                    state = "wait"
                    activity = 10
                rows.append(",".join(str(x) for x in (
                    STATE_CODE.get(state, 6),
                    min(job["done"], 999), min(job["total"], 999),
                    min(len(job["calls"]), 99999), min(activity, 10))))
        self.seq = self.seq + 1 if self.seq < 99999999 else 10
        return f"O2 {self.seq} {len(rows)} " + " ".join(rows)

    def tick(self) -> None:
        while True:
            try:
                while True:
                    self.on_event(self.events.get_nowait())
            except queue.Empty:
                pass
            try:
                while True:
                    self.on_control(self.controls.get_nowait())
            except queue.Empty:
                pass
            line = self.o2_line()
            if self.use_orbit and self.token:
                for incoming in self._post([line]):
                    self.inbox.put(incoming)
            else:
                self.log("[O2]", line)
            while True:
                try:
                    self.on_device(self.inbox.get_nowait())
                except queue.Empty:
                    break
            time.sleep(self.poll)


# ---------- input adapters ----------
def stdin_reader(feeder: Feeder) -> None:
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            feeder.events.put(json.loads(raw))
        except json.JSONDecodeError:
            feeder.log("[stdin] 跳过非 JSON 行:", raw[:80])


def tcp_server(feeder: Feeder, host: str, port: int) -> None:
    def serve(conn: socket.socket) -> None:
        feeder.log(f"[tcp] 插件已连接 {conn.getpeername()}")
        buf = b""
        with conn:
            while True:
                try:
                    chunk = conn.recv(65536)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    try:
                        obj = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if obj.get("kind") == "control":
                        feeder.controls.put(obj)
                        conn.sendall((json.dumps({"v": 1, "kind": "ack",
                                                  "id": obj.get("id"), "ok": True}) + "\n").encode())
                    else:
                        feeder.events.put(obj)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((host, port))
        srv.listen(8)
        feeder.log(f"[tcp] listening {host}:{port}")
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=serve, args=(conn,), daemon=True).start()


def demo_events(feeder: Feeder) -> None:
    script = [
        {"type": "session", "sessionId": "session-demo", "cwd": "/opt/data"},
        {"type": "status", "phase": "turn_start", "turn": 1},
        {"type": "status", "phase": "step_start", "turn": 1, "step": 1},
        {"type": "plan", "progress": {"done": 0, "total": 3}},
        {"type": "tool_call", "callId": "c1", "tool": "web_search"},
        {"type": "tool_result", "callId": "c1", "status": "completed"},
        {"type": "approval", "approval": {"id": "a1", "outcome": "asked",
                                          "toolName": "bash"}},
        {"type": "approval", "approval": {"id": "a1", "outcome": "allowed-once",
                                          "toolName": "bash"}},
        {"type": "tool_call", "callId": "c2", "tool": "bash"},
        {"type": "plan", "progress": {"done": 2, "total": 3}},
        {"type": "status", "phase": "step_start", "turn": 1, "step": 2},
        {"type": "status", "phase": "turn_end", "turn": 1, "reason": {"kind": "completed"}},
        {"type": "final", "sessionId": "session-demo", "reason": "completed", "text": "done"},
    ]
    for item in script:
        feeder.events.put(item)
        approval = item.get("approval") or {}
        # Hold the pending approval long enough for one 1 s tick to show WAIT.
        time.sleep(1.3 if approval.get("outcome") == "asked" else 0.25)


class ControlHTTP(BaseHTTPRequestHandler):
    feeder: Feeder

    def log_message(self, *args):  # keep stderr clean
        pass

    def do_GET(self):
        if self.path not in ("/state", "/control"):
            self.send_error(404)
            return
        with self.feeder.lock:
            jobs = [{k: (sorted(v) if k == "calls" else v) for k, v in j.items()}
                    for j in self.feeder.jobs.values()]
        body = json.dumps({"jobs": jobs}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/control":
            self.send_error(404)
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            obj = json.loads(self.rfile.read(n))
        except (ValueError, json.JSONDecodeError):
            self.send_error(400)
            return
        self.feeder.controls.put(obj)
        body = json.dumps({"ok": True, "id": obj.get("id")}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    ap = argparse.ArgumentParser(description="DSH events -> Orbit C157 O2 frames")
    ap.add_argument("--source", choices=("stdin", "tcp"), default="stdin")
    ap.add_argument("--bridge", default="http://127.0.0.1:8765")
    ap.add_argument("--tcp-host", default="127.0.0.1")
    ap.add_argument("--tcp-port", type=int, default=9080)
    ap.add_argument("--control-port", type=int, default=9081)
    ap.add_argument("--poll", type=float, default=1.0)
    ap.add_argument("--stall", type=float, default=90.0, help="秒；无新事件判为 wait")
    ap.add_argument("--no-orbit", action="store_true", help="只打印 O2，不连 orbit.py")
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()

    feeder = Feeder(args.bridge, "dsh-feed-" + uuid.uuid4().hex[:8],
                    args.poll, args.stall, not args.no_orbit)
    ControlHTTP.feeder = feeder
    httpd = ThreadingHTTPServer((args.tcp_host, args.control_port), ControlHTTP)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    feeder.log(f"[control] http://127.0.0.1:{args.control_port}/state")

    if args.demo:
        threading.Thread(target=demo_events, args=(feeder,), daemon=True).start()
        threading.Thread(target=feeder.tick, daemon=True).start()
        time.sleep(6)
        return 0
    if args.source == "stdin":
        threading.Thread(target=stdin_reader, args=(feeder,), daemon=True).start()
    else:
        threading.Thread(target=tcp_server,
                         args=(feeder, args.tcp_host, args.tcp_port), daemon=True).start()
    try:
        feeder.tick()
    except KeyboardInterrupt:
        feeder.log("[feed] 退出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
