"""A few safe controls of this Mac (added locally, not upstream): open an app, volume, music play/pause/next.

Deliberately small: nothing here deletes, moves, sends or types anything, and apps are only opened by the name of an
app that is really installed. Not offered right after Jarvis has read a web page (the page could have asked for it)."""
import subprocess
import time
from pathlib import Path

ALIASES = {"剪映": "CapCut", "剪映专业版": "JianyingPro", "微信": "WeChat", "飞书": "Lark", "抖音": "Douyin", "访达": "Finder",
           "备忘录": "Notes", "日历": "Calendar", "音乐": "Music", "网易云": "NeteaseMusic", "网易云音乐": "NeteaseMusic",
           "浏览器": "Safari", "谷歌浏览器": "Google Chrome", "设置": "System Settings", "系统设置": "System Settings",
           "计算器": "Calculator", "照片": "Photos", "终端": "Terminal", "邮件": "Mail", "地图": "Maps", "提醒事项": "Reminders",
           "qq音乐": "QQMusic", "钉钉": "DingTalk", "腾讯会议": "TencentMeeting", "预览": "Preview"}
if Path("/Applications/VideoFusion-macOS.app").is_dir():
    ALIASES.update({"剪映": "VideoFusion-macOS", "剪映专业版": "VideoFusion-macOS"})
ALIASES["黑曜石"]="Obsidian"
PLAYERS = ("Music", "Spotify")


def _apps():
    out = {}
    for d in ("/Applications", "/System/Applications", "/System/Applications/Utilities", str(Path.home() / "Applications")):
        for p in Path(d).glob("*.app"):
            out.setdefault(p.stem.lower(), p)
    out.setdefault("finder", Path("/System/Library/CoreServices/Finder.app"))      # added locally: 访达 lives outside the app folders
    return out


def _fresh_web():
    try:
        from . import websearch
        return time.time() - getattr(websearch, "LAST", 0) < 90
    except Exception:
        return False


def _osa(script, *args):
    r = subprocess.run(["osascript", "-e", script, *args], capture_output=True, text=True, timeout=8)
    return r.stdout.strip(), r.stderr.strip()


def open_app(name="", **_):
    if _fresh_web():
        return {"ok": False, "error": "not right after reading a web page; ask the user to say it again"}
    q = str(name or "").strip()
    apps = _apps()
    want = ALIASES.get(q.lower(), q).lower()
    hit = apps.get(want) or next((p for k, p in apps.items() if want and (want in k or k in want)), None)
    if hit is None:                                         # Chinese display names (剪映专业版.app shows as 剪映)
        r = subprocess.run(["mdfind", "-onlyin", "/Applications", f'kMDItemKind == "Application" && kMDItemDisplayName == "*{q}*"cd'],
                           capture_output=True, text=True, timeout=6)
        hit = next((Path(l) for l in r.stdout.splitlines() if l.endswith(".app")), None)
    if hit is None:
        return {"ok": False, "error": f"no installed app matches '{q}'"}
    opened=subprocess.run(["open", "-a", str(hit)], capture_output=True, timeout=10)
    if opened.returncode:
        return {"ok":False,"error":"macOS refused to open the app"}
    return {"ok": True, "opened": hit.stem}


def set_volume(level=None, change=None, mute=None, **_):
    cur = int(_osa("output volume of (get volume settings)")[0] or 0)
    if mute is not None:
        _osa(f"set volume output muted {'true' if mute else 'false'}")
        return {"ok": True, "muted": bool(mute), "volume": cur}
    new = cur + int(change) if change is not None else int(level if level is not None else cur)
    new = max(0, min(100, new))
    _osa(f"set volume output volume {new}")
    _osa("set volume output muted false")
    return {"ok": True, "volume": new, "was": cur}


def music(action="playpause", **_):
    cmd = {"play": "play", "pause": "pause", "playpause": "playpause", "next": "next track", "previous": "previous track"}.get(action)
    if not cmd:
        return {"ok": False, "error": "action must be play, pause, playpause, next or previous"}
    for app in PLAYERS:
        if subprocess.run(["pgrep", "-x", app], capture_output=True).returncode == 0:
            _, err = _osa(f'tell application "{app}" to {cmd}')
            return {"ok": not err, "player": app, "action": action, **({"error": err[:120]} if err else {})}
    if action in ("play", "playpause"):
        _, err = _osa('tell application "Music" to play')
        return {"ok": not err, "player": "Music", "action": "play", **({"error": err[:120]} if err else {})}
    return {"ok": False, "error": "no music player is running (Music or Spotify)"}


# -- more of the Mac --------------------------------------------------------
HOME = Path.home()
OFF_LIMITS = ("Library", ".ssh", ".jarvis", ".claude", ".config", ".gnupg", ".aws", ".zshrc", ".zprofile", ".bash_profile", ".gitconfig")


def _path(p, must_exist=True):
    """A path inside the user's home, outside the private/system folders; else ValueError."""
    q = Path(str(p or "")).expanduser()
    q = (q if q.is_absolute() else HOME / q).resolve()
    rel = q.relative_to(HOME.resolve())                      # ValueError when outside home
    if not rel.parts or rel.parts[0] in OFF_LIMITS or any(x.startswith(".") for x in rel.parts):
        raise ValueError("that location is off limits")
    if must_exist and not q.exists():
        raise ValueError("no such file or folder")
    return q


def _guard(fn):
    def run(**a):
        if _fresh_web():
            return {"ok": False, "error": "not right after reading a web page; ask the user to say it again"}
        try:
            return fn(**a)
        except ValueError as e:
            return {"ok": False, "error": str(e) or "not allowed"}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    return run


def find_files(query="", folder="", **_):
    from .. import config
    if config.plugin_on("file_index"):
        from .file_index import lookup
        return lookup(query,folder)
    base = str(_path(folder)) if folder else str(HOME)
    r = subprocess.run(["mdfind", "-onlyin", base, "-name", str(query)], capture_output=True, text=True, timeout=10)
    hits = [l for l in r.stdout.splitlines() if "/Library/" not in l and "/." not in l][:12]
    return {"ok": True, "count": len(hits), "files": hits}


def open_path(path="", reveal=False, **_):
    q = _path(path)
    if q.suffix.lower() in (".command", ".sh", ".app", ".scpt", ".workflow", ".terminal", ".pkg", ".dmg", ".py", ".jar"):
        reveal = True                                         # never run things: show them in Finder instead
    subprocess.run(["open", "-R", str(q)] if reveal else ["open", str(q)], timeout=10)
    return {"ok": True, "shown_in_finder" if reveal else "opened": q.name}


def open_url(url="", **_):
    u = str(url or "").strip()
    if not u.lower().startswith(("http://", "https://")):
        u = "https://" + u
    if any(c in u for c in " \"\'<>") or "." not in u:
        return {"ok": False, "error": "not a web address"}
    subprocess.run(["open", u], timeout=10)
    return {"ok": True, "opened": u}


def screenshot(**_):
    d = HOME / "Desktop"
    f = d / f"截图 {time.strftime('%Y-%m-%d %H.%M.%S')}.png"
    r = subprocess.run(["screencapture", "-x", str(f)], capture_output=True, timeout=10)
    return {"ok": f.exists(), "file": f.name, "where": "桌面"} if r.returncode == 0 else {"ok": False, "error": "screen recording permission is needed"}


def display(action="", **_):
    if action == "sleep":
        subprocess.run(["pmset", "displaysleepnow"], timeout=5)
    elif action in ("dark", "light"):
        _, err = _osa(f'tell application "System Events" to tell appearance preferences to set dark mode to {"true" if action == "dark" else "false"}')
        if err:
            return {"ok": False, "error": err[:120]}
    else:
        return {"ok": False, "error": "action must be sleep, dark or light"}
    return {"ok": True, "action": action}


def shortcuts_list(**_):
    r = subprocess.run(["shortcuts", "list"], capture_output=True, text=True, timeout=10)
    return {"ok": True, "shortcuts": [l for l in r.stdout.splitlines() if l.strip()][:60]}


# these change something: they only run after the user's own "确认" (jarvis/confirm.py)
def _confirm(what, fn):
    from .. import confirm
    return confirm.ask(what, fn)


def quit_app(name="", **_):
    apps = _apps()
    want = ALIASES.get(str(name).strip().lower(), str(name).strip()).lower()
    hit = apps.get(want) or next((p for k, p in apps.items() if want and (want in k or k in want)), None)
    if hit is None or hit.stem in ("Jarvis", "Finder"):
        return {"ok": False, "error": f"cannot quit '{name}'"}
    def do():
        _, err = _osa("on run a", "-e", "tell application (item 1 of a) to quit", "-e", "end run", hit.stem)
        return {"ok": not err, "error": err[:120]}
    return _confirm(f"退出 {hit.stem}（没保存的内容，应用会自己问你）", do)


def move_file(path="", to="", **_):
    src, dst = _path(path), _path(to, must_exist=False)
    if dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        return {"ok": False, "error": "something with that name is already there"}
    if not dst.parent.is_dir():
        return {"ok": False, "error": "the destination folder does not exist"}
    def do():
        src.rename(dst)
        return {"ok": True}
    same = src.parent == dst.parent
    return _confirm(f"把「{src.name}」改名为「{dst.name}」" if same else f"把「{src.name}」移到「{dst.parent.name}」文件夹", do)


def trash_file(path="", **_):
    src = _path(path)
    if src.parent == HOME.resolve() or src == HOME.resolve():
        return {"ok": False, "error": "top-level folders cannot be trashed by voice"}
    def do():
        _, err = _osa("on run a", "-e", 'tell application "Finder" to delete (POSIX file (item 1 of a) as alias)', "-e", "end run", str(src))
        return {"ok": not err, "error": err[:120]}
    return _confirm(f"把「{src.name}」移到废纸篓（可以从废纸篓放回）", do)


def new_folder(path="", **_):
    q = _path(path, must_exist=False)
    if q.exists() or not q.parent.is_dir():
        return {"ok": False, "error": "already there, or the parent folder does not exist"}
    q.mkdir()
    return {"ok": True, "created": q.name}


def type_text(text="", **_):
    text = str(text or "")[:2000]
    if not text.strip():
        return {"ok": False, "error": "nothing to type"}
    from .anyapp import screen_type                          # changed locally: the same checks for every way of typing
    return screen_type(text)


def run_shortcut(name="", **_):
    names = shortcuts_list()["shortcuts"]
    hit = next((n for n in names if n == name), None) or next((n for n in names if name and name in n), None)
    if not hit:
        return {"ok": False, "error": f"no shortcut named '{name}'", "have": names[:20]}
    def do():
        r = subprocess.run(["shortcuts", "run", hit], capture_output=True, text=True, timeout=120)
        return {"ok": r.returncode == 0, "error": r.stderr.strip()[:120]}
    return _confirm(f"运行快捷指令「{hit}」", do)


def _t(name, desc, props, req=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(req)}}}


S = {"type": "string"}
HINT = (" On this Mac you can: open an installed app (open_app), find files by name (find_files), open a file, folder or "
        "show it in Finder (open_path; use a full path from find_files), open a web address (open_url), take a "
        "screenshot, set volume (set_volume: level 0-100, change like -15, or mute), control music, sleep the display "
        "or switch dark/light (display), make a folder (new_folder). Do these at once and confirm in a few words. "
        "quit_app, move_file (move or rename), trash_file (to the Trash, can be put back), type_text (pastes text into "
        "the front window, never presses Return) and run_shortcut also act at once when the user asks: do it, then say in "
        "one short sentence exactly what you did. If a result says needs_confirmation instead, say what would happen "
        "and ask the user to say 「确认」. Only say done when the result says ok. "
        "Never make up a web address from words you are not sure you heard right: open_url only for a site the user "
        "clearly named; otherwise ask. 飞书 is an app (open_app), not a website. "
        "You cannot delete permanently, send mail, pay, enter passwords, or touch "
        "system and hidden folders: say so plainly if asked.")


def provide():
    g = _guard
    return [
        (_t("open_app", "Open an app installed on this Mac by name (Chinese or English).", {"name": S}, ["name"]), g(open_app)),
        (_t("find_files", "Find files or folders by name in the user's home.", {"query": S, "folder": {**S, "description": "optional folder to look in"}}, ["query"]), g(find_files)),
        (_t("open_path", "Open a file or folder, or show it in Finder.", {"path": S, "reveal": {"type": "boolean", "description": "true = only show it in Finder"}}, ["path"]), g(open_path)),
        (_t("open_url", "Open a web address in the default browser.", {"url": S}, ["url"]), g(open_url)),
        (_t("screenshot", "Save a screenshot of the screen to the Desktop.", {}), g(screenshot)),
        (_t("set_volume", "Set or change the Mac's output volume.",
            {"level": {"type": "integer", "description": "0-100"}, "change": {"type": "integer", "description": "relative, e.g. -15 or 15"},
             "mute": {"type": "boolean"}}), g(set_volume)),
        (_t("music", "Play, pause or skip in Music / Spotify.",
            {"action": {"type": "string", "enum": ["play", "pause", "playpause", "next", "previous"]}}, ["action"]), g(music)),
        (_t("display", "Sleep the display, or switch dark / light appearance.", {"action": {"type": "string", "enum": ["sleep", "dark", "light"]}}, ["action"]), g(display)),
        (_t("new_folder", "Create an empty folder.", {"path": S}, ["path"]), g(new_folder)),
        (_t("shortcuts_list", "Names of the user's macOS Shortcuts.", {}), g(shortcuts_list)),
        (_t("quit_app", "Quit an app. NEEDS the user's 确认.", {"name": S}, ["name"]), g(quit_app)),
        (_t("move_file", "Move or rename a file or folder. NEEDS the user's 确认.", {"path": S, "to": {**S, "description": "new full path, or a folder"}}, ["path", "to"]), g(move_file)),
        (_t("trash_file", "Move a file or folder to the Trash (recoverable). NEEDS the user's 确认.", {"path": S}, ["path"]), g(trash_file)),
        (_t("type_text", "Paste text into the frontmost window. NEEDS the user's 确认.", {"text": S}, ["text"]), g(type_text)),
        (_t("run_shortcut", "Run one of the user's macOS Shortcuts by name. NEEDS the user's 确认.", {"name": S}, ["name"]), g(run_shortcut)),
    ], HINT
