---
permalink: vault/09-projects/c157-验证落地/dsh-orbit-联动方案
title: DSH-Orbit-联动方案
type: note
---

# DSH ↔ C157 / Orbit 联动落地方案 v1

> 结论先说：**能接，而且不用改 DSH 源码、一期不用重刷 C157 固件。**
> Codex 的 Orbit 只有 `bridge/Orbit.html::parseFile()` 死绑 codex JSONL；
> `orbit.py` 和 P4 固件只认一串**生产者无关的 5 个整数**，完全可以喂 DSH 的事件。
> DSH 这边现成有两条可用的实时源：`dsh headless --json`（原生 NDJSON）和
> Cordis `session/event` 事件总线（全量 v4 事件，含审批/任务，用插件导出）。

---

## 0. 现状核对（都在这台机器上验证过）

| 项 | 实情 | 出处 |
|---|---|---|
| 微信任务链路 | 微信 → Hermes gateway → `dsh_bridge.sh` → `dsh headless "<任务>"`，**没有 `--json`，stderr 直接丢**，所以今天没有任何外部事件流 | `/opt/data/scripts/dsh_bridge.sh:16-20`；进程 `dsh headless …` |
| 会话落盘 | `session.v4.jsonl.zstd`，checksummed 连续 zstd frame；事件 `turn/start`、`step/start/end`、`tool/call/result`、`approval/policy`、`job/registered/settled`、`subagent/catalog`；当前会话 83 行已实测解压 | `/opt/data/.dsh/sessions/--opt-data--/session-ab52…/session.v4.jsonl.zstd`；`docs/subsystems/persistence.zh.md:341` |
| `--json` 原生流 | `dsh headless --json` 已实现，stdout 按行 JSON，commit-point 实时 | `dsh-headless/src/json-stream.ts:244-333` |
| 事件总线 | 持久事件不叫同名 Cordis 事件；要监听 `ctx.on('session/event', (session,event)=>…)`，按 `event.type` 分支。另有 `agent/*`、`tools/*`、`approval/request`、`job events` | `docs/user/develop/framework/events.zh.md:104-106` |
| 审批 | `approval/asked{id,toolName,callId?,reason?}` / `approval/decided{id,outcome}`；outcome 只有 `allowed-once/rejected/cancelled/unavailable`，fail-closed；answerer 是 `approval/request` waterfall 监听器 | `dsh-user-approval/lib/types/types.d.ts:26-52,81`；`docs/subsystems/approval.zh.md` |
| 控制 | 进程内 `Agent.cancel({kind:'user'},{keepInbox:true})`；`job.kill`；`goals.pause`；web profile 有 `POST /api/session/cancel`。**没有真正的"中途暂停再继续"** | `dsh-control-researcher` 报告；`docs/subsystems/goal.zh.md` |
| Orbit 桥 | `orbit.py` 只做 TLS-PSK(8732) + loopback HTTP(8765, `/exchange`) 中继，**零 Codex 逻辑** | `C157/orbit.py:8-10,101-134` |
| Orbit 帧 | 屏只收 `O2 <seq> <n> <state,done,total,calls,activity> …`，最多 8 槽；`H1` 心跳；状态 0run/1wait/2done/3fail/4paused/5stopped/6idle；活动 0-10 | `bridge/Orbit.html:462-466`；`main/orbit.cpp:11,14,443-505` |
| 固件能力 | live 模式下 Detail 页写死"任务由电脑管理，设备端仅查看"，暂停/取消按钮只在 demo 模式生效；能回传 op 0-4（语音/播报/静音/开详情） | `main/orbit.cpp:235-239,614-636,170-174` |
| 运行环境 | Python 3.14.9、`ssl.HAS_PSK=True`；`orbit.py` 当前**未运行**，`~/.orbit-m5` 不存在（还没配对） | 本机实测 |

---

## 1. 接口 A：DSH → 外部看板的实时事件流

### 1.1 首选：本机 TCP + NDJSON（插件推）

- 监听：`127.0.0.1:9080`，**只绑 loopback**，每行一个 JSON 对象（`\n` 结尾），UTF-8。
- 方向：DSH 插件 → 看板/桥接进程（事件）；看板 → DSH 插件（控制命令，见 §4）。
- 鉴权：文件 `/opt/data/.orbit-m5/dsh_stream.token`（0600），建连后第一帧必须是
  `{"kind":"hello","token":"<hex>"}`，否则服务端断开。
- 每个事件是一个"投影快照"，不是完整 transcript；**不推 system/user 正文**，避免隐私外泄。

信封 `orbit-dsh/v1`：

```json
{"v":1,"kind":"event","ts":1797066925872,"sessionId":"session-ab52…","jobId":null,
 "turn":1,"step":1,"type":"tool_call","phase":null,"status":"running",
 "activity":2,"callId":"chatcmpl-tool-…","tool":"bash","progress":{"done":2,"total":7},
 "approval":null,"reason":null,"text":"bash -lc …","truncated":false}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `v` | int | 固定 1 |
| `kind` | str | `event` / `ack` / `control`（控制见 §4） |
| `ts` | int | 毫秒 epoch，取 DSH 事件 `time` |
| `sessionId` | str | `session-<uuid>`，来自 `session` 头；多任务时用它分槽 |
| `jobId` | str\|null | `job/registered.jobId`（`<kind>-<16hex>`） |
| `turn`/`step` | int\|null | 当前轮次/步骤 |
| `type` | str | 下表枚举 |
| `phase` | str\|null | `turn_start/step_start/step_end/turn_end` |
| `status` | str | `running/wait/done/fail/idle/paused/stopped` |
| `activity` | int | 0-10，直接对到固件 `tags[]` |
| `callId`/`tool` | str\|null | 工具调用标识/名称 |
| `progress` | obj\|null | `{done,total}`，来自 `todo/write` 或 `step` 推算 |
| `approval` | obj\|null | `{id,outcome,toolName,reason}`，仅审批事件 |
| `reason` | str\|null | `turn/end.reason.kind` / 终止原因 |
| `text` | str\|null | **截断到 120 字**的一步摘要，只给 PC 看板，不上屏 |
| `truncated` | bool | 文本/字段被截断标记 |

v4 事件 → 投影映射（插件里就是 `switch(event.type)`）：

| v4 `event.type` | `type` | `status` | `activity` | 备注 |
|---|---|---|---|---|
| `session` | `session` | idle | 0 | 建槽，带 `cwd` |
| `turn/start` | `status` | running | 1 | `phase=turn_start` |
| `step/start` | `status` | running | 1 | `phase=step_start`，step+1 |
| `assistant/message` | `text` | running | 1 | 取 text 首块，120 字 |
| `tool/call` | `tool_call` | running | 按工具 | 见下表 |
| `tool/result` | `tool_result` | running/fail | 同上 | `isError` → fail |
| `step/end` | `status` | running | 1 | `phase=step_end`，累计 usage |
| `todo/write` | `plan` | running | 5 | 解析 `{done,total}` |
| `approval/asked` | `approval` | **wait** | 10 | 等 `approval/decided` 配对；配对后写回 |
| `approval/decided` | `approval` | running/fail | 1 | `outcome=unavailable` → fail |
| `job/registered` | `job` | running | 2 | 带 jobId/label |
| `job/settled` | `job` | done/fail | 2 | `status=killed` → stopped |
| `turn/end` | `status` | done/fail | 8/9 | `reason.kind` 判定 |
| `error` / `agent/error` | `error` | fail | 9 | 异常 |
| 90s 无新事件且仍 running | `stall` | **wait** | 10 | "卡住"启发式，不误报为 fail |

工具名 → `activity`（固件 `tags[]` 下标）：
`bash/terminal/execute_code → 2 执行命令`；`read/write/edit/patch → 3 修改文件`；
`web_search/web_fetch → 6 搜索资料`；`mcp_* → 4 调用工具`；`todo_write → 5 更新计划`；
`subagent → 1 分析任务`；其它 → 1；等待事件 → 10。

### 1.2 兜底：不改任何代码的 `--json` 流

改 `dsh_bridge.sh` 一行，把 `dsh headless "$Q"` 改成 `dsh headless --json "$Q"`，stdout 就是 NDJSON。
已核实的原生事件（源码 `dsh-headless/src/json-stream.ts:260-327`）：

```
{"type":"session","sessionId":"…","cwd":"…"}
{"type":"status","phase":"turn_start"|"step_start"|"step_end"|"turn_end","turn":n,"step":m,"reason":…,"usage":…}
{"type":"thinking"|"text","text":"…"}          // step 提交时到达，不是逐 token
{"type":"tool_call","callId":"…","tool":"…","input":{…}}
{"type":"tool_result","callId":"…","status":"completed"|"error","result":"…","error":…}
{"type":"final","sessionId":"…","reason":null|"…","text":"…"}
{"type":"error","message":"…"}                 // 轮次外失败，无 final
```

**缺口**：没有 `todo/write`、没有 `approval/*`、没有 `job/*`、没有 subagent 状态；
字符串和键 8 KiB、单行 32 KiB 截断。所以它只能做 P0 的"看个大概"，
"等审批/卡住/失败"要靠 §1.1 插件的全量事件。

### 1.3 备选：把 zstd 日志改成明文尾随

JSONL provider 支持 `compression: 'none'`（`config-catalog.zh.md:3241`），
改成明文后 `tail -f session.v4.jsonl` 就能拿全量事件。
**不推荐作为主路**：日志含 system/user 原文（隐私），且多进程多会话要挑文件、要处理 generation 切换。

---

## 2. 接口 B：喂给 C157 的下行帧（显示）

复用现有 `orbit.py` 和已刷固件，**一行固件代码都不用改**。
`dsh_orbit_feed.py` 代替浏览器占用 `/exchange` 的 owner 槽（4 秒租约，1 秒 poll），
GET `http://127.0.0.1:8765/` 抓注入的 token，然后每秒 POST：

```json
{"client":"dsh-feed-01","session":null,"lines":["O2 1234 1 0,2,7,13,2"]}
```

返回 `{"session":"<token>","lines":[…]}`，后续带同一 session。
固件解析见 `orbit.cpp:443-505`，`O2` 正则见 `orbit.py:47`。

`O2` 行格式（≤8 槽）：`O2 <seq> <n> <state,done,total,calls,activity> …`

| O2 槽位 | 来源 | 规则 |
|---|---|---|
| `state` | §1 的 `status` | run=0 / wait=1 / done=2 / fail=3 / paused=4 / stopped=5 / idle=6；>90s 无事件→1 |
| `done` | `progress.done` | 无计划时用当前 `step-1`；封顶 999 |
| `total` | `progress.total` | 无计划时用 `max(已见 step, 1)`；封顶 999，0 会让屏显示"无计划数据" |
| `calls` | 去重 `callId` | 封顶 99999 |
| `activity` | §1 工具映射 | 0-10，封顶 10 |

屏幕实际能显示：状态色、进度条、`tags[activity]` 文字（如"执行命令/调用工具/等待事件"）、
调用次数、运行分析直方图、动态记录。**显示不了自由文本的步骤名**，
因为 O2 只有 5 个整数——这是既有协议的天花板，不是 DSH 的问题。
若要真步骤名，二期加一帧 `T1 <slot> <GBK/UTF-8 短文本>` 并在 `orbit.cpp` 加解析，属于固件 v2.1。

---

## 3. 接口 C：控制回传（屏上点按钮）

### 3.1 现成能用的（零固件改动）

屏上 Detail→"电脑看详情" 发 `ORBIT 4 <slot>`（`orbit.py:86`、`orbit.cpp:170-174`），
feeder 收到后打开本机控制页 `http://127.0.0.1:9081/control`，上面有
「停止本轮 / 批准 / 拒绝 / 暂停自动续跑」。用户还是在屏上点一下触发，但最终在 PC 页点第二下。

### 3.2 二期：固件 v2.1，屏上直接控（小 patch）

在 `main/orbit.cpp` 的 live 分支放开暂停/取消按钮， tapping 时发新 opcode：
`ORBIT 5 <slot>`=停止本轮、`ORBIT 6`=批准、`ORBIT 7`=拒绝、`ORBIT 8`=暂停自动续跑、`ORBIT 9`=恢复。
`orbit.py:86` 正则从 `[0-4]` 放宽到 `[0-9]`；feeder 把 op 映射成 §3.3 的控制命令；
用现有 `V1 OK` / `V1 NO` 做接受/拒绝回执（固件已有解析），屏上显示 pending→结果。

### 3.3 控制命令（同一条 TCP，看板 → DSH 插件）

```json
{"v":1,"kind":"control","id":"c-7","sessionId":"session-ab52…","action":"cancel","reason":"dashboard"}
{"v":1,"kind":"ack","id":"c-7","ok":true,"detail":"accepted"}
```

| `action` | DSH 侧实际调用 | 语义（别吹牛） |
|---|---|---|
| `cancel` | `agent.cancel({kind:'user'},{keepInbox:true})`；进程内无插件时退化为 kill 该 headless PID | **停止当前轮次**，队列里的活会在 quiescence 后按 FIFO 继续；不是回滚 |
| `job_kill` | `job.kill({sessionId,jobId})` | 幂等，`already-finished` 也算成功；带 `cancelled by the user` 理由 |
| `approve` / `deny` | 插件注册的 `approval/request` answerer 返回 `allowed-once` / `rejected` | 一次性授权，**只放行那一个操作**；`unavailable` 永远 fail-closed |
| `pause_goal` | `ctx.remote.goals.pause(agentId, ref)` | 只停自动续跑，**不中断当前 step** |
| `resume_goal` | `goals.resume` | 恢复自动续跑 |

**重要限制**：DSH **没有"暂停当前 step 再继续"的 API**。所以屏上按钮文案应写
「停止本轮」「暂停自动续跑」「放行/拒绝」，不要写「暂停任务/继续任务」（那是 demo 模式的假按钮）。

---

## 4. 数据流

```
微信 → Hermes gateway → dsh_bridge.sh --json → dsh headless
                                      │ stdout NDJSON (--json)
                                      │ 或插件 ctx.on('session/event') → TCP:9080
                                      ▼
                       dsh_orbit_feed.py（归一 + 状态机 + 卡住检测）
                                      │ POST /exchange  (O2 帧)
                                      ▼
                              orbit.py :8765 / :8732 TLS-PSK
                                      ▼
                          C157 (480×480，状态/进度/活动/告警)
                                      │ ORBIT 4/5/6/7/8/9 <slot>
                                      ▼
                       feeder → TCP:9080 control → 插件 → Agent.cancel /
                       approval answerer / goals.pause
```

---

## 5. 分阶段：谁做什么

| 阶段 | 谁 | 做什么 | 验收 |
|---|---|---|---|
| **P0 半小时，只读看板** | 我 | 改 `dsh_bridge.sh` 加 `--json` 并把 stdout 管道给 `dsh_orbit_feed.py --source stdin`（feeder 会把 `final.text` 原样写回 stdout，微信答案不丢）；feeder 复用 orbit.py；本机 `--demo` 自测已过 | 新任务跑起来时 C157 能显示 run→wait→done/fail、步骤数、调用数；不重刷固件 |
| **P0 爸爸** | 微信爸爸 | `python3 /opt/data/.../C157/orbit.py --pair <COM口> --host <本机LAN IPv4>` 完成 A172 配对（现在还没配）；屏上能连上 | `~/.orbit-m5/` 有 `pair.key`/`address`，屏显示 Wi-Fi 同步 |
| **P1 半天，全量事件+审批可见** | 我 | 写 `dsh-orbit-bridge` 插件（§1.1 信封 + §3.3 控制 + `approval/request` answerer），用 `cordis.patch.yml` 的 `insert` 挂到 headless profile；feeder 切 `--source tcp` | `approval/asked` 未被决定时屏显示"待确认"；`job/settled` 能看到；`subagent` 状态可见 |
| **P1 爸爸** | 微信爸爸 | 确认要不要把真正需要审批的操作交到屏上（默认保持 fail-closed）；选一个测试任务放行一次 | 屏上点批准→DSH 收到 `allowed-once`→工具继续；点拒绝→工具被拒且任务标 fail |
| **P2 可选，屏上直控** | 我出 patch，爸爸/Codex 刷机 | 固件 v2.1：`orbit.cpp` live 分支放开按钮 + 新 opcode；`orbit.py:86` 正则 `[0-9]`；按 README 的 esptool 命令刷 `agentpod.bin`（**先 read-flash 备份 16 MiB**） | 屏上直接点停止/批准/拒绝，1 秒内 `V1 OK` 回执 |
| **P3 可选，真步骤文字** | 我 + 爸爸 | 固件加 `T1` 文本帧；feeder 发 120 字以内摘要 | Detail 页显示真实当前步骤，而不是"执行命令"这类分类 |

---

## 6. 风险与边界（必须讲清楚）

1. ** approval 默认 fail-closed**：当前 headless profile 没有交互式 answerer，`ask` 实际很快变成 `unavailable`→工具被拒。要让"等审批"真的停下来等人，必须先挂 P1 插件 answerer，否则屏上只会闪一下。
2. **没有真暂停**：任何"暂停"按钮只能停自动续跑或停当前轮次，不能把 LLM step 冻住再续。
3. **事件时序坑**：`job/settled` 可能晚于 `turn/end`；seed 事件不广播；`--json` 的 text 是 step 提交点、不是 token 级；所以"卡住"要用 90s 无事件启发式，别当成确定结论。
4. **隐私**：不要把 `session.v4` 的 system/user 原文推上屏；信封里 `text` 限 120 字，且只给 PC 看板，不上 O2。
5. **单 owner 竞争**：`orbit.py` 4 秒租约，浏览器 Orbit.html 和 feeder 不能同时开；要改成就用 feeder，别开浏览器标签页。
6. **Codex 的固件未实机验收**：README 自己写了 A172 / 真实触屏 / 真实 CLI append 都只做了 loopback 模拟；P0 先验证真实连接再谈 P2 刷机。
7. **安全**：所有控制只绑 127.0.0.1；token 文件 0600；审批保持一次性；不要用 `--approval-policy never` 或 `danger-full-access` 来"图省事"。

---

## 7. 附：最小启动命令（P0 目标形态）

```bash
# 终端 1：Orbit 桥（只监听 127.0.0.1:8765 和 LAN:8732）
/usr/local/bin/python3 /opt/data/workspace/09_Projects/C157-验证落地/C157/orbit.py

# 终端 2：DSH 事件喂给屏（无插件时先用原生 --json）
/opt/data/.dsh_npm/bin/dsh headless --json "<任务>" 2>/dev/null \
  | python3 /opt/data/workspace/09_Projects/C157-验证落地/C157/bridge/dsh_orbit_feed.py --source stdin

# 自测（不需要 DSH 和屏）；已实测输出 O2 1 1 6,… → 0,… → 1,…(等待审批) → 2,…(完成)
python3 /opt/data/workspace/09_Projects/C157-验证落地/C157/bridge/dsh_orbit_feed.py --demo --no-orbit
# 自测控制页：另一个终端 curl http://127.0.0.1:9081/state
```

参考实现：`C157/bridge/dsh_orbit_feed.py`（stdlib only，Python 3.14 实测通过）。
`--source tcp` 模式监听 `127.0.0.1:9080` 接插件推来的 §1.1 信封，
`--source stdin` 模式直接吃 `--json`；两者共用同一套 O2 投影和 `POST /exchange` 逻辑。