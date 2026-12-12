#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DSH 实时事件 -> 归一化 -> (a) 本地 JSON 订阅口 (b) C157 O2 帧。

只读路径默认干跑：不刷机、不 kill 进程、不重启任何服务。
用法：
  python3 dsh_orbit_bridge.py --source session --dry-run      # 只推本地 8741
  python3 dsh_orbit_bridge.py --source jsonl --device          # 接真机 8732
  python3 dsh_orbit_bridge.py --source session --device --allow-control
"""
import argparse
import json
import os
import queue
import re
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
C157 = HERE.parent
sys.path.insert(0, str(C157))
import orbit  # noqa: E402  复用已验证的 TLS-PSK BoardServer / Link

NODE = "/opt/hermes/tools/node-26.12.1-linux-x64/bin/node"
SESSION_ROOT = Path(os.environ.get("DSH_HOME", "/opt/data/.dsh")) / "sessions"
JSONL_DEFAULT = Path("/opt/data/cache/dsh-run-events.jsonl")
CONTROL_FILE = Path("/opt/data/state/dsh-control.jsonl")
BUS_PORT = 8741
HEARTBEAT_S = 15

CAT = {
    "bash": 2, "command": 2, "command_execution": 2, "shell": 2,
    "fs": 3, "read": 3, "write": 3, "edit": 3, "file_change": 3,
    "tool": 4, "subagent": 4, "workflow": 4, "mcp_tool_call": 4,
    "todo": 5, "plan": 5, "skill": 5, "todo_list": 5,
    "web_search": 6, "web_fetch": 6, "search": 6,
    "text": 7, "assistant": 7, "agent_message": 7,
}
APPROVAL_TOOLS = {"ask_user", "ask_user_question", "user_question", "approval"}
APPROVAL_ERR = {"APPROVAL_REJECTED", "APPROVAL_CANCELLED", "APPROVAL_UNAVAILABLE"}
STATUS_NAME = {0: "RUN", 1: "WAIT", 2: "DONE", 3: "FAIL", 4: "PAUSED", 5: "CANCELLED", 6: "IDLE"}


def now_ms():
    return int(time.time() * 1000)


def canon(src, seq, ts, session, body):
    """归一到 v1 canonical 事件；只保留非 None 字段。"""
    e = {"v": 1, "src": src, "seq": seq, "ts": ts, "session": session}
    e.update({k: v for k, v in body.items() if v is not None})
    return e


def canon_from_jsonl(src_seq, obj):
    t = obj.get("type")
    b = {}
    if t == "session":
        return None  # 开场事件不带进度，忽略
    if t == "status":
        b.update(type="status", phase=obj.get("phase"), turn=obj.get("turn"),
                 step=obj.get("step"), reason=obj.get("reason"), usage=obj.get("usage"))
    elif t in ("text", "thinking"):
        b.update(type=t, text=obj.get("text"))
    elif t == "tool_call":
        b.update(type="tool_call", callId=obj.get("callId"), tool=obj.get("tool"),
                 input=obj.get("input"))
    elif t == "tool_result":
        b.update(type="tool_result", callId=obj.get("callId"),
                 status=obj.get("status"), error=obj.get("error"),
                 result=(obj.get("result") or "")[:400])
    elif t == "final":
        b.update(type="final", reason=obj.get("reason"), text=(obj.get("text") or "")[:400])
    else:
        return None
    return canon("jsonl", src_seq, now_ms(), obj.get("sessionId", ""), b)


def canon_from_v4(seq, obj):
    t = obj.get("type")
    if t not in {"turn/start", "turn/end", "step/start", "step/end", "tool/call",
                 "tool/result", "assistant/message", "job/registered", "job/settled",
                 "approval/policy", "permission/preset"}:
        return None
    d = obj.get("data") or {}
    b = {"type": t.replace("/", "_")}
    for k in ("turn", "step", "callId", "name", "arguments", "status", "cause",
              "reason", "policy", "preset", "jobId"):
        if k in d:
            if k == "name":
                b["tool"] = d[k]
            elif k == "arguments":
                b["input"] = d[k]
            else:
                b[k] = d[k]
    msg = d.get("message") or {}
    if msg:
        if msg.get("toolCallId"):
            b["callId"] = msg["toolCallId"]
        b["status"] = "error" if msg.get("isError") else "completed"
        b["error"] = d.get("error")
        parts = [c.get("text", "") for c in msg.get("content", []) if c.get("type") == "text"]
        b["text"] = "".join(parts)[:400]
    if t == "assistant/message":
        parts = [c.get("text", "") for c in (msg.get("content") or [])
                 if c.get("type") in ("text", "reasoning")]
        b["text"] = "".join(parts)[:400]
    return canon("session", seq, obj.get("time") or now_ms(), obj.get("id", ""), b)


class SessionState:
    def __init__(self, sid):
        self.id = sid
        self.status = 0
        self.turn = 0
        self.step = 0
        self.total = 0
        self.calls = 0
        self._calls = set()
        self.pending = {}       # callId -> 首次出现时间(s)
        self.jobs = set()
        self.cat = 0
        self.text = ""
        self.reason = None
        self.updated = time.monotonic()
        self.pinned = False

    def fold(self, e):
        t, ts = e.get("type"), time.monotonic()
        self.updated = ts
        if t == "status":
            ph = e.get("phase")
            if ph == "turn_start":
                self.status, self.turn, self.step, self.total = 0, e.get("turn", self.turn), 0, 0
                self.cat = 0
            elif ph == "step_start":
                self.status = 0
                self.step = e.get("step", self.step)
                self.total = max(self.total, self.step)
                self.cat = 4
            elif ph == "step_end":
                self.step = e.get("step", self.step)
            elif ph == "turn_end":
                self.reason = e.get("reason")
                if (self.reason or {}).get("kind") == "completed":
                    self.status, self.cat = 2, 8
                else:
                    self.status, self.cat = 3, 9
        elif t == "tool_call":
            cid = e.get("callId")
            if cid and cid not in self._calls:
                self._calls.add(cid)
                self.calls = len(self._calls)
            if cid:
                self.pending[cid] = ts
            tool = str(e.get("tool") or "").lower()
            self.cat = CAT.get(tool, 4)
            if any(a in tool for a in APPROVAL_TOOLS):
                self.status, self.cat = 1, 10
        elif t == "tool_result":
            cid = e.get("callId")
            self.pending.pop(cid, None)
            err = e.get("error") or {}
            if e.get("status") == "error":
                code = str(err.get("code") or "")
                self.status = 1 if code in APPROVAL_ERR else 3
                self.cat = 10 if code in APPROVAL_ERR else 9
        elif t in ("text", "final"):
            self.text = (e.get("text") or "")[:400]
            self.cat = 7
            if t == "final":
                self.status, self.cat = 2, 8
        elif t == "job_registered":
            self.jobs.add(e.get("jobId"))
        elif t == "job_settled":
            self.jobs.discard(e.get("jobId"))

        # 卡住：未结工具/后台任务 + 60s 无新事件
        if time.monotonic() - self.updated > 60 and (self.pending or self.jobs):
            self.status, self.cat = 3, 10

    def frame(self):
        return [self.status, min(self.step, 999), min(self.total, 999),
                min(self.calls, 99999), self.cat]

    def brief(self):
        return {"session": self.id, "status": STATUS_NAME.get(self.status, "IDLE"),
                "turn": self.turn, "step": self.step, "total": self.total,
                "calls": self.calls, "cat": self.cat, "text": self.text,
                "reason": self.reason, "updated": self.updated}


class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.sessions = {}
        self.order = []
        self.seq = 0

    def add(self, e):
        with self.lock:
            self.seq += 1
            e["seq"] = self.seq
            sid = e.get("session") or "unknown"
            st = self.sessions.get(sid)
            if not st:
                st = self.sessions[sid] = SessionState(sid)
                self.order.append(sid)
            if len(self.order) > 16:
                old = self.order.pop(0)
                self.sessions.pop(old, None)
            st.fold(e)
            return e, st

    def tasks(self):
        with self.lock:
            ids = sorted(self.order, key=lambda s: (not self.sessions[s].pinned,
                                                     -self.sessions[s].updated))
            return [self.sessions[s] for s in ids[:8]]

    def snapshot(self):
        return {"v": 1, "t": now_ms(), "tasks": [s.brief() for s in self.tasks()]}


class Bus(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, store, port=BUS_PORT):
        self.store = store
        self.clients = set()
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", port), BusHandler)

    def publish(self, line):
        with self.lock:
            for q in list(self.clients):
                try:
                    q.put_nowait(line)
                except queue.Full:
                    pass

    def handle_cmd(self, obj):
        """控制口：默认只记 dry-run；--allow-control 才落地。"""
        rec = {"t": now_ms(), "cmd": obj, "mode": CONTROL_MODE}
        CONTROL_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(CONTROL_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if ALLOW_CONTROL and obj.get("op") == "cancel":
            self._cancel(obj.get("session"))
        return {"ok": True, "cmd": obj.get("op"), "mode": CONTROL_MODE}

    @staticmethod
    def _cancel(sid):
        """保底硬停：按 task_id 里的 session id 匹配进程。仅显式授权时调用。"""
        p = Path("/opt/data/processes.json")
        try:
            rows = json.loads(p.read_text())
        except Exception:
            return
        for row in rows:
            if sid and sid not in str(row.get("task_id", "")):
                continue
            pid = row.get("pid")
            if pid and row.get("pid_scope") == "host":
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass

    def control(self, sid):
        """暂停/取消在 v1 只记控制意图；C3 插件落地后由它消费 CONTROL_FILE。"""
        self.handle_cmd({"op": "pause", "session": sid})


class BusHandler(socketserver.StreamRequestHandler):
    def handle(self):
        q = queue.Queue(256)
        with self.server.lock:
            self.server.clients.add(q)
        try:
            self.wfile.write(("HELLO " + json.dumps(self.server.store.snapshot()) + "\n").encode())
            self.wfile.flush()
            threading.Thread(target=self._writer, args=(q, self.wfile), daemon=True).start()
            threading.Thread(target=self._pings, args=(q,), daemon=True).start()
            while True:
                line = self.rfile.readline(65536)
                if not line:
                    break
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if obj.get("op") == "SUB":
                    continue  # v1 全量订阅，保留字段兼容
                if obj.get("op") in ("pause", "resume", "cancel", "approve"):
                    ans = self.server.handle_cmd(obj)
                    q.put("ACK " + json.dumps(ans) + "\n")
        except (OSError, ValueError):
            pass
        finally:
            with self.server.lock:
                self.server.clients.discard(q)

    @staticmethod
    def _writer(q, wfile):
        while True:
            line = q.get()
            try:
                wfile.write(line.encode("utf-8"))
                wfile.flush()
            except OSError:
                return

    def _pings(self, q):
        while True:
            time.sleep(HEARTBEAT_S)
            try:
                q.put("PING " + json.dumps({"t": now_ms()}) + "\n")
            except queue.Full:
                return


def tail_jsonl(path, store, bus, stop):
    seen = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    while not stop.is_set():
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines[seen:]:
            try:
                obj = json.loads(line)
            except Exception:
                continue
            seen += 1
            ev = canon_from_jsonl(len(lines), obj)
            if ev:
                publish(ev, store, bus)
        stop.wait(1)


def zstd_lines(path):
    code = (
        "const fs=require('fs'),z=require('zlib');"
        "process.stdout.write(z.zstdDecompressSync(fs.readFileSync(process.argv[1])));"
    )
    out = subprocess.run([NODE, "-e", code, str(path)], capture_output=True, timeout=10)
    if out.returncode:
        return []
    return out.stdout.decode("utf-8", "replace").splitlines()


def tail_sessions(store, bus, stop, max_age=900):
    offsets = {}
    while not stop.is_set():
        cutoff = time.time() - max_age
        for f in SESSION_ROOT.glob("*/*/session.v4.jsonl.zstd"):
            if f.stat().st_mtime < cutoff:
                continue
            try:
                lines = zstd_lines(f)
            except (OSError, subprocess.SubprocessError):
                continue
            # v4 只有首条 type=session 的记录带 id，其余事件不带；按文件记住它。
            sid = offsets.get((f, "sid"), "")
            if not sid:
                for line in lines[:3]:
                    try:
                        head = json.loads(line)
                    except Exception:
                        continue
                    if head.get("type") == "session" and head.get("id"):
                        sid = head["id"]
                        offsets[(f, "sid")] = sid
                        break
            start = offsets.get(f, 0)
            for line in lines[start:]:
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                ev = canon_from_v4(obj.get("seq", 0), obj)
                if ev:
                    ev["session"] = sid or obj.get("id") or "unknown"
                    publish(ev, store, bus)
            offsets[f] = len(lines)
        stop.wait(1)


def publish(ev, store, bus):
    ev, _ = store.add(ev)
    bus.publish("EVT " + json.dumps(ev, ensure_ascii=False) + "\n")


def device_loop(bus, store, stop, ip, key):
    link = orbit.Link()
    with orbit.BoardServer(ip, key, link) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"[device] TLS-PSK 8732 已监听 {ip}（等设备连接）", flush=True)
        seq = 0
        while not stop.is_set():
            tasks = store.tasks()
            if tasks and link.session:
                tasks[0].pinned = True
                seq += 1
                payload = "O2 " + str(seq % 100000000) + " " + str(len(tasks)) + " " + \
                          " ".join(",".join(str(x) for x in t.frame()) for t in tasks)
                try:
                    back = link.exchange({"client": "dsh-bridge",
                                          "session": link.session,
                                          "lines": [payload]})
                    for line in back.get("lines", []):
                        reply_device(line, tasks, link)
                except ValueError:
                    pass
            stop.wait(1)


def reply_device(line, tasks, link):
    m = re.fullmatch(r"ORBIT ([0-4]) ([0-7])", line)
    if not m:
        return
    op, idx = int(m.group(1)), int(m.group(2))
    if idx >= len(tasks):
        return
    t = tasks[idx]
    if op == 4:
        out = "D1 OK"
    else:
        tag = {0: "OK", 1: "WAIT", 2: "RUN", 3: "DONE", 4: "FAIL"}.get(
            t.status, "OK")
        out = "V1 " + tag
    with link.lock:
        try:
            link.outbox.put_nowait(out)
        except queue.Full:
            pass


def main():
    global ALLOW_CONTROL, CONTROL_MODE
    ap = argparse.ArgumentParser(description="DSH 事件 -> C157 看板桥接（只读默认干跑）")
    ap.add_argument("--source", choices=["jsonl", "session"], default="session")
    ap.add_argument("--jsonl", default=str(JSONL_DEFAULT))
    ap.add_argument("--device", action="store_true", help="启动 8732 TLS-PSK 设备口")
    ap.add_argument("--host", help="电脑局域网 IPv4（默认读 ~/.orbit-m5/address）")
    ap.add_argument("--port", type=int, default=BUS_PORT)
    ap.add_argument("--allow-control", action="store_true", help="允许真暂停/取消（默认干跑）")
    args = ap.parse_args()
    ALLOW_CONTROL = args.allow_control
    CONTROL_MODE = "applied" if ALLOW_CONTROL else "dry-run"

    store = Store()
    bus = Bus(store, args.port)
    threading.Thread(target=bus.serve_forever, daemon=True).start()
    print(f"[bus] 127.0.0.1:{args.port}  {CONTROL_MODE}", flush=True)

    stop = threading.Event()
    src = tail_jsonl if args.source == "jsonl" else tail_sessions
    src_args = (Path(args.jsonl), store, bus, stop) if args.source == "jsonl" else (store, bus, stop)
    threading.Thread(target=src, args=src_args, daemon=True).start()

    if args.device:
        ip = args.host or (orbit.STORE / "address").read_text().strip()
        key = (orbit.STORE / "pair.key").read_bytes()
        if len(key) != 32:
            raise SystemExit("配对密钥长度异常，先用 orbit.py --pair 配网")
        device_loop(bus, store, stop, orbit.choose_ip(ip), key)
    else:
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    stop.set()
    bus.shutdown()


if __name__ == "__main__":
    main()
