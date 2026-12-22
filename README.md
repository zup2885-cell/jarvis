# Jarvis · 桌面语音与全能本地智能体（macOS 定制版）

基于 GDDXX-Jarvis 深度定制的 macOS 本地语音与桌面智能体：配备纯净无粒子液态声波核心、实时语音唤醒与连续对话、飞书/微信桌面自动化、高德实时天气与路线导航、全屏 3D 舞台及每晚自动复盘。

---

## 一、直接下载安装（适合所有 Mac 用户）

1. 前往 [**Releases 下载页**](https://github.com/zup2885-cell/jarvis/releases/latest) 下载 **`Jarvis-macOS-arm64.zip`**（适用于 Apple Silicon M1/M2/M3/M4 Mac）。
2. 双击解压得到 **`Jarvis.app`**，将它拖入系统的 **「应用程序」（`/Applications`）** 文件夹。
3. 若首次打开提示“无法验证开发者”，在终端执行一行命令解除隔离属性后再双击打开：
   ```bash
   xattr -dr com.apple.quarantine /Applications/Jarvis.app
   ```
4. **首次启动自动配置**：打开后会自动创建独立运行环境并下载本地离线语音模型（浏览器会自动弹出安装进度页），完成后在界面「接入大脑」中填入你自己的大模型 API Key（如 DeepSeek 或任意 OpenAI 兼容接口）即可开始语音对话。

> 权限提示：如需让 Jarvis 帮你操作飞书、微信或其他桌面软件，请在 `系统设置 -> 隐私与安全性 -> 辅助功能`（以及 `屏幕录制`）中勾选 `/Applications/Jarvis.app/Contents/Resources/python/bin/python3.12`。

---

## 二、核心特性

- **纯净液态声波核心**：零杂乱线条与噪点粒子，由 22Hz 实时语音能量与弹簧阻尼物理驱动的液态流体球，说话时随每个字音与重音产生真实声腔张力形变。
- **低延迟连续语音对话**：本地离线唤醒 + 云端热词增强识别（可选豆包流式 ASR），支持长句换气自动拼合、声纹防误触与随时语音打断。
- **飞书 & 微信桌面自动化**：语音查看最新聊天、看/建飞书日程、发消息前强制朗读收件人与内容二次确认。
- **自动城市定位 + 天气与导航**：支持国内直连自动定位当前城市；内置免费 Open-Meteo 天气与 Apple 地图路线兜底，配置高德 Web 服务 Key 后支持实时路况、全息路线投影与手机扫码导航。
- **全屏 3D 舞台与办公套件**：真实地形/景点全屏演示、星舰/Roadster/Optimus 全息演示、本地找文件、写稿、待办提醒与每晚自动复盘。

---

## 三、源码目录结构（开发者）

- `jarvis/`：核心语音状态机、声纹校验、大模型工具路由、Anima 记忆、自动复盘与插件体系
- `hud/`：Three.js WebGL 液态核心（`js/cores/voice.js`）、桌面透明悬浮球（`orb.html`）、唤醒动画（`wake.html`）与 3D 舞台（`stage.html`）
- `app/`：macOS 原生透明窗口宿主（`window.py`）与首次安装引导（`install.py`）
- `macos-bundle/`：`Jarvis.app/Contents` 启动器脚本与 `Info.plist`

> 安全说明：本仓库与 Release 安装包均仅包含纯净程序代码与前端资源，**不含**任何 API 密钥、声纹档案或个人聊天记录。
