"""OpenSkydive background computer-use plugin for Jarvis (艾拉).

Connects to the local OpenSkydive MCP service (http://127.0.0.1:18790/mcp) so Jarvis can
observe and drive macOS desktop apps silently in the background without stealing the user's
mouse cursor or foreground window.
"""
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ENDPOINT = "http://127.0.0.1:18790/mcp"
APP_BUNDLE = Path("/Applications/OpenSkydive.app")

ALIASES = {
    "计算器": "Calculator",
    "备忘录": "Notes",
    "访达": "Finder",
    "微信": "WeChat",
    "飞书": "Lark",
    "抖音": "Douyin",
    "日历": "Calendar",
    "音乐": "Music",
    "网易云": "NeteaseMusic",
    "网易云音乐": "NeteaseMusic",
    "提醒事项": "Reminders",
    "邮件": "Mail",
    "照片": "Photos",
    "预览": "Preview",
    "钉钉": "DingTalk",
    "腾讯会议": "TencentMeeting",
    "表格": "Microsoft Excel",
    "excel": "Microsoft Excel",
    "文档": "Microsoft Word",
    "word": "Microsoft Word",
    "剪映": "VideoFusion-macOS" if Path("/Applications/VideoFusion-macOS.app").is_dir() else "CapCut",
    "剪映专业版": "VideoFusion-macOS" if Path("/Applications/VideoFusion-macOS.app").is_dir() else "JianyingPro",
    "文本编辑": "TextEdit",
}

FORBIDDEN = (
    "system settings", "system preferences", "系统设置",
    "keychain", "passwords", "钥匙串", "密码", "1password", "bitwarden", "lastpass",
)


def _norm_app(name: str) -> str:
    s = str(name or "").strip()
    return ALIASES.get(s.lower(), ALIASES.get(s, s))


def _ensure_running() -> bool:
    """Make sure OpenSkydive.app local MCP server is reachable."""
    try:
        _mcp_raw("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "jarvis-aila", "version": "1.0"},
        }, timeout=2.5)
        return True
    except Exception:
        pass
    if APP_BUNDLE.exists():
        try:
            subprocess.Popen(["open", "-g", str(APP_BUNDLE)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(12):
                time.sleep(0.5)
                try:
                    _mcp_raw("initialize", {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "jarvis-aila", "version": "1.0"},
                    }, timeout=2.0)
                    return True
                except Exception:
                    continue
        except Exception:
            pass
    return False


def _mcp_raw(method: str, params: dict, timeout: float = 25.0) -> dict:
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": int(time.time() * 1000) % 1000000,
        "method": method,
        "params": params,
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "X-OpenSkydive-Client": "jarvis-aila",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "ignore")
    for line in raw.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])
    return json.loads(raw)


def _call_tool(name: str, arguments: dict, timeout: float = 35.0) -> dict:
    if not _ensure_running():
        return {
            "ok": False,
            "error": "OpenSkydive 未运行或无法连接 (http://127.0.0.1:18790/mcp)，请先打开 /Applications/OpenSkydive.app。",
        }
    try:
        res = _mcp_raw("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:400]
        return {"ok": False, "error": f"OpenSkydive HTTP {e.code}: {detail}"}
    except Exception as e:
        return {"ok": False, "error": f"OpenSkydive 调用失败: {type(e).__name__}: {e}"}
    if "error" in res:
        return {"ok": False, "error": str(res["error"])}
    result = res.get("result") or {}
    is_err = bool(result.get("isError"))
    texts = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            texts.append(item.get("text", ""))
    text = "\n".join(t for t in texts if t).strip()
    if len(text) > 5500:
        text = text[:5500] + "\n...(内容已截断)"
    return {"ok": not is_err, "output": text}


def skydive_observe(app="", ocr=False, **_):
    target = _norm_app(app)
    if not target:
        return {"ok": False, "error": "请提供要观察的应用名（如 Calculator、Notes、Finder、WeChat 等）。"}
    if any(f in target.lower() for f in FORBIDDEN):
        return {"ok": False, "error": "出于安全限制，不自动操作系统设置或密码管理类应用。"}
    args = {"app": target, "screenshot": False}
    if ocr:
        args["ocr"] = True
    return _call_tool("observe", args, timeout=20.0)


def skydive_act(app="", steps=None, until=None, window=None, timeout_ms=None, **_):
    target = _norm_app(app)
    if not target:
        return {"ok": False, "error": "请提供目标应用名。"}
    if any(f in target.lower() for f in FORBIDDEN):
        return {"ok": False, "error": "出于安全限制，不自动操作系统设置或密码管理类应用。"}
    if not isinstance(steps, list) or not steps:
        return {"ok": False, "error": "steps 必须是非空的操作步骤数组。"}
    args = {"app": target, "steps": steps, "screenshot": False}
    if until:
        args["until"] = until
    if window:
        args["window"] = str(window)
    if timeout_ms:
        args["timeout_ms"] = int(timeout_ms)
    return _call_tool("act", args, timeout=45.0)


def provide():
    if not APP_BUNDLE.exists():
        return [], ""
    obs_schema = {
        "type": "function",
        "function": {
            "name": "skydive_observe",
            "description": (
                "通过 OpenSkydive 在后台读取任意 macOS 应用的界面元素树（不切前台、不抢鼠标），"
                "返回带编号的控件列表（供 skydive_act 直接点击/输入）及文字内容。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {"type": "string", "description": "应用名，如 计算器/Calculator、备忘录/Notes、访达/Finder、剪映、Excel、微信等"},
                    "ocr": {"type": "boolean", "description": "当控件树为空或需要识图文字时设为 true"},
                },
                "required": ["app"],
            },
        },
    }
    act_schema = {
        "type": "function",
        "function": {
            "name": "skydive_act",
            "description": (
                "通过 OpenSkydive 在后台一次性执行多步桌面操作计划，不抢用户的鼠标键盘也不把窗口切到前台。"
                "先调用 skydive_observe 获取控件编号，再用 steps 传入一串动作（如 "
                "[{\"click\": 12}, {\"type\": \"你好\"}, {\"key\": \"return\"}, {\"wait\": 300}]）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {"type": "string", "description": "目标应用名"},
                    "steps": {
                        "type": "array",
                        "description": "按顺序执行的动作数组，每项为对象，如 {\"click\": 元素编号或[x,y]}, {\"type\": \"文本\"}, {\"key\": \"return\"}, {\"scroll\": [dx, dy]}, {\"wait\": 毫秒}",
                        "items": {"type": "object"},
                    },
                    "until": {"type": "object", "description": "可选等待条件，如 {\"ax_contains\": \"56\"}"},
                    "window": {"type": "string", "description": "可选指定窗口标题"},
                },
                "required": ["app", "steps"],
            },
        },
    }
    hint = (
        " 后台操控电脑优先用 OpenSkydive（skydive_observe + skydive_act）："
        "它能在后台静默操作计算器、备忘录、访达、Excel、剪映等桌面软件，不抢用户鼠标和前台窗口，"
        "一次 act 调用可以连贯执行多个点击、输入、按键和等待步骤。"
        "如返回提示缺少辅助功能或录屏权限，如实告知用户在 OpenSkydive 窗口里开启对应系统权限。"
    )
    return [(obs_schema, skydive_observe), (act_schema, skydive_act)], hint
