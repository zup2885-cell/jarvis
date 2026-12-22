"""Wake phrase text checks, ported from the old Jarvis wake-phrase.js.

KWS gives a fast acoustic hit; this second check runs on the ASR text so TV
audio or a sentence that merely sounds close does not wake Jarvis.
"""
import re

STRONG = [
    "艾拉", "爱拉", "艾啦", "爱啦", "艾辣", "爱辣", "埃拉", "哀拉", "蔼拉", "艾喇", "哎拉", "唉拉",
    "艾娜", "爱娜", "aila", "ella",
]
PREFIX = ["hi", "hey", "hello", "嗨", "嘿", "hai", "海", "害", "还", "喂", "哎", "你好"]
_PUNCT = re.compile(r"[\s\"'`~!@#$%^&*()_+\-=\[\]{};:,.<>/?\\|，。！？、；：“”‘’（）【】《》…—]")


def compact(text: str) -> str:
    return _PUNCT.sub("", (text or "").lower())


_GREET = re.compile(r"^\s*(?:hi|hey|hay|hello|hallo|hai|嗨|嘿)(?![a-z])[\s,，.。!！?？~～-]*", re.I)
_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*|[\u4e00-\u9fff]+")
_NOT_NAME = {"everyone", "everybody", "guys", "all", "there", "folks", "friends", "you", "i", "i'm", "im", "it's",
             "its", "this", "that", "so", "and", "the", "a", "an", "how", "what", "welcome", "today", "good", "my", "we"}


def greet_wake(text: str):
    """'Hi <anything>' as a wake: the name after the greeting is often misheard (Travis, Joey, Jovis, Davis...).
    Returns (woke, command). Short utterances ('Hi.', 'Hi a book') wake with no command; 'Hi Travis, open the
    light' wakes with 'open the light'; long greetings to other people ('Hi everyone, welcome...') do not wake."""
    raw = (text or "").strip()
    g = _GREET.match(raw)
    if not g:
        return False, ""
    rest = raw[g.end():]
    words = _WORD.findall(rest)
    if not words:
        return True, ""
    first = words[0]
    namey = first.lower() not in _NOT_NAME and (first[:1].isupper() or not first.isascii() or len(words) <= 2)
    if not namey:
        return (len(words) <= 2), ""
    at = rest.find(first) + len(first)
    cmd = re.sub(r"^[\s,，。.!！?？、:：~～'’s]+", "", rest[at:]).strip()
    if cmd.isascii() and len(_WORD.findall(cmd)) <= 1 and len(words) <= 3:
        cmd = ""
    return True, cmd


# ---- added locally: match the name by SOUND. The recogniser writes "贾维斯" in many ways (找找回事, 假为是, 炸微丝...) and no
# list of characters keeps up; the syllables stay close. Toneless pinyin comes from macOS itself, nothing to install.
_S1 = {"ai", "ei"}
_S2 = {"la", "na"}
_HAN = re.compile(r"[\u4e00-\u9fff]")


def _syllables(text: str):
    """[(syllable, index of the character)] for the Chinese characters of text; [] when it cannot be worked out."""
    try:
        from Foundation import NSString
    except Exception:
        return []
    out = []
    for i, ch in enumerate(text):
        if _HAN.match(ch):
            s = NSString.stringWithString_(ch).stringByApplyingTransform_reverse_("Any-Latin; Latin-ASCII", False)
            out.append((str(s or "").strip().lower(), i))
    return out


def sound_wake(text: str, trusted: bool = False):
    """(start, end) of something that sounds like 艾拉 near the start of text, else None."""
    syl = _syllables(text)
    lim = len(syl) - 1 if trusted else min(len(syl) - 1, 3)
    for k in range(max(0, lim)):
        a, b = syl[k][0], syl[k + 1][0]
        if a in _S1 and b in _S2:
            if not trusted:
                head = [s for s, _ in syl[:k]]
                if any(h not in ("hai", "hei", "wei", "ai", "ei", "ni", "hao") for h in head):
                    continue
            return syl[k][1], syl[k + 1][1] + 1
    return None


def split_wake(text: str, trusted: bool = False):
    """Return (woke, command). command is what follows the wake phrase.
    trusted=True means the acoustic detector already heard the full wake phrase, so earlier
    words (TV, chatter) may precede it and the last wake word marks where the command starts."""
    raw = text or ""
    low = raw.lower()
    best = None
    for tok in STRONG:
        i = low.rfind(tok) if trusted else low.find(tok)
        if i >= 0 and (best is None or (i > best[0] if trusted else i < best[0])):
            best = (i, i + len(tok))
    if best is None:
        m = re.search(r"[艾爱埃哀蔼哎唉][拉啦辣喇娜纳呐]", low[:10])
        if m:
            best = (m.start(), m.end())
        else:
            snd = sound_wake(raw, trusted)
            if snd is None:
                return False, ""
            best, low = snd, raw.lower()
            cmd = re.sub(r"^[\s,，。.!！?？、:：~～]+", "", raw[best[1]:]).strip()
            return True, cmd
    # the wake phrase must open the utterance (allow a greeting before it)
    head = "" if trusted else compact(low[: best[0]])
    latin = low[best[0]:best[1]].isascii()
    if head and not any(head == compact(p) for p in PREFIX) and len(head) > (4 if latin else 2):
        return False, ""
    cmd = raw[best[1]:]
    cmd = re.sub(r"^[\s,，。.!！?？、:：~～]+", "", cmd).strip()
    return True, cmd
