# Jarvis（本地修改版）给维护者的说明

基于 GDDXX-Jarvis 2.0.4，用户决定不再升级，直接改这里的文件。用户要什么见 `我的要求.md`，改功能前先读。回答用户用简单的中文，要短。

## 位置
- 程序：`/Applications/Jarvis.app/Contents/Resources/{app,jarvis,hud}`
- 运行环境和模型：`~/Library/Application Support/Jarvis`（venv、models、ora-voice）
- 用户数据：`~/.jarvis`（config.json 有密钥，绝不打印、不上传；voiceprint、memory、anima 是隐私）
- 默认设置：`jarvis/defaults.json`，`~/.jarvis/config.json` 里有同名项时以它为准（按最外层的名字）
- 日志：`~/.jarvis/voice.log`（`grep -v "mic peak"`）、`~/.jarvis/orb.log`；消息口 `ws://127.0.0.1:8765`

## 主要改动
- `jarvis/plugins/work.py`：出门、演示、飞书，不靠大模型，`brain._answer` 最先调用。地点和路线用 `jarvis/bin/trip`（MapKit，源码 `trip.swift`，编译：`xcrun swiftc -O -target arm64-apple-macos13.0 trip.swift -o trip`）
- `jarvis/plugins/stage.py`、`jarvis/place3d.py`、`hud/stage.html`：全屏 3D 场景，真实地点（OpenStreetMap、OpenFreeMap、地形瓦片、维基百科）
- `jarvis/travel.py` + `stage.tour`：旅行攻略（Apple 地图、Open-Meteo、维基导游/百科、Commons 照片、门票用 ego-browser 查一次，缓存在 `~/.jarvis/travel`），文件存到桌面「Jarvis 攻略」；照片画面是 `hud/stage.html` 的 `PH`
- `jarvis/plugins/office.py`：待办、找文件、日报周报、PDF、算数，不靠大模型
- `jarvis/plugins/larkapp.py`：操作飞书桌面版；`anyapp.py`：操作任何软件；`writer.py` 写稿；`websearch.py` 用 ego-browser 上网
- `jarvis/confirm.py`：要用户同意的动作；`jarvis/cloud_asr.py`：豆包语音识别（填密钥：`python -m jarvis.cloud_asr`）
- `app/window.py`：桌面核心、唤醒特效、舞台窗口；`hud/js/skin-dawn.js`、`hud/js/cores/voice.js`：外观
- `app/move/`：换电脑用的打包和安装

## 规矩
- 发消息必须经过 `confirm.ask(force=True)`；不做付款、密码、彻底删除；只有主人的声音能下命令；刚读过网页 90 秒内不执行操作。
- 演示时听到的非口令内容不写日志、不回答。
- 用户正在用电脑时不要反复做全屏测试；用浏览器打开 `hud/stage.html` 预览（要用本地 http）。
- 改 py 或 hud 不用重新签名；重新签名会让系统再问一次麦克风权限。
- 按键权限属于 `python3.12`，不是 Jarvis.app。
- 重启：先结束 `app/window.py` 和 `python -m jarvis` 两个进程，再 `open -g /Applications/Jarvis.app`，约 35 秒就绪。
