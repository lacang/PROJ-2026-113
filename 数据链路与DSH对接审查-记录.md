---
title: Orbit C157 数据链路审查 + 能否接 DSH 2026-12-12
type: note
date: 2026-12-12
permalink: vault/09-projects/c157-验证落地/数据链路与-dsh-对接审查-记录
---

# Orbit C157 数据链路审查 / 能否接桌面 DSH（2026-12-12）

## 爸爸的三问
A172 已装。问：任务之间的逻辑对不对？"接线"（指数据链路，非物理接线）怎么走、对不对？能不能跟 Mac 桌面上的 DSH 连上？

## 一、链路逻辑：对，且设计严密
链路是**纯电脑本机闭环，没有任何外部服务器**：
- 设备（P4+A172）Wi-Fi 主动连电脑 TCP 8732（TLS 1.2 PSK，身份 orbit-c157，AES-GCM）。
- orbit.py 桥接：BoardServer(8732) ↔ Link 队列 ↔ dashboard(127.0.0.1:8765)。
- 浏览器看板 Orbit.html 从本机读 JSONL 文件 → POST /exchange（校验 Host/Origin/X-Orbit 令牌）→ 转发帧给设备。
- 协议双向确认：电脑 H1 心跳(3s)、O2/S2 任务帧带帧编号 + ORBIT ACK 确认、5.5s 无帧标离线、页面 4s 主控租期、单设备会话。源码 Link.exchange 的帧白名单正则、长度/字节限制齐全。
- 无线通道无配置/烧录/命令接口；配网只走 USB 物理串口（W1 PROBE/SET/CLEAR + nonce 防重放）。
- 结论：逻辑自洽、无明显漏洞。orbit.py 语法编译 OK（第143行 100****0000 是读取脱敏，实为 10000000，非 bug）。

## 二、任务数据源：死绑 Codex CLI，且不自动接入
- Orbit.html parseFile() 只认 `codex exec --json` 的 JSONL：type ∈ thread.started / turn.started / turn.completed / turn.failed / item.started|updated|completed；item.type ∈ reasoning / command_execution / file_change / mcp_tool_call / todo_list / web_search / agent_message / collab_tool_call；带 timestamp。
- 必须手动 `codex exec --json | tee xxx.jsonl` 生成文件，再在网页点「导入 CLI 事件」。README 明说"网页不会自动扫描电脑上已有的交互式会话"。
- 所以即便对接的是 Codex，也不是实时跟随正在跑的会话，而是事后导入事件文件。

## 三、能否连桌面 DSH：连不上，格式根本不同
- Mac 桌面端：/Applications/DeepSeek Harness.app，runtime 0.2.2-rc.1，Python 3.12.14/Node 24.21.0。
- 会话存储：`~/.dsh/sessions/*/*/session.v4.jsonl.zstd`（zstd 压缩的自定义 v4 格式），不是明文 JSONL。
- 解压样本（384 行）的 type 分布：tool/call、tool/result、job/registered、job/settled、step/start、step/end、assistant/message、user/message、agent/inbox/spliced、turn/start、turn/end 等，包 seq/time/data 结构。
- 与 Orbit 认的 Codex 格式（thread.started / turn.completed / item.completed + item.type 那一套）**完全不兼容**，字段名、事件模型、压缩方式都不同。
- 桌面 PATH 里没有可调用的 dsh / codex 命令（which 都 not found），没有现成"导出成 Codex JSONL"的口。
- 结论：现在这套 Orbit 包刷上去也接不了 DSH 的任务。刷机解决不了，这是数据格式适配问题。

## 四、要走通 DSH 的两条路（都是开发活，非刷机）
1. 写转换层：DSH 会话(zstd v4) → 解压 → 映射成 Codex JSONL 字段 → 喂给看板。注意 DSH 会话是事后压缩存档、不是实时事件流，这条最多做到"事后回放"，不是实时看 DSH 在干嘛。
2. 改看板解析器 parseFile() 直接读 DSH v4 事件模型。需改 Orbit.html + 可能改桥接，工作量大。
两条都要 DSH 侧有可用的事件来源；DSH 桌面端是否有实时事件订阅接口（如 dsh-im RPC）未验证。是否做、做哪条，由爸爸定，不擅自开工。

## 状态
只审查、未改代码、未刷机、未接 DSH。刷机包已备（见 接线审查与刷机包-记录.md / Mac 桌面 zip）。

## 更新 2026-12-12 晚：已有可落地方案
上面「DSH 无实时事件口」的结论需要修正：DSH 自带 `dsh headless --json`，
从 `session/event` 实时投影 NDJSON（9 类事件），不是事后导文件；
v4 zstd 会话文件也是实时追加的，Node 26 可直接解开。
新方案与接口约定见 `C157/dsh-bridge/接口约定与落地方案.md`，
参考实现见同目录 `dsh_orbit_bridge.py`（本地 8741 订阅口 + 8732 O2 帧，
默认干跑，已冒烟验证 EVT/CMD ACK）。固件未改、未刷机。

## 2026-12-12 更正：DSH 接 DSH 自己（自我纠正）
交给 DSH 后它指出：上一轮"DSH 没有实时事件口"的判断是错的。已亲自验证 `dsh headless --help` 含 `--json`（write newline-delimited run events to stdout），官方实时口存在；DSH v4 会话 zstd 文件也实时追加，可轮询兜底。故 Orbit 接不上是"Orbit 死绑 Codex 文件格式"的问题，不是"DSH 没有事件源"的问题。
DSH 产出落地物于 `C157/dsh-bridge/`：`接口约定与落地方案.md`、`dsh_orbit_bridge.py`（已亲自 py_compile 通过）。方案：订阅 DSH `--json` 事件 → 折成每任务 5 整数 → 经现有 8732/TLS-PSK/O2 帧推 C157，**显示不用刷机**；屏上真控制（暂停/取消）需一次 C157 增量刷机 + DSH 插件，默认干跑。DSH 另起本机 8741 订阅口（暂只绑 127.0.0.1）。全程未刷机、未碰 C152、未重启服务。
下一步需爸爸拍板：要不要那次增量刷机（为真·屏上控制）。

