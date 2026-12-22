"""Spoken notes (added locally, not upstream): "记一下，选题想法是……" goes into one Markdown file the user can open.

File: config {"ideas": {"file": "..."}}, else ~/Desktop/热点雷达和openfilm/Jarvis灵感记录.md if that folder
exists, else ~/.jarvis/ideas.md. One line per note:  - [2026-12-14 21:40] #选题 文字"""
import re
from datetime import datetime, timedelta
from pathlib import Path

from .. import config
from ..paths import DATA

LINE = re.compile(r"^- \[(\d{4}-\d\d-\d\d \d\d:\d\d)\] (?:#(\S+) )?(.*)$")


def path():
    p = config.section("ideas").get("file")
    if p:
        return Path(p).expanduser()
    d = Path.home() / "Desktop" / "热点雷达和openfilm"
    return d / "Jarvis灵感记录.md" if d.is_dir() else DATA / "ideas.md"


def save_idea(text="", tag="", **_):
    text = " ".join(str(text or "").split())
    if not text:
        return {"ok": False, "error": "empty note"}
    tag = re.sub(r"[\s#]", "", str(tag or ""))[:12]
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("# Jarvis 灵感记录\n\n对 Jarvis 说「记一下……」，就会记在这里。\n\n", encoding="utf-8")
    with p.open("a", encoding="utf-8") as f:
        f.write(f"- [{datetime.now():%Y-%m-%d %H:%M}] {'#' + tag + ' ' if tag else ''}{text}\n")
    return {"ok": True, "saved": text, "tag": tag, "file": p.name}


def list_ideas(days=7, query="", tag="", **_):
    try:
        rows = [LINE.match(l) for l in path().read_text(encoding="utf-8").splitlines()]
    except Exception:
        rows = []
    since = (datetime.now() - timedelta(days=float(days or 7))).strftime("%Y-%m-%d %H:%M")
    out = [{"time": m[1], "tag": m[2] or "", "text": m[3]} for m in rows if m and m[1] >= since
           and (not query or query in m[3]) and (not tag or tag == (m[2] or ""))]
    return {"ok": True, "count": len(out), "notes": out[-30:]}


def _t(name, desc, props, req=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(req)}}}


HINT = (" When the user says 记一下/记个灵感/记个选题/帮我记下来 followed by an idea, call save_idea with their words "
        "(tidied, not shortened) and a one-word tag such as 选题, 文案, 想法, 待办; then confirm in a few words. "
        "This is their idea notebook, not a fact about them (that is remember_fact) and not a timed reminder. "
        "For 'what did I note' call list_ideas.")


def provide():
    return [
        (_t("save_idea", "Write one idea or note into the user's idea notebook file.",
            {"text": {"type": "string"}, "tag": {"type": "string", "description": "one word, e.g. 选题"}}, ["text"]), save_idea),
        (_t("list_ideas", "Read back notes from the idea notebook.",
            {"days": {"type": "number", "description": "how far back, default 7"},
             "query": {"type": "string", "description": "only notes containing this"}, "tag": {"type": "string"}}), list_ideas),
    ], HINT
