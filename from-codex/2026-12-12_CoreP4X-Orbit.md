---
permalink: vault/09-projects/c157-验证落地/from-codex/2026-12-12-core-p4-x-orbit
title: 2026-12-12_CoreP4X-Orbit
type: note
---

# CoreP4X C157 · Orbit Wi-Fi 交接

本次交付是独立的 [C157 工程](../C157/README.md)。C152 的固件、服务和配置保持原样。两种设备的芯片、屏幕与分区布局不同，不能混刷。

- [接线与验收手册](../C157/Orbit-WiFi-guide.pdf) 包含 A172 模块安装图、USB 口、SDIO 映射及局域网配置。
- [固件及校验值](../C157/firmware/) 仅供 CoreP4X C157，需 ESP32-P4 v3.x 和 16 MiB Flash。请先核对硬件并备份。
- [本机桥接程序](../C157/orbit.py) 从 USB 完成首次配网，随后通过局域网加密连接。网页读取用户选择的 Codex CLI 事件文件，只读显示任务。
- [官方 SDL 模拟器检查](../C157/evidence/sdl-results.txt) 共 63 项通过。[无线协议测试](../C157/evidence/wifi-results.txt) 使用本机 TLS 回环连接和模拟器。[查看录屏](../C157/evidence/WiFi.mp4)。

待真机确认的项目包括 A172 从机固件兼容性、USB 配网写入、路由器入网、断电恢复和持续运行。语音使用电脑的麦克风及扬声器，暂停和取消只作用于演示任务。