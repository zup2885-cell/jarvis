"""Reminders and timers (added locally, not upstream): "二十分钟后叫我", "每周三晚上七点提醒我健身".

Kept in ~/.jarvis/reminders.json. A small thread checks every few seconds; when one is due Jarvis appears (the
desktop orb), says it, and a macOS notification is shown as well. If the user is mid-conversation it waits for a
quiet moment. The day plan (manage_schedule) is separate: that one is a list shown on screen, this one rings."""
import json
import subprocess
import threading
import time
from datetime import datetime, timedelta

from ..paths import DATA

FILE = DATA / "reminders.json"
REPEATS = ("none", "daily", "weekdays", "weekly")
_lock = threading.RLock()
_ctx = None


def _load():
    try:
        v = json.loads(FILE.read_text(encoding="utf-8"))
        return v if isinstance(v, list) else []
    except Exception:
        return []


def _save(items):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def _when(at="", in_minutes=None):
    now = datetime.now()
    if in_minutes not in (None, ""):
        return now + timedelta(minutes=float(in_minutes))
    at = str(at or "").strip().replace("T", " ").replace("：", ":")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(at, fmt)
        except ValueError:
            pass
    t = datetime.strptime(at, "%H:%M")                    # only a time: today, or tomorrow if it has passed
    d = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    return d if d > now else d + timedelta(days=1)


def _next(d, repeat):
    now = datetime.now()
    while True:
        d += timedelta(days=7 if repeat == "weekly" else 1)
        if d > now and not (repeat == "weekdays" and d.weekday() >= 5):
            return d


def _show(it):
    return {"id": it["id"], "text": it["text"], "at": it["at"], "repeat": it.get("repeat", "none")}


def set_reminder(text="", at="", in_minutes=None, repeat="none", **_):
    text = str(text or "").strip()
    if not text:
        return {"ok": False, "error": "nothing to remind about"}
    try:
        d = _when(at, in_minutes)
    except Exception:
        return {"ok": False, "error": "time not understood: use in_minutes, or at as 'YYYY-MM-DD HH:MM' or 'HH:MM'"}
    repeat = repeat if repeat in REPEATS else "none"
    if d <= datetime.now() - timedelta(minutes=1):
        return {"ok": False, "error": "that time has already passed"}
    with _lock:
        items = _load()
        it = {"id": max([i["id"] for i in items] + [0]) + 1, "text": text[:200],
              "at": d.strftime("%Y-%m-%d %H:%M:%S"), "repeat": repeat}
        items.append(it)
        _save(items)
    return {"ok": True, **_show(it), "weekday": "一二三四五六日"[d.weekday()]}


def list_reminders(**_):
    with _lock:
        return {"ok": True, "now": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "reminders": [_show(i) for i in sorted(_load(), key=lambda i: i["at"])]}


def cancel_reminder(id=None, **_):
    with _lock:
        items = _load()
        keep = [i for i in items if i["id"] != id]
        if len(keep) == len(items):
            return {"ok": False, "error": "no reminder with that id; call list_reminders"}
        _save(keep)
    return {"ok": True, "cancelled": id}


def today():
    """Reminders still to come today, for the morning brief."""
    day = datetime.now().strftime("%Y-%m-%d")
    return [i for i in sorted(_load(), key=lambda i: i["at"]) if i["at"].startswith(day)]


def _notify(text):
    try:
        subprocess.run(["osascript", "-e", "on run a", "-e", 'display notification (item 1 of a) with title "Jarvis 提醒" sound name "Glass"',
                        "-e", "end run", text], timeout=5, capture_output=True)
    except Exception:
        pass


def _tick():
    notified = set()
    while True:
        time.sleep(4)
        try:
            now = datetime.now()
            with _lock:
                due = [i for i in _load() if datetime.strptime(i["at"], "%Y-%m-%d %H:%M:%S") <= now]
            for it in due:
                k = (it["id"], it["at"])
                if k not in notified:
                    notified.add(k)
                    _notify(it["text"])
                late = (now - datetime.strptime(it["at"], "%Y-%m-%d %H:%M:%S")).total_seconds()
                said = False
                if _ctx is not None:
                    line = f"提醒您：{it['text']}。"
                    said = _ctx.say_alone(line, line)
                if said or late > 1800:                                    # after half an hour the notification has to do
                    print(f"reminder {'said' if said else 'missed'}: {it['text']}", flush=True)
                    with _lock:
                        items = [i for i in _load() if i["id"] != it["id"]]
                        if it.get("repeat", "none") != "none":
                            items.append({**it, "at": _next(datetime.strptime(it["at"], "%Y-%m-%d %H:%M:%S"), it["repeat"]).strftime("%Y-%m-%d %H:%M:%S")})
                        _save(items)
        except Exception as e:
            print(f"reminders: {type(e).__name__}: {e}", flush=True)


def bind(ctx):
    global _ctx
    first = _ctx is None
    _ctx = ctx
    if first:
        threading.Thread(target=_tick, daemon=True).start()


def _t(name, desc, props, req=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(req)}}}


HINT = (" You can ring the user at a time with set_reminder: for 'in 20 minutes' pass in_minutes; for a clock time pass at "
        "('HH:MM', or 'YYYY-MM-DD HH:MM' worked out from the current date); 'every day/weekday/week' is repeat, and for "
        "weekly the at must carry the DATE of the first such weekday (每周三 = the coming Wednesday's date). Use it "
        "whenever they say 提醒我/叫我/到时候告诉我. After setting one, confirm the time in one short sentence. "
        "list_reminders before cancelling or when asked what is set.")


def provide():
    return [
        (_t("set_reminder", "Ring the user at a time: Jarvis appears and says the text aloud. Timers too.",
            {"text": {"type": "string", "description": "what to say, in the user's language, e.g. 该去健身了"},
             "in_minutes": {"type": "number", "description": "minutes from now, for 'in N minutes/hours'"},
             "at": {"type": "string", "description": "'HH:MM' (24h; next time it comes) or 'YYYY-MM-DD HH:MM'"},
             "repeat": {"type": "string", "enum": list(REPEATS)}}, ["text"]), set_reminder),
        (_t("list_reminders", "All reminders that are set, with ids.", {}), list_reminders),
        (_t("cancel_reminder", "Cancel one reminder by id.", {"id": {"type": "integer"}}, ["id"]), cancel_reminder),
    ], HINT
