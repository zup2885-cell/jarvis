"""One action waiting for the user's own "确认" (added locally, not upstream).

A tool that changes something that matters does not do it: it calls ask(what, fn) and tells the model to read `what`
back and ask. Only the service runs it, and only when the very next thing the user says is a plain yes (take()).
The language model has no way to confirm on the user's behalf. Anything else the user says drops the action."""
import re
import threading
import time

YES = re.compile(r"^(?:嗯|恩|好|好的|对|对的|是|是的|行|可以|没错|ok|okay)?(?:确认|确定|确认执行|确定执行|执行|执行吧|确认吧|可以执行|发|发吧|发送|发出去|发过去|发给他|发给她|就这样发|好|好的|好吧|对|对的|是|是的|行|行吧|可以|可以的|没错|嗯|嗯嗯|ok|okay|confirm|confirmed|yes|do it)(?:吧|啊|呀|的)?$", re.I)
NO = re.compile(r"取消|不要|别|算了|不用|不行|cancel|no\b|stop", re.I)
TTL = 60
_lock = threading.Lock()
_pending = None            # (expires, what, fn)


def ask(what, fn, force=False):
    """The user's rule since 2026-12-14: "我说什么他就做什么" -> the action runs at once and Jarvis says what it did.
    Put {"ask_first": true} in ~/.jarvis/config.json to get the old behaviour back (wait for 确认)."""
    global _pending, _tries
    from . import config
    if not force and not config.get("ask_first", False):
        try:
            r = fn() or {}
        except Exception as e:
            r = {"ok": False, "error": str(e)[:120]}
        print(f"done at once: {what} -> {r}", flush=True)
        return {"ok": bool(r.get("ok", True)), "done": what, **{k: v for k, v in r.items() if k != "ok" and v not in ("", None)}}
    with _lock:
        _tries=0
        _pending = (time.time() + TTL, what, fn)
    print(f"confirm wanted: {what}", flush=True)
    return {"ok": False, "needs_confirmation": True, "not_done_yet": what, "ask_line": what + ("，发吗？" if what.startswith(("发给", "发微信给")) else "，要做吗？"),
            "say": f"Nothing has been done. Tell the user exactly what would happen ({what}) and ask, in one short sentence, whether to go ahead (they answer 发吧/好/确认, or 不要). "
                   "Do not call this tool again and do not say it is done."}


NEG = re.compile(r"不发|别发|没让|不要|不用|不行|不对|算了|取消|先不|等等|等一下|等会|错了|停|别|cancel|stop|\bno\b",re.I)
_tries = 0


def waiting():
    """What is waiting for the user's answer, or ''."""
    with _lock:
        return _pending[1] if _pending and time.time() <= _pending[0] else ""


def take(text):
    """Only an explicit answer runs the pending action. Status questions never do."""
    global _pending, _tries
    with _lock:
        p = _pending
        if p is None or time.time() > p[0]:
            _pending, _tries = None, 0
            return None
        t = re.sub(r"[\s，。！？,.!?、~～]", "", text or "")
        if not t:                                            # take(""): drop it
            _pending, _tries = None, 0
            return None
        sending=p[1].startswith(("发给", "发微信给")) or "发送" in p[1]
        if NEG.search(t) or re.fullmatch("不|否|没有|不可以|不要了|先放着",t):
            out = ("cancel", p[1])
        elif re.search(r"发了没|发了吗|发出去没|发出去了吗|发送了吗|发了没有|发没发|发给谁|发什么|做了吗|执行了吗|好了没|看到了没",t):
            return ("status",p[1])
        elif re.match(r"^(?:那|现在|请|你|帮我|给我)*(?:打开|切到|切换到|看一下|查一下|搜一下|播放|在访达|在飞书|设置提醒|今天几点|现在几点)",t):
            _pending,_tries=None,0
            return None
        elif ("?" not in text and "？" not in text and
              ((YES.fullmatch(t) and (sending or "发" not in t))
               or re.fullmatch(r"(?:好|好的|可以|确认|行|对|没错|就这样|没问题)?(?:去做吧|去做|做吧|执行吧|确认执行|就这么做|继续执行|可以了|好的好的)",t)
               or (sending and re.fullmatch(r"(?:嗯|好|好的|那|你|可以|确认|就|赶紧|直接|现在|帮我)*(?:发|发送|发出去|发过去|发给他|发给她)(?:吧|啊|呀|就行|就可以了)?",t)))):
            out=("run",p[1],p[2])
        else:
            _tries += 1
            if _tries <= 2:
                _pending = (time.time() + TTL, p[1], p[2])   # still waiting
                return ("unclear", p[1])
            out = ("cancel", p[1])
        _pending, _tries = None, 0
        return out
