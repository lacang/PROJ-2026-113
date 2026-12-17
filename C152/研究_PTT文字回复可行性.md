---
permalink: vault/09-projects/c152-秒表对讲机/研究-ptt-文字回复可行性-1
title: 研究_PTT文字回复可行性
type: note
---

# C152 一期：纯文字回复与侧键对讲可行性复核

调研时间：2026-11-28 ｜ 角色：researcher ｜ 证据分级：E0 推测 / E1 文档或源码 / E2 命令输出 / E3 自动化测试 / E4 真机或生产
本次未碰设备、未烧录、未写实现代码；全部结论为 E1（源码/文档）或 E2（GitHub API 实际返回），无 E3/E4。

## 1. 结论先行

一期这条路线**可行**，但要分清两件不同的事：侧键 PTT 在小智 v2.6.0 里是**现成框架 + 板级 6 行接线**（Button 有 OnPressDown/OnPressUp，Application 有 StartListening/StopListening 且原生支持手动停止），不是新功能（E1）。「只出字不出声」**在固件配置里没有开关，服务端也没有开关**，但协议本身早就支持：回答文字由 JSON 的 `tts / sentence_start / text` 单独下发，声音是另一路 WebSocket 二进制 Opus 帧，两者解耦（E1）。因此**最小改动点在服务端：保留文字消息、砍掉 TTS 音频**，固件不用刷第二版（倾向性结论，见 Q2）。社区里**没有找到**已经做好的「纯文字回复」开关或已合并 PR；找到的都是相反方向（关文字）或只改显示样式（E1/E2）。可复用的 HAL、秒表 UI、PTT 接线点都有现成仓库，「文字回复不播语音」这一项没有可直接复制的成品，答案是**部分**。

## 2. Q1 复核已有结论（不照抄，逐条重查）

源码快照：v2.6.0 tag = commit `4de00aed740595a8713b01f8332b9b2cf30685bc`（GitHub API 实拉，E2）。

### Q1-A 屏显文字怎么显示

| 前期结论 | 依据（源码+行号） | 现在是否成立 | 级别 |
|---|---|---|---|
| AI 回答文字走 `tts / sentence_start` 的 `text` 字段，固件调 `SetChatMessage("assistant", text)` 上屏 | `main/application.cc:658-692`，其中 678-692 为 sentence_start 分支 | **成立** | E1 |
| 默认单行横向滚动；多行要开 `CONFIG_USE_MULTILINE_CHAT_MESSAGE=y` | `main/Kconfig.projbuild:947-985`（DISPLAY_STYLE 默认 USE_DEFAULT_MESSAGE_STYLE，976-985 多行开关 default n）；`main/display/lcd_display.cc:1030` 条件编译，多行在 1044-1052，单行 `LV_LABEL_LONG_SCROLL_CIRCULAR` 在 1067-1084 | **成立** | E1 |
| C152 板级有自己的圆屏布局覆盖 | `main/boards/m5stack/stopwatch/m5stack_stopwatch.cc:57-76`，`RoundLcdDisplay::SetupUI()` 调父类后把 bottom bar 抬高、聊天标签宽设为 `LV_HOR_RES * 0.75` | **成立**（前期只说"布局有覆盖"，未说清覆盖内容，此处补全） | E1 |
| 30px 字体 | `main/CMakeLists.txt:242-245`，`CONFIG_BOARD_TYPE_M5STACK_STOPWATCH` → `font_noto_sans_basic_30_4` | **成立** | E1 |
| 466×466 圆屏，一屏字有限 | `config.h:32-33`（DISPLAY_WIDTH/HEIGHT=466）；板级 README 23-28 行（CO5300 / 1.75 寸圆屏） | **成立** | E1 |
| 「UI 无触摸」 | `config.h:45-46` 有 `TOUCH_INT_PIN=GPIO13`，板级 README 38-41 行写 CST820B@0x15；但 `m5stack_stopwatch.cc` 全文 grep `touch/CST/TOUCH_INT` = **0 命中** | **需修正**：硬件有触摸控制器，v2.6.0 板级代码未初始化触摸；不能写成「硬件无触摸」 | E1 + 未验证（未实机） |

### Q1-B 侧键怎么映射

| 前期结论 | 依据（源码+行号） | 现在是否成立 | 级别 |
|---|---|---|---|
| 现状只有单击：键1 切对话、键2 调音量，没有 PTT | `m5stack_stopwatch.cc:236-256`（238 行 `button1_.OnClick` → `ToggleChatState()`；248 行 `button2_.OnClick` → `SetOutputVolume`） | **成立** | E1 |
| Button 类有 OnPressDown/OnPressUp 可直接接 PTT | `main/boards/common/button.h:17-18` | **成立** | E1 |
| Application 有 public `StartListening()` / `StopListening()` | `main/application.cc:814-816`（仅置事件位） | **成立** | E1 |
| 按住开始、松手结束对应 `kListeningModeManualStop`，松手会 `SendStopListening()` | `application.cc:882-916`（启动事件强制 manual-stop：908/911/914），`918-933`（停止事件 929 行发协议）；枚举见 `main/protocols/protocol.h:37-41` | **成立** | E1 |
| 物理侧键 = 哪个 GPIO | `config.h:49-50` 写 BUTTON1=GPIO2、BUTTON2=GPIO1；板级 README 53-55 行写 Button1-G1、Button2-G2 | **未验证**：文档与源码互相冲突，不能凭任一方断定实体侧键编号 | E1（冲突） |

## 3. Q2 一期核心缺口：语音回复 → 纯文字回复

**完整链路（E1）**：麦克风 → `audio_service_` 发送队列 → WebSocket 二进制 Opus（`main/protocols/websocket_protocol.cc:31-52` 上行、108-140 下行分帧）→ 服务端 ASR（`config.yaml:239-249`，默认 FunASR）→ LLM（默认 ChatGLMLLM）→ TTS（默认 EdgeTTS，`config.yaml:249`；初始化 `core/connection.py:746-755`）→ 服务端发 `tts start`（`core/handle/sendAudioHandle.py:322,344`）→ 发 `tts sentence_start` + text（同文件 28-41 行）→ 发二进制音频（同文件 43 行）→ 设备**收到文字即上屏**（`application.cc:678-692`）、**收到二进制包才播放**（`application.cc:593-597`）→ 服务端发 `tts stop`（`sendAudioHandle.py:50-51`）。

关键事实：上屏和播放是**两条独立通道**，固件并不要求先有音频才显示文字。

### a) 固件配置项

结论：**没有开关，改这层必须改代码**。依据：v2.6.0 `main/Kconfig.projbuild`（1248 行）全文检索 TTS / TEXT_ONLY / NO_TTS / DISABLE_TTS / SILENT = 0 命中；只有显示样式开关（976-985）。板级 `m5stack_stopwatch.cc:247-256` 的音量键和 `main/mcp_server.cc:60-67` 的 `self.audio_speaker.set_volume` 只是运行时把音量设成 0，会连提示音一起静音、不持久、且无法保证在回答前生效——**不算解决方案**。是否需要改代码：是，但不推荐作为一期主路径。E1。

### b) 服务端

结论：**也没有现成开关，但这是最小改动层，选它**。依据：`config.yaml:239-249` 的 `selected_module.TTS` 必须指向真实 provider（如 EdgeTTS），没有 `none/text-only` 档；GitHub 代码检索 `TTS_NONE` = 0 命中（E2）；把 TTS 配错会落到 `core/providers/tts/default.py:22-23`，只打印「无法实例化 TTS 服务」，不会静默变纯文字。

需要改代码，两个候选（都不动固件、不动协议）：

- **S1 快速验证**：在 `core/handle/sendAudioHandle.py:43` 阻断 `sendAudio(conn, audios)`，保留 41 行的文字消息和 50-51 行的 `stop`。效果：屏幕出字、无声音、状态机正常收尾；代价：TTS 合成仍发生，延迟和费用照付。
- **S2 一期正式**：在 `core/connection.py` 把 LLM 产出的句子直接送 `send_tts_message(..., "sentence_start"/"stop")`，绕过 1070、1190-1397 行的 TTS 入队链路。效果：无 TTS 合成、无音频帧、只有文字；代价：改动点更多，需覆盖流式/工具调用各个分支。

**明确倾向：S2 作为一期正式方案，S1 只用于半小时验证链路通不通。** 两者都在服务端，符合「固件基线不动」硬约束。E1。

### c) 协议层

结论：**无需改动，现成协议已经能表达「只有文字」**。依据：`websocket_protocol.cc:108-141` 把二进制帧和 JSON 文本帧分开处理；文字走 `tts.sentence_start.text` JSON（`sendAudioHandle.py:282-288`），音频走独立二进制帧（`protocol.h:19-26` 定义 Opus/JSON 类型）。服务端只发 JSON、不发二进制帧，设备就只显示不发声。

**兜底方案**（仅在服务端改不动时用）：在固件 `application.cc:593-597` 的 `OnIncomingAudio` 回调丢弃音频包。需要改代码，且仍白付 TTS 成本，所以排第三。E1。

### 三层对比（含适用条件）

| 方案 | 改动层 | 是否需改代码 | 效果 | 代价/风险 | 适用条件 |
|---|---|---|---|---|---|
| S2 绕过 TTS 直发文字 | 服务端（推荐） | 是 | 无合成、无音频、文字正常、状态机正常 | 要覆盖流式与工具调用所有分支 | 自建 server 已由我们掌控（一期本来就要改它接 Hermes） |
| S1 只丢音频帧 | 服务端 | 是（1 处） | 无声音，文字正常 | TTS 费用/延迟照付 | 快速验证 |
| 固件丢音频包 | 固件 | 是 | 无声音，文字正常 | 要重编刷机；TTS 成本照付 | 服务端不可改时的兜底 |
| 音量设 0 / MCP set_volume | 运行时 | 否 | 静音但连提示音一起没，不持久 | 不可靠 | 仅临时演示，**不作为方案** |

## 4. Q3 社区是否已有人做过

结论：**没有找到可直接用的「纯文字回复/关闭 TTS 音频」实现**（E1/E2，检索时间 2026-11-28）。

- `78/xiaozhi-esp32#1836`（open）：问「发文字给后端拿 TTS 回复」，维护者答用 `WakeWordInvoke` 传短文本——方向是**文字进来**，不是关声音。https://github.com/78/xiaozhi-esp32/issues/1836
- `78/xiaozhi-esp32#1172`（open）：要文本接口和 TTS 接口，无实现。https://github.com/78/xiaozhi-esp32/issues/1172
- PR #2351/#2352/#2353/#2354/#2355/#2356（**全部 open、未合并**，API 逐个确认 `merged=false`）：阅读样式、字幕模式 MCP、逐句进度、UP/DOWN 翻页。#2353 正文明确文字在 `sentence_start` 就下发；它们解决「字怎么显示/翻页」，**不解决发声**。https://github.com/78/xiaozhi-esp32/pull/2353
- Discussion #1400 + PR #1438：有人做了「开关屏幕文字」的选项，方向相反（关文字不是关声音），且非 v2.6.0 代码；仅经网页检索命中，未逐条 API 核验。https://github.com/78/xiaozhi-esp32/discussions/1400
- `xinnan-tech/xiaozhi-esp32-server#3530`（open PR）：s2s provider 插槽，正文写明 `sentence_start` 文本照发——仍然是带语音的方案。https://github.com/xinnan-tech/xiaozhi-esp32-server/pull/3530
- 服务端检索 `disable tts` = 0、`TTS_NONE` = 0；中文「只显示文字」「关闭TTS 文字」检索命中的都是播放异常或显示异常 issue，不是纯文字模式。

## 5. Q4 可直接复用的现成实现清单

以下许可证/最后提交时间均由 GitHub API 实拉（E2）；硬件支持由仓库内文件或前期已验证的板级资料支撑（E1）。

| 仓库 | 许可证 | 最后提交 | 明确支持 C152 硬件 | 本次可复用什么 |
|---|---|---|---|---|
| `78/xiaozhi-esp32` v2.6.0 | MIT | 2026-11-26 | **是**：板级 README 4-28 行写 16MiB flash/8MiB PSRAM/CO5300/466×466；README 112-118 行写明 Octal PSRAM 配置 | 基线固件、PTT 接线点、文字上屏链路、MCP 工具 |
| `xinnan-tech/xiaozhi-esp32-server` | MIT | 2026-11-25 | 服务端，不涉及 | ASR/LLM/TTS/MCP 编排；**没有纯文字开关**，需按 Q2b 改 |
| `m5stack/M5StopWatch-UserDemo` | MIT | 2026-10-29 | **是**（官方硬件 demo） | 秒表（START/STOP/RESET + LAP）、表盘、HAL；无语音 |
| `lukeluccc/stopwatch-supermix` | MIT | 2026-08-31 | 自述支持（未验证） | 把表盘+秒表+小智 Agent 合在一个工程；0 星、停更、无人验证能编译，**不可直接当成品** |
| `digitsisyph/codex-micro-stopwatch` | MIT | 2026-08-12 | **是** | 按住侧键 PTT、触摸手势、马达反馈的现成写法；无云端协议 |
| `ochyai/m5stack-stopwatch-simulator` | MIT | 2026-11-21 | 模拟器 | 后续调 UI 可省刷机；与本期文字回复无关 |
| `espressif/brookesia_agent_xiaozhi` | 未核实 | 未核实 | 未核实 | GitHub API 返回 404，**不列入可复用** |

**明确回答「有没有可以直接复用的现成方案」：部分。** HAL、秒表 UI、PTT 接线点是现成的；「回话只出字不出声」没有可直接抄的成品，必须动服务端。

## 6. 失败案例（别人踩过的坑）

- `DefaultTTS` 兜底（`core/providers/tts/default.py:22-23`）：TTS 配不出来时只是打印错误，Device 端不会变成「只显示文字」——所以不能靠改配置名字实现静音。
- `lukeluccc/stopwatch-supermix`：0 星、2026-08-31 停更、分区表整体重划成 13.75MB 单 app，前期调研计划试编译但没有执行记录——**文档声称支持 ≠ 已验证可用**。
- PR #1438 / Discussion #1400：社区选择做「关文字」，说明这个方向以前没人按「关声音」做过，不能拿它当现成答案。

## 7. 已验证 / 未验证 分栏清单

**已验证**
- v2.6.0 tag 指向 commit `4de00aed…`，源码与前期调研所用版本一致（E2）。
- 文字由 `tts.sentence_start.text` 上屏；无音频时仍可显示（E1，application.cc:678-692）。
- 音频是独立二进制帧，仅在 speaking 状态入解码队列（E1，application.cc:593-597）。
- 默认单行滚动、多行是配置开关；C152 字体 30px；板级有布局覆盖（E1）。
- Button 有 OnPressDown/OnPressUp；Application 有 Start/StopListening 和 manual-stop（E1）。
- 固件 Kconfig、服务端 config 均无 text-only / disable-TTS 开关（E1 + E2）。
- 相关社区 PR #2351-2356 全部未合并（E2）。
- Q4 表中许可证与最后提交时间（E2）。

**未验证**
- 物理侧键 ↔ GPIO1/GPIO2 的对应（README 与 config.h 冲突）。
- C152 触摸链路上屏是否实际可用（板级代码未初始化触摸；未碰设备）。
- S1/S2 改动的实际运行效果（本次禁止写代码、禁止烧录）。
- supermix 能否编译/跑起来。
- 社区 Discussions 全量（Discussions 检索需 GraphQL，本次只用网页检索命中 #1400）。
- 各 TTS provider 的费用与延迟数字。

## 8. 我没查到的东西（诚实清单）

1. 没有找到任何已合并的、官方或社区的「小智设备只显示文字不播语音」实现。
2. 没有找到服务端现成的 `text-only` / `TTS_NONE` 配置项或文档。
3. 没有找到 C152 侧键与 GPIO 编号的权威对照（只有两份互相打架的文档）。
4. 没有做真机验证——按任务约束不碰设备，所有 E4 级证据为空。
5. 没有验证接 Hermes 的 MCP 薄封装是否已有现成方案（前期调研说要新写，本次未复查）。

## 9. 出处清单

固件源码（commit `4de00aed740595a8713b01f8332b9b2cf30685bc`，本地快照 `/opt/data/kanban/boards/hmmeo/workspaces/t_3447ee18/src/`）：
- `main/application.cc:593-597, 658-692, 814-816, 882-933`
- `main/boards/m5stack/stopwatch/m5stack_stopwatch.cc:57-76, 236-256`
- `main/boards/m5stack/stopwatch/config.h:32-50`
- `main/boards/m5stack/stopwatch/README.md:4-28, 38-55, 112-118`
- `main/boards/common/button.h:17-18`
- `main/display/lcd_display.cc:1030, 1044-1084`
- `main/CMakeLists.txt:242-245`
- `main/Kconfig.projbuild:947-985`
- `main/protocols/protocol.h:19-26, 37-41`
- `main/protocols/websocket_protocol.cc:31-52, 108-141`
- `main/mcp_server.cc:60-67`
- URL 前缀：`https://github.com/78/xiaozhi-esp32/blob/4de00aed740595a8713b01f8332b9b2cf30685bc/`

服务端源码（commit `242a701984e9bfcaeabdd5682a008c28b22808de`，2026-11-25，本地快照 `…/srv/`）：
- `main/xiaozhi-server/config.yaml:58-82, 239-249`
- `main/xiaozhi-server/core/connection.py:746-755, 1070, 1190-1397`
- `main/xiaozhi-server/core/handle/sendAudioHandle.py:19-51, 282-288, 322, 344`
- `main/xiaozhi-server/core/providers/tts/default.py:22-23`
- URL 前缀：`https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/242a701984e9bfcaeabdd5682a008c28b22808de/`

社区与 API（E2）：
- `https://api.github.com/repos/78/xiaozhi-esp32/git/ref/tags/v2.6.0`（tag → commit）
- `https://api.github.com/repos/78/xiaozhi-esp32/pulls/2351…2356`（merged=false）
- `https://api.github.com/repos/xinnan-tech/xiaozhi-esp32-server`（MIT / 2026-11-25）
- issue / PR / discussion URL 见 Q3、Q4、Q6 各条。

本机输入：
- `/opt/data/workspace/09_Projects/C152-秒表对讲机/需求.md`
- `/opt/data/workspace/09_Projects/C152-秒表对讲机/前期调研.md`（复核对象）
- `/opt/data/workspace/09_Projects/C152-秒表对讲机/现状核实.md`
- `/opt/data/workspace/03_Research/设备/我的设备清单.md`
- `/opt/data/workspace/09_Projects/HMMEO/03_岗位规范/P1_02_技术研究岗位规范.md`