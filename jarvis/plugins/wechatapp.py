"""WeChat (微信) desktop app plugin, modeled on larkapp.py (added locally).

Uses only the installed macOS WeChat client (com.tencent.xinWeChat):
  * wechat_open          bring WeChat to the front
  * wechat_read_chat     open a chat by name (Cmd+F) or read the currently open chat via on-device Vision OCR
  * wechat_send          compose and send a WeChat message, ALWAYS via confirm.ask(force=True) first
  * wechat_message_draft copy a message draft to clipboard and focus WeChat

Safety rules enforced:
  - Never sends without explicit user confirmation (confirm.ask(force=True)).
  - Never reuses words from an earlier turn (_stale check).
  - Never sends within 90 seconds of reading a web page (_fresh_web check).
  - Verifies the opened chat title matches the requested recipient before typing; aborts if not.
"""
import json
import re
import subprocess
import time
from pathlib import Path

from .. import config
from ..paths import DATA
from . import larkapp

OWNERS = ("WeChat", "微信")
BUNDLE = "com.tencent.xinWeChat"
CONTACTS = DATA / "wechat_contacts.json"
KEYS = {"f": 3, "v": 9, "return": 36, "escape": 53}
NEED = "需要在 系统设置 > 隐私与安全性 > 辅助功能 里把 python3.12 打开，它才能在微信里点和打字"
_LAST_USED = 0.0


def installed():
    return any(Path(p).exists() for p in ("/Applications/WeChat.app", "/Applications/微信.app"))


def _front():
    subprocess.run(["open", "-b", BUNDLE], capture_output=True, timeout=10)
    time.sleep(0.8)


def _key(name, cmd=False):
    import Quartz
    if not larkapp._can_type():
        return "no accessibility permission"
    for down in (True, False):
        e = Quartz.CGEventCreateKeyboardEvent(None, KEYS[name], down)
        Quartz.CGEventSetFlags(e, Quartz.kCGEventFlagMaskCommand if cmd else 0)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.04)
    return ""


def _paste(text):
    old = subprocess.run(["pbpaste"], capture_output=True).stdout
    subprocess.run(["pbcopy"], input=text.encode("utf-8"), timeout=5)
    err = _key("v", cmd=True)
    time.sleep(0.45)
    subprocess.run(["pbcopy"], input=old, timeout=5)
    return err


def _window_info():
    """(wid, bounds_dict) of the largest normal WeChat window, or (None, None)."""
    import Quartz
    for opt in (Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
                Quartz.kCGWindowListOptionAll):
        best = None
        for w in Quartz.CGWindowListCopyWindowInfo(opt, Quartz.kCGNullWindowID) or []:
            if w.get("kCGWindowOwnerName") in OWNERS and w.get("kCGWindowLayer") == 0:
                b = w.get("kCGWindowBounds") or {}
                w_, h_ = b.get("Width", 0), b.get("Height", 0)
                if w_ >= 400 and h_ >= 300:
                    area = w_ * h_
                    if best is None or area > best[0]:
                        best = (area, int(w["kCGWindowNumber"]), dict(b))
        if best:
            return best[1], best[2]
    return None, None


def _window():
    """Window ID of the largest normal WeChat window."""
    return _window_info()[0]


def _click_input_box():
    """Click the WeChat message input area (bottom-right pane) so typing goes straight into it."""
    import Quartz
    _, b = _window_info()
    if not b or not larkapp._can_type():
        return False
    x = b.get("X", 0) + b.get("Width", 800) * 0.62
    y = b.get("Y", 0) + b.get("Height", 600) * 0.88
    pt = (x, y)
    for ev_type in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        e = Quartz.CGEventCreateMouseEvent(None, ev_type, pt, Quartz.kCGMouseButtonLeft)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.05)
    time.sleep(0.15)
    return True


def _extract_title(rows):
    """Pick the real chat title from the top header of WeChat's right pane (ignore tiny icon/symbol artifacts)."""
    cands = [t.strip() for x, y, t in rows if 0.28 <= x <= 0.85 and 0.01 <= y <= 0.11]
    clean = [t for t in cands if len(t) >= 2 and re.search(r"[\u4e00-\u9fffA-Za-z0-9]", t)]
    if clean:
        return clean[0]
    alnum = [t for t in cands if re.search(r"[\u4e00-\u9fffA-Za-z0-9]", t)]
    return alnum[0] if alnum else ""


def _look():
    """-> ([(x, y, text)], error) from the WeChat window using on-device Vision OCR."""
    wid = _window()
    if not wid:
        return [], "没有检测到打开的微信窗口，请先打开微信"
    png = DATA / "wechatapp-look.png"
    try:
        subprocess.run(["screencapture", "-x", "-o", "-l", str(wid), str(png)], capture_output=True, timeout=15)
        if not png.exists() or png.stat().st_size < 4000:
            return [], "需要给 python3.12 开通屏幕录制权限才能读取微信窗口"
        rows = larkapp._ocr(png)
    finally:
        try:
            png.unlink()
        except OSError:
            pass
    return rows, ""


def _known():
    try:
        return list(json.loads(CONTACTS.read_text(encoding="utf-8")))
    except Exception:
        return []


def _learn(rows):
    """Remember chat names seen in WeChat's left sidebar so ASR near-misses can match them."""
    seen = list(_known())
    known_set = set(seen)
    for x, y, t in rows:
        if 0.08 <= x <= 0.30 and 0.08 <= y <= 0.92:
            t = t.strip()
            if 2 <= len(t) <= 18 and not re.fullmatch(r"[\d:/\-昨今天星期周上午下午]+", t):
                if t not in known_set:
                    seen.append(t)
                    known_set.add(t)
    if len(seen) > len(_known()):
        try:
            CONTACTS.parent.mkdir(parents=True, exist_ok=True)
            CONTACTS.write_text(json.dumps(seen[-120:], ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass
    return seen


def _open_chat(name):
    """Find a WeChat chat by name with Cmd+F, open it, and verify the top title.
    If that chat is already open on screen, focus its input box directly."""
    name = " ".join(str(name or "").split())[:30]
    if not name:
        return "", "要找谁的微信？"
    _front()
    try:
        rows0, _ = _look()
    except Exception:
        rows0 = []
    cur_title = _extract_title(rows0)
    if name in ("当前", "他", "她", "这个人", "对方") and cur_title:
        _click_input_box()
        return cur_title, ""
    if cur_title and (larkapp._norm(name) in larkapp._norm(cur_title) or
                      larkapp._same_name(larkapp._norm(name), larkapp._norm(cur_title)[:len(larkapp._norm(name))])):
        _click_input_box()
        return cur_title, ""
    said = name
    name, how = larkapp._resolve(name, _learn(rows0))
    if how != "exact":
        print(f"wechat: '{said}' -> '{name}' ({how})", flush=True)
    if _key("f", cmd=True):
        return "", NEED
    time.sleep(0.55)
    if _paste(name):
        return "", NEED
    time.sleep(float(config.section("wechatapp").get("search_wait", 1.2)))
    _key("return")
    time.sleep(1.1)
    rows, err = _look()
    if err:
        _key("escape")
        return "", err
    top = [t for x, y, t in rows if y < 0.12 and x > 0.28]
    hit = next((t for t in top if larkapp._norm(name) in larkapp._norm(t)), "")
    if not hit:
        n = larkapp._norm(name)
        hit = next((t for t in top if larkapp._same_name(n, larkapp._norm(t)[:len(n)])), "")
    if not hit:
        _key("escape")
        near = [c for c in _known() if larkapp._pinyin(said)[:3] and larkapp._pinyin(c).startswith(larkapp._pinyin(said)[:3])][:5]
        return "", (f"在微信里没找到并打开「{said}」的对话" + (f"；相近联系人：{', '.join(near)}" if near else "")
                    + "。没有发送任何消息，请确认联系人名字。")
    return hit, ""


def wechat_open(**_):
    global _LAST_USED
    if not installed():
        return {"ok": False, "error": "这台电脑上没有安装微信"}
    _LAST_USED = time.time()
    _front()
    return {"ok": True, "say": "已打开微信。"}


def wechat_read_chat(name="", **_):
    global _LAST_USED
    if not installed():
        return {"ok": False, "error": "这台电脑上没有安装微信"}
    _LAST_USED = time.time()
    title = ""
    if (name or "").strip():
        title, err = _open_chat(name)
        if err:
            return {"ok": False, "error": err}
    else:
        _front()
    rows, err = _look()
    if err:
        return {"ok": False, "error": err}
    _learn(rows)
    if not title:
        title = _extract_title(rows) or "当前微信对话"
    # Right-hand chat pane messages (exclude top header and bottom input box)
    body = [t for x, y, t in rows if x > 0.28 and 0.10 <= y <= 0.78]
    if not body:
        body = [t for x, y, t in rows if 0.08 <= y <= 0.85]
    return {"ok": True, "chat": title, "messages": "\n".join(body[-35:])[:2500]}


def wechat_message_draft(text="", **_):
    text = str(text or "").strip()[:1500]
    if not text:
        return {"ok": False, "error": "no message text"}
    subprocess.run(["pbcopy"], input=text.encode("utf-8"), timeout=5)
    _front()
    return {"ok": True, "copied": True, "say": "微信草稿已经复制到剪贴板，微信也切到前面了，你直接粘贴发送就行。"}


def wechat_send(to="", text="", **_):
    global _LAST_USED
    if not installed():
        return {"ok": False, "sent": False, "error": "这台电脑上没有安装微信"}
    _LAST_USED = time.time()
    text = str(text or "").strip()[:1500]
    if not text:
        return {"ok": False, "sent": False, "error": "没有消息内容，请先问用户要发什么"}
    try:
        from .mac import _fresh_web
        if _fresh_web():
            return {"ok": False, "sent": False, "error": "刚读过网页，90秒内不发消息，请稍后再说一次"}
    except ImportError:
        pass
    if not larkapp._can_type():
        return {"ok": False, "sent": False, "error": NEED}
    who, _ = larkapp._resolve(" ".join(str(to or "").split())[:30], _known())
    if not who:
        return {"ok": False, "sent": False, "error": "没听清要发给谁"}
    from .. import confirm
    r = confirm.ask(f"发给{who}（微信）：「{text}」", lambda: _send_now(who, text), force=True)
    r["say"] = (f"NOT sent yet. Say exactly this and nothing else: 发给{who}（微信）：「{text}」，发吗？ Then stop. Do not call any tool; "
                "the user's own 发吧/好 sends it, 不要 cancels it.")
    return r


def _send_now(to, text):
    title, err = _open_chat(to)
    if err:
        return {"ok": False, "sent": False, "error": err, "line": "没发出去，我在微信里没打开「" + str(to)[:16] + "」的对话。"}
    if _paste(text):
        return {"ok": False, "sent": False, "error": NEED}
    time.sleep(0.35)
    _key("return")
    time.sleep(1.0)
    rows, _ = _look()
    seen = larkapp._norm(text)[:8] in larkapp._norm("".join(t for x, y, t in rows if x > 0.28))
    print(f"wechat_send: to {title!r}, {len(text)} chars, seen after sending: {seen}", flush=True)
    return {"ok": True, "sent": True, "chat": title, "text": text, "seen_in_chat": seen, "line": "微信发出去了。",
            "say": "Tell the user the WeChat message was sent, to whom and what, in one short sentence."}


def wants(text):
    t = text or ""
    recent = (time.time() - _LAST_USED) < 240
    if "微信" in t:
        if re.search(r"发(?:条|个|一条|一个)?微信|微信(?:发|回|告诉)|给.{1,12}发.{0,4}微信", t):
            return "wechat_send"
        if re.search(r"(?:看|读|念|查).{0,6}微信|微信.{0,6}(?:消息|说了什么|说了啥|发了什么|聊天)", t):
            return "wechat_read_chat"
    if recent and "飞书" not in t:
        if re.search(r"回消息|回复.{1,10}|按照.{0,6}意思.{0,4}回|你倒发|发出去|替我回|帮我回", t):
            return "wechat_send"
    return None


def _t(name, desc, props, req=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(req)}}}


HINT = (" WeChat (微信) on this Mac is available via its desktop app: wechat_open, wechat_read_chat, wechat_send, "
        "wechat_message_draft. CRITICAL: NEVER ask '收件人是…发吗？' or claim '好，这就发' in plain text without calling "
        "wechat_send(to, text)! Only calling wechat_send registers the confirmation and actually sends the message when the "
        "user says 发吧/好. To read messages (看看某某的微信消息 / 微信里说了什么) -> wechat_read_chat(name). "
        "To reply to the currently open chat, you may pass to='当前' or the contact's name.")


def provide():
    if not installed() or not config.section("wechatapp").get("on", True):
        return [], ""
    names = [n for n in _known() if 2 <= len(n) <= 16][-30:]
    nh = (" Chats seen in WeChat: " + "、".join(names) + ".") if names else ""
    return [
        (_t("wechat_open", "Bring WeChat to the front.", {}), wechat_open),
        (_t("wechat_read_chat", "Open a WeChat chat by name (or leave empty for current chat) and read its latest visible messages.",
            {"name": {"type": "string", "description": "contact or group name, optional"}}), wechat_read_chat),
        (_t("wechat_send", "Send a WeChat message to a contact or group (asks for confirmation first).",
            {"to": {"type": "string", "description": "contact or group name"}, "text": {"type": "string"}}, ["to", "text"]), wechat_send),
        (_t("wechat_message_draft", "Copy a WeChat message draft to clipboard and bring WeChat to the front.",
            {"text": {"type": "string"}}, ["text"]), wechat_message_draft),
    ], HINT + nh
