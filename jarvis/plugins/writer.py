"""Writing on request (added locally, not upstream): "帮我写一篇……" -> Jarvis writes it into a file and says when it is ready.

The user talks, Jarvis writes. The text is written by a second, longer model call (the spoken reply stays short),
saved as Markdown in  ~/Desktop/热点雷达和openfilm/Jarvis写的/  (config {"writer": {"dir": "...", "open": true}}),
opened on screen, and then Jarvis says it is done. "改短一点 / 换个标题" revises the last one (the version before
is kept next to it as  ….上一版.md). "念给我听" reads it back, "复制一下" puts it on the clipboard.

It only ever writes inside that one folder. It does not send anything anywhere: a letter or a message is a draft
for the user to send themselves."""
import json
import re
import subprocess
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from .. import config
from ..paths import DATA

STATE = DATA / "writer.json"
_ctx = None
_busy = {"on": False, "what": "", "since": 0.0}

KINDS = {
    "文案": "短视频发布文案。分三块写：## 抖音、## 视频号、## 小红书。每块各有：标题（一行，不超过20字）、正文、话题（3到5个，带#）。"
            "三个平台各写各的，不要互相照抄：抖音口语、有钩子；视频号稳重、对老板和管理者说话；小红书像笔记，可以分点。"
            "正文一律极短：抖音和视频号一两句话，小红书不超过五行。",
    "口播稿": "短视频口播稿，是要对着镜头念的。开头三秒先给钩子，句子短，一句一行，说人话，不要书面语，结尾一句收住。"
              "没说时长就按一分钟左右（约260字）写。",
    "选题": "选题清单。每个选题一条：选题标题、一句话说清角度、一句开头钩子。没说数量就给五个。",
    "邮件": "一封可以直接发出去的邮件：先一行「主题：……」，再正文。礼貌、简洁、先说事。只是草稿，由用户自己发。",
    "消息": "一条可以直接发出去的聊天消息（微信或飞书）。短，口语，有礼貌，不要标题和分点。只是草稿，由用户自己发。",
    "总结": "一份总结。先一句话结论，再分点，每点一两句。",
    "方案": "一份方案。结构：目标、现状、做法（分步骤）、需要的资源、时间安排、风险。用小标题，每部分简短具体。",
    "文章": "一篇完整的文章，有标题、有小标题，段落不要太长。",
    "其他": "按用户说的来写，结构清楚。",
}


def folder():
    p = config.section("writer").get("dir")
    if p:
        return Path(p).expanduser()
    d = Path.home() / "Desktop" / "热点雷达和openfilm"
    return (d if d.is_dir() else DATA) / "Jarvis写的"


def _state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _last():
    p = _state().get("last")
    p = Path(p) if p else None
    return p if p and p.exists() and folder() in p.parents else None


def _notes():
    """What Jarvis already knows about the user, so the writing fits them."""
    try:
        t = (DATA / "memory" / "notes.md").read_text(encoding="utf-8").strip()
        return t[-900:]
    except Exception:
        return ""


def _llm(system, user, max_tokens=2400):
    base, key, model = config.llm()
    if not base or not key:
        raise RuntimeError("no language model set up")
    body = {"model": config.section("writer").get("model") or model, "max_tokens": max_tokens, "temperature": 0.7,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if "deepseek" in base:
        body["thinking"] = {"type": "disabled"}
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=150) as r:
        from .. import usage_meter
        packet=json.loads(r.read())
        usage_meter.record(base,packet.get("usage"),"writer")
        text = packet["choices"][0]["message"]["content"].strip()
    text = re.sub(r"^```(?:markdown|md)?\s*\n|\n```\s*$", "", text).strip()
    if not text:
        raise RuntimeError("empty text")
    return text


BASE = ("你在替用户写一份要落成文件的文字，不是在说话。只输出成品本身，用 Markdown，第一行是「# 标题」。"
        "不要任何开场白、解释、结尾的客套话，也不要说「以下是」。用用户的语言（默认简体中文）。"
        "内容要具体，用用户给的事实，不要编造数字、人名、案例；用户没给而又必须有的地方写成【待补：……】。")


def _title(text, fallback):
    m = re.search(r"^#\s*(.+)$", text, re.M) or re.search(r"^主题[：:]\s*(.+)$", text, re.M)
    t = (m.group(1) if m else fallback or "未命名").strip()
    return re.sub(r'[\\/:*?"<>|\n\r#]+', " ", t).strip()[:28] or "未命名"


def _speak(line):
    if _ctx is None:
        return
    try:
        if not _ctx.say_alone(line, line):
            _ctx.narrate(line, line)
    except Exception as e:
        print("writer: could not speak:", type(e).__name__, flush=True)


def _show(p):
    if config.section("writer").get("open", True):
        subprocess.run(["open", str(p)], capture_output=True, timeout=10)


def _job(fn, what):
    def work():
        try:
            line = fn()
        except Exception as e:
            print("writer failed:", type(e).__name__, str(e)[:120], flush=True)
            line = f"抱歉，{what}没写成，等会儿再让我试一次。"
        finally:
            _busy["on"] = False
        _speak(line)
    _busy.update(on=True, what=what, since=time.time())
    threading.Thread(target=work, daemon=True).start()


def _running():
    if _busy["on"] and time.time() - _busy["since"] < 200:
        return {"ok": False, "error": f"still writing: {_busy['what']}", "say": "上一份还在写，马上好。"}


def write_doc(kind="其他", brief="", title="", length="", **_):
    brief = str(brief or "").strip()
    if len(brief) < 4:
        return {"ok": False, "error": "nothing to write about yet; ask the user what it should say"}
    r = _running()
    if r:
        return r
    kind = kind if kind in KINDS else "其他"
    title = str(title or "").strip()

    def run():
        notes = _notes()
        text = _llm(BASE + "\n这次要写的是：" + KINDS[kind] + (f"\n篇幅：{length}。" if length else "")
                    + (f"\n关于用户，你已经知道的（有用才用）：\n{notes}" if notes else ""),
                    (f"标题用：{title}\n" if title else "") + "用户的要求和给的内容：\n" + brief)
        d = folder()
        d.mkdir(parents=True, exist_ok=True)
        name = _title(text, title)
        p = d / f"{datetime.now():%m%d-%H%M} {kind}-{name}.md"
        p.write_text(text + "\n", encoding="utf-8")
        STATE.write_text(json.dumps({"last": str(p), "kind": kind, "brief": brief[:3000]}, ensure_ascii=False), encoding="utf-8")
        _show(p)
        print(f"writer: wrote {p.name} ({len(text)} chars)", flush=True)
        return f"写好了，{kind}《{name}》，已经打开放在你面前了。想改哪里直接说。"

    _job(run, f"{kind}{'《' + title + '》' if title else ''}")
    return {"ok": True, "status": "writing in the background, about half a minute",
            "say": "Tell the user in one short sentence that you are writing it now and will say when it is ready. Do not recite any content."}


def revise_doc(instruction="", **_):
    instruction = str(instruction or "").strip()
    p = _last()
    if not p:
        return {"ok": False, "error": "there is no document to revise yet"}
    if len(instruction) < 2:
        return {"ok": False, "error": "ask the user what to change"}
    r = _running()
    if r:
        return r
    st = _state()

    def run():
        old = p.read_text(encoding="utf-8")
        text = _llm(BASE + "\n这次是修改一份已有的稿子。只按用户的修改要求动，没提到的地方保持原样；输出修改后的完整全文。"
                    "\n这份稿子的体裁要求：" + KINDS.get(st.get("kind"), KINDS["其他"]),
                    f"原稿：\n{old}\n\n修改要求：{instruction}")
        p.with_name(p.stem + ".上一版.md").write_text(old, encoding="utf-8")
        p.write_text(text + "\n", encoding="utf-8")
        _show(p)
        print(f"writer: revised {p.name} ({len(old)} -> {len(text)} chars)", flush=True)
        return "改好了，你再看看。上一版我也留着。"

    _job(run, "修改")
    return {"ok": True, "status": "revising in the background",
            "say": "Tell the user in one short sentence that you are changing it now."}


def read_doc(start=0, **_):
    p = _last()
    if not p:
        return {"ok": False, "error": "no document yet"}
    text = re.sub(r"[#*`>\-]{1,3} ?|\[|\]\([^)]*\)", "", p.read_text(encoding="utf-8")).strip()
    start = max(0, int(start or 0))
    part = text[start:start + 500]
    return {"ok": True, "file": p.name, "text": part, "next_start": start + 500 if start + 500 < len(text) else None,
            "total_chars": len(text), "say": "Read `text` aloud as it is. If next_start is not null, ask whether to go on."}


def copy_doc(**_):
    p = _last()
    if not p:
        return {"ok": False, "error": "no document yet"}
    subprocess.run(["pbcopy"], input=p.read_text(encoding="utf-8").encode(), timeout=10)
    return {"ok": True, "copied": p.name}


def list_docs(**_):
    try:
        fs = sorted((f for f in folder().glob("*.md") if not f.name.endswith(".上一版.md")), key=lambda f: f.stat().st_mtime)[-8:]
    except Exception:
        fs = []
    return {"ok": True, "count": len(fs), "folder": str(folder()), "docs": [f.stem for f in fs]}


def wants(text):
    """"帮我写一篇……" must really start the writing, not be answered by talking."""
    t = text or ""
    if re.search(r"(?:帮我|给我|替我|你来|你帮我)(?:再)?(?:写|起草|拟|出|整理|总结)(?:一|个|篇|份|段|封|条|下|点|几|三|五|十|\d)", t) and len(t) >= 9:
        return "write_doc"


def bind(ctx):
    global _ctx
    _ctx = ctx


def _t(name, desc, props, req=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(req)}}}


HINT = (" Writing for the user: when they ask you to write something to keep or use (帮我写/给我写/起草/出几个选题/写个文案/写封邮件/"
        "写个方案/总结成一份…), call write_doc. Put EVERYTHING they said about it into `brief`, in their words, including facts, "
        "names, numbers, tone and audience from earlier in this conversation; never shorten it. Pick `kind` from: "
        + "、".join(KINDS) + ". The text is written in the background into a file and you will announce it yourself when it "
        "is ready, so after the call only say one short line (写着呢，好了叫你) and never speak the document's content. "
        "If they gave almost nothing to go on (just 帮我写个东西), ask one question first instead of calling. "
        "To change the last one (改短点/换个标题/第二段重写/语气再硬一点) call revise_doc with their words. "
        "念给我听 -> read_doc; 复制一下 -> copy_doc; 你写过什么 -> list_docs. "
        "You only write drafts into the user's folder: you do not send emails or messages, say so if asked to send. "
        "A short spoken answer (one or two sentences, e.g. 这句话怎么说更好) needs no tool: just say it.")


def provide():
    return [
        (_t("write_doc", "Write a document for the user into a file (runs in the background; Jarvis announces it when done).",
            {"kind": {"type": "string", "enum": list(KINDS)},
             "brief": {"type": "string", "description": "everything the user said it should contain, in full"},
             "title": {"type": "string", "description": "only if the user named one"},
             "length": {"type": "string", "description": "only if the user said, e.g. 300字 / 一分钟 / 三个"}}, ["kind", "brief"]), write_doc),
        (_t("revise_doc", "Change the last written document as the user says; the earlier version is kept.",
            {"instruction": {"type": "string"}}, ["instruction"]), revise_doc),
        (_t("read_doc", "Get the text of the last written document to read aloud, 500 characters at a time.",
            {"start": {"type": "integer"}}), read_doc),
        (_t("copy_doc", "Copy the last written document to the clipboard.", {}), copy_doc),
        (_t("list_docs", "List the documents Jarvis has written recently.", {}), list_docs),
    ], HINT
