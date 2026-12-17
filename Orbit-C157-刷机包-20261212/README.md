---
permalink: vault/09-projects/c157-验证落地/c157/readme-1
title: README
type: note
---

# Orbit Wi-Fi · CoreP4X 智能体工作台

**目标板按 M5Stack CoreP4X C157、480 × 480 方屏、ESP32-P4 v3.x、16 MiB Flash 推定。无线功能还需 A172 Stamp-AddOn C6 For P4 和兼容的 ESP-Hosted 从机固件。** 当前未连接实板，不适用 C152、Stamp-P4X 单板或 Tab5。请先阅读 Orbit-WiFi-guide.pdf 的接线图。

[接线与实用性审查 PDF](Orbit-WiFi-guide.pdf) · [固件下载及校验](firmware/) · [无线联动录屏](evidence/WiFi.mp4) · [双向协议](PROTOCOL.md)

| 无线连接 | 任务进度 | 运行分析 |
| --- | --- | --- |
| ![无线连接](evidence/15-network.png) | ![任务进度](evidence/16-wireless.png) | ![运行分析](evidence/07-analytics.png) |

以上为 M5Stack 官方 M5GFX SDL 窗口截图。无线联调使用本地 TLS 回环和测试事件。

## 设备连接

1. 断开外部电源并关机，确认板上是否已有 A172。将模块对准 Stamp-P4X 的 Wi-Fi / SDIO 20 针板对板座，按官方安装图压合。不能接 MIPI CSI 摄像头座。无需手焊信号线。
2. 板内采用四位 SDIO Slot 1，P4 的 GPIO42 用于 C6 复位控制，43 为 CLK，44 为 CMD，45 到 48 依次为 D0 到 D3。供电走板内连接器。此映射来自 M5Stack 的官方示例，并在 main/wifi.cpp 编译时核对。
3. 屏幕朝自己且正向时，电脑用数据线接左侧蓝色 USB-C Data/PwrIn。这个口输入 5 V，D+ 接 GPIO27，D− 接 GPIO26。出厂已配置 USB PHY。顶部橙色 USB-C 和底部 USB-A 为 Host 输出。不要连接它们给设备供电，也无需写 eFuse。
4. 按下方烧录说明核对芯片、备份及安装无线固件。已安装本版时无需重复。日常同步从 A172 发起到电脑的加密 TCP 连接，首次配置后可用独立 5 V USB 电源。

## 首次配置

以下命令在本目录（C157）运行。推荐支持 TLS-PSK 的 Python 3.13 或更高版本。若系统上的命令为 python3.13 或 py -3.13，请在后续步骤一致替换。关闭占用串口的浏览器连接、串口监视器和其他下载工具。

    python -c "import ssl; print(getattr(ssl,'HAS_PSK',False))"
    python -m pip install pyserial
    python orbit.py --list
    python orbit.py --check COM5
    python orbit.py --pair COM5 --host 192.168.1.6

- 第一条需返回 True。pyserial 仅在首次配置和串口自检时使用。COM5、192.168.1.6 都是例子。端口使用 --list 的实际结果。host 填运行本程序的电脑在家中路由器下的 IPv4。通过 Windows 的 ipconfig 或 macOS 系统设置的 TCP/IP 页面查找。手机截图中的无线局域网地址是 MAC，不能填在这里。
- 自检交换随机编号。配对脚本先核对设备返回 C157 协议版本与随机编号，然后提示输入 SSID 和密码。请在本机输入 2.4 GHz Wi-Fi 名称，密码在终端隐藏输入。代码、固件、录屏和报告均未预置家庭无线密码。
- 需要 2.4 GHz 接入点，网络名 1 至 32 字节，个人网络密码 8 至 63 字节。建议使用 WPA2 或 WPA2/WPA3 兼容模式。电脑可以走 5 GHz 或网线，但须能与设备互访。检查访客隔离、客户端隔离和电脑防火墙。仅在信任的家庭局域网向设备放行 TCP 8732，无需公网映射。
- 配对时，脚本用 USB 将 SSID、密码、电脑 IPv4 和本机随机生成的 32 字节密钥写入设备 NVS。USB 配置是明文传输，使用可信数据线和电脑。设备闪存未加密。电脑在用户目录 .orbit-m5 中仅保存配对密钥和主机地址。保护密钥文件和板端备份。丢失密钥须重新配对。
- 成功后板子自动重启，终端会继续运行桥接。电脑上用 Chrome 或 Edge 打开 http://127.0.0.1:8765/ 。网页显示「Wi-Fi 在线」后导入任务。确认收到「Wi-Fi 已同步」再检查小屏。直接双击 HTML 只适合独立演示。无线控制台需要从本机程序提供的地址打开。

## 日常使用

- 以后启动电脑桥接只需运行 python orbit.py 。保持程序和看板页面打开。程序只允许一个浏览器标签页主控。关闭笔记本盖、系统防火墙或浏览器后台节流都可能影响同步。板子会重试电脑连接，浏览器停止发送任务帧后，小屏约 5.5 秒标记中断。电脑地址变更时需要重新配对，建议为电脑保留 DHCP 地址。
- 设备端轻触工作台顶部的网络状态查看模块、路由器、电脑三个阶段。首页长按卡片置顶，左右滑动切页，队列上下滑动翻页，点活动记录定位任务。点击「电脑看详情」可让网页打开对应任务。设备只接收数字摘要。网页会显示本地任务文本、回复及相关文件，演示或投屏时注意隐私。
- 配对后 USB 保留配置和自检功能，任务数据只经无线连接传送。使用 python orbit.py --forget COM5 清除板上无线配置并重启，恢复 USB 数据模式。清除 NVS 项并不保证旧闪存内容已被安全擦除。没有 A172 时可不配网，运行 python -m http.server 8765 --bind 127.0.0.1 --directory bridge 并打开 http://127.0.0.1:8765/Orbit.html ，点击 USB 连接。
- 麦克风授权只对本次桥接会话生效，在连接面板中单独开启。长按语音球，松开后对电脑说「有哪些异常」「有多少任务完成」或「汇报进度」。上滑可以撤回，打断播报不终止任务。使用电脑的语音识别和语音合成，浏览器可能将语音交给其服务商。未启用板载麦克风和扬声器。
- 断开桥接、换电脑或认证出错时不要把密钥、密码、备份或完整任务日志发到公开仓库。

## 从 Codex CLI 获取进度

首次验证可选 bridge 目录的样例 JSONL。要看真实任务，在项目目录将一次正常 Codex 调用的事件写入独立文件。以下示例会启动一次新的 Codex 任务，已有事件文件时直接导入。文件名每次应换新。

    codex exec --json "只读检查项目并概括目录结构" | tee orbit-run-01.jsonl

用桌面浏览器点击「导入 CLI 事件」。一次最多 8 个文件，每个不超过 8 MiB。支持文件句柄时每秒检查文件变化。60 秒未观察到文件更新时将运行中的项目标记为待更新，新的事件会恢复状态。这不会判定 CLI 进程退出。其他浏览器以文件快照显示。网页不会自动扫描电脑上已有的交互式会话。

设备最多同步八个任务，电脑主任务排第一。改变文件集合或任务映射会重排编号。小屏置顶只改变本机显示。设备最多保留 48 条变化，浏览器保留 1200 个事件。没有计划时展示工具调用次数。真实任务只读，语音只能识别预置状态查询。暂停、取消、重试和决策按钮仅更新演示数据。未接入 C152 生产服务。

## 烧录前核对

**固件仅供 CoreP4X C157，芯片修订 v3.x，16 MiB Flash。烧录会替换现有应用、引导程序及分区表。** 如型号、芯片、容量不匹配，或启用了安全启动和闪存加密，请停止。示例端口 COM5 必须更换为实际串口。先退出串口监视器并断开浏览器 USB。进入 firmware 目录后运行以下命令。

    python -m pip install "esptool>=5,<6"
    python -m esptool --chip esp32p4 --port COM5 flash-id
    python -m esptool --chip esp32p4 --port COM5 --baud 460800 read-flash 0 0x1000000 before-orbit.bin

确认使用未占用的备份文件名，读取成功后应为 16,777,216 字节。备份可能含敏感配置，保存在本地。用 SHA256SUMS 核对以下三个文件后再按对应地址写入。分段写入跳过部分数据区，但不同分区布局仍可能导致旧数据不可用。

    python -m esptool --chip esp32p4 --port COM5 --baud 460800 write-flash --flash-mode dio --flash-freq 80m --flash-size 16MB 0x2000 bootloader.bin 0x9000 partition-table.bin 0x20000 agentpod.bin

不要把 agentpod.bin 单独写到 0 地址。首次上电先检查显示颜色、四角触摸、左右滑动，再试连接网页与断线恢复。只在需要回滚且核对为本板完整备份后执行下面的恢复命令，恢复会覆盖整片闪存。

    python -m esptool --chip esp32p4 --port COM5 --baud 460800 write-flash 0 before-orbit.bin

如无法自动进入下载模式，保持数据线连接，按住电源键直至绿灯闪烁。烧录结束后重启，关闭串口工具，回到 C157 目录执行配置命令。应用分区 0x20000，P4 固件不会刷写 A172 从机固件。

## 实用性结论和测试边界

接线及检查表见 Orbit-WiFi-guide.pdf。软件达到局域网只读看板的试用条件。实物验收待完成，包括冷启动、密码与 DHCP、A172 初始化、物理 USB 收发、掉电恢复、真机触摸、长时间功耗、真实 CLI 文件追加和真实语音。不要把回环测试的响应时间当作无线实测延迟。

- evidence/WiFi.mp4 是无线协议测试时的模拟器录屏。桌面服务器与浏览器运行正式代码，Python TLS 客户端代替无线电和 ESP-TLS，连接至本机，传输合成的 CLI 事件。驱动和芯片行为没有被模拟。
- evidence/wifi-results.txt、tls.log 记录错误密钥、跨屏详情、文件停更、离线与重连。evidence/pairing.txt 使用虚拟串口、共享 C++ 配网解析器和测试确认帧，未写实物 NVS。evidence/loopback.txt 使用串口适配器、pyserial 和伪终端完成 USB 后备模式回归，浏览器语音为测试替身。
- evidence/sdl-results.txt、native.log 和截图记录 M5GFX 官方 SDL 模拟器 63 项检查。通过 Make 使用官方 examples/PlatformIO_SDL/src/sdl_main.cpp、Panel_sdl 与 Touch_sdl，显式配置 480 × 480。桌面程序和固件共用 main/orbit.cpp。evidence/Orbit-M5.mp4 是本地演示模式录屏。
- 浏览器五种宽度、异常输入、750 组触摸序列和固件镜像校验信息见 evidence 目录。测试脚本会覆盖同名证据，建议在副本运行。

## 源码重建

ESP-IDF 6.1.1、M5GFX 0.3.1、M5Unified 0.3.1。tools/get_radio.py 需要 Python 3.12+，从固定版本的 M5Stack UserDemo 获取驱动并核对归档 SHA-256。已提供构建好的三段固件。重建时在 C157 目录执行以下命令。

    mkdir -p components
    git clone --depth 1 --branch 0.3.1 https://github.com/m5stack/M5GFX.git components/M5GFX
    git clone --depth 1 --branch 0.3.1 https://github.com/m5stack/M5Unified.git components/M5Unified
    python tools/get_radio.py
    idf.py build

Linux 下编译模拟器需 g++、make、libsdl2-dev。无屏测试使用独立 Xvfb，依赖 xauth、Pillow、python-xlib、Playwright、pyserial 和 /usr/bin/chromium。Wi-Fi 测试的 ORBIT_PYTHON 默认为 /usr/bin/python3，必须支持 ssl.HAS_PSK。录屏需 FFmpeg。可直接运行包内 Linux x86-64 版 sim/orbit-sim。

    make -C sim -j2
    python -m pip install pillow python-xlib playwright pyserial
    python tests/provision.py
    python tests/browser.py
    xvfb-run -a -s "-screen 0 800x600x24" python tests/sdl_e2e.py
    xvfb-run -a -s "-screen 0 800x600x24" python tests/loopback.py
    ORBIT_RECORD=1 xvfb-run -a -s "-screen 0 800x600x24" python tests/wifi.py
    g++ -std=c++17 -g -O1 -fsanitize=address,undefined -fno-sanitize-recover=all -Imain main/orbit.cpp tests/stress.cpp -o /tmp/orbit-stress
    /tmp/orbit-stress

## 参考

- [M5Stack CoreP4X C157 与端口位置](https://docs.m5stack.com/en/core/CoreP4X) · [主板原理图](https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/1302/CoreP4X_SCH_20261112.pdf)
- [A172 安装图与电路](https://docs.m5stack.com/en/stamp/Stamp-AddOn_C6_For_P4)
- [官方 UserDemo 的 SDIO 配置](https://github.com/m5stack/M5CoreP4X-UserDemo/blob/2bd4c4435ccb2d9deebe5783bf3b4fb3aed80923/sdkconfig.defaults)
- [M5Stack 官方 M5GFX SDL 示例](https://github.com/m5stack/M5GFX/tree/0.3.1/examples/PlatformIO_SDL)