"""Office work by plain rules, no language model (added locally): to-dos, finding files, the daily report, PDF, sums.
Called from plugins/work.py. Nothing is sent or deleted; new files get new names and never replace one that is there."""
import json
import re
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from ..paths import DATA

TODO = DATA / "todo.json"
DESK = Path.home() / "Desktop"
OUT = DESK / "Jarvis 办公"
_found = {"at": 0.0, "files": []}
CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

ADD = re.compile(r"^(?:你|请|帮我|给我|麻烦)*(?:记|加|添加|新建|新增)(?:一?个|一?条|一?下)?(?:待办|任务)(?:事项)?(?:是|说|，|：|:)*(?P<w>.{2,60})$|^(?:待办|任务)(?:加|添加|记)(?:一?个|一?条|上)?(?P<v>.{2,60})$")
LIST = re.compile(r"^我?(?:现在|今天)?还?有(?:什么|哪些)(?:事|事情)?(?:还)?(?:没做|没完成|没做完|没弄)(?:的|完)?$|^(?:看看|看一下|念一下|说说|打开)?(?:我的|我)?(?:还有|今天)*(?:有)?(?:什么|哪些)?(?:待办|任务|事情|事)(?:事项|列表|清单)?(?:没做|没完成|没做完|没弄|还没做)?(?:有哪些|有什么|呢)?$")
DONE = re.compile(r"^(?:待办|任务)?(?:第(?P<k>\d|[一二两三四五六七八九十])(?:个|条|件)|(?P<w>.{2,24}?))(?:已经|都|我)?(?:做完了|完成了|搞定了|弄完了|弄好了|办完了|划掉)$")
FIND = re.compile(r"^(?:你|请|帮我|给我|麻烦)*(?:找|查找|搜)(?:一?下|到|找|出来)?(?:我的|那个|一个|昨天的|电脑里的?|桌面上的?)*(?P<w>.{1,24}?)(?:的)?(?P<k>文件|文档|合同|表格|PPT|ppt|PDF|pdf|照片|图片|视频|方案|报价单|发票)(?:在哪里?|放哪了?|出来)?$|^(?P<x>.{2,20}?)(?:的)?(?P<y>文件|文档|合同|表格|PPT|ppt|PDF|pdf|方案|报价单|发票)(?:在哪里?|在哪儿|放哪了?|放哪里了)$")
NTH = re.compile(r"^(?:打开|要|看)?第(?P<k>[1-9一二两三四五六七八九])个(?:打开|文件)?$")
REPORT = re.compile(r"^(?:你|请|帮我|给我|麻烦)*(?:写|出|做|整理|生成|总结)(?:一?个|一?份|一?下)?(?:今天的?|这周的?|本周的?|我的)*(?P<k>日报|周报|工作总结|今天的工作|这周的工作)$|^(?P<q>今天|这周|本周)我?(?:都)?(?:做了什么|干了什么|做了哪些事|完成了什么)$")
PDF = re.compile(r"^(?:你|请|帮我|给我|麻烦)*(?:把|将)?(?:选中的?|这些|这几个|这个)?(?:文件|图片|照片|PDF|pdf)?(?:合并|合成|合起来|转|转换|变|做|存)(?:成|为|到|一下)*(?:一?个)?(?:PDF|pdf)(?:文件)?$", re.I)
SUM = re.compile(r"^(?:你|请|帮我)*(?:算一?下|计算一?下|算|计算)?(?P<e>[\d一二两三四五六七八九十百千万亿点零.%()（）+\-*/×÷xX加减乘除以的打折百分之]+?)(?:等于|是|得)?(?:多少|几)?$")


def _todo():
    try:
        return json.loads(TODO.read_text(encoding="utf-8"))
    except Exception:
        return []


def _keep(rows):
    tmp = TODO.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows[-400:], ensure_ascii=False, indent=1), encoding="utf-8"); tmp.replace(TODO)


def _open():
    return [x for x in _todo() if not x.get("done")]


def _k(s):
    return int(s) if s.isdigit() else CN.get(s, 0)


def todo(raw, t, on_sentence):
    m = ADD.match(re.sub(r"\s+", "", raw).strip("。！!"))
    if m:
        w = (m["w"] or m["v"]).strip("，：:。 ")
        if re.search(r"^(有哪些|有什么|列表|清单)", w):
            return None
        rows = _todo(); rows.append({"text": w, "at": f"{datetime.now():%Y-%m-%d %H:%M}"}); _keep(rows)
        return f"记下了，{w}。现在一共{len(_open())}件没做。"
    if LIST.match(t) and re.search(r"待办|任务|没做|没完成|没弄", t):
        rows = _open()
        if not rows:
            return "没有待办，都清了。"
        from . import stage
        say = f"还有{len(rows)}件。" + "".join(f"第{k + 1}，{x['text'][:24]}。" for k, x in enumerate(rows[:5])) + ("做完哪个，就说，第几个做完了。")
        if on_sentence and stage.on():
            return stage.show([{"kind": "object", "en": "TO DO", "title": f"{len(rows)} 件没做", "shape": "check", "side": "l", "items": [{"t": str(k + 1), "text": x["text"][:22]} for k, x in enumerate(rows[:5])], "say": say}], raw, on_sentence)
        return say
    m = DONE.match(t)
    if m and _open():
        rows = _todo(); left = [x for x in rows if not x.get("done")]
        if m["k"]:
            hit = left[_k(m["k"]) - 1] if 0 < _k(m["k"]) <= len(left) else None
        else:
            hit = next((x for x in left if m["w"] in x["text"] or x["text"] in m["w"]), None)
        if hit:
            hit["done"] = f"{datetime.now():%Y-%m-%d %H:%M}"; _keep(rows)
            n = len(left) - 1
            return f"好，{hit['text'][:24]}，划掉了。" + (f"还剩{n}件。" if n else "全做完了，漂亮。")
        if m["k"]:
            return f"没有第{m['k']}个，现在只有{len(left)}件。"
    return None


EXT = {"表格": "xlsx xls csv numbers", "PPT": "pptx ppt key", "PDF": "pdf", "照片": "jpg jpeg png heic", "图片": "jpg jpeg png heic webp", "视频": "mp4 mov m4v", "文档": "docx doc pages md txt pdf"}


def find(raw, t, on_sentence):
    m = NTH.match(t)
    if m and time.time() - _found["at"] < 180 and _found["files"]:
        k = _k(m["k"])
        if k <= len(_found["files"]):
            return _show(_found["files"][k - 1])
    m = FIND.match(t)
    if not m:
        return None
    w, kind = (m["w"] or m["x"] or ""), (m["k"] or m["y"])
    word = w if kind in ("文件", *EXT, "ppt", "pdf") else w + kind
    if not word or re.search(r"网上|新闻|他|她|附近", w):
        return None
    q = re.sub(r'["\\*]', "", word)
    r = subprocess.run(["mdfind", "-onlyin", str(Path.home()), "-name", q], capture_output=True, text=True, timeout=12)
    files = [Path(l) for l in r.stdout.splitlines() if "/Library/" not in l and "/." not in l and "/node_modules/" not in l]
    ext = EXT.get(kind.upper() if kind.isascii() else kind, "").split()
    files = [f for f in files if f.exists() and (f.suffix.lower()[1:] in ext if ext else True)]
    files.sort(key=lambda f: -f.stat().st_mtime)
    if not files:
        return f"没找到名字带「{q}」的{kind}。换个词再说一次。"
    _found.update(at=time.time(), files=files[:5])
    if len(files) == 1:
        return _show(files[0])
    from . import stage
    say = f"找到{len(files)}个，最近改过的是{files[0].stem[:20]}。要哪个，就说，打开第几个。"
    if on_sentence and stage.on():
        return stage.show([{"kind": "object", "en": "FILES", "title": f"{q} · {len(files)} 个", "shape": "doc", "side": "l", "wide": 1, "items": [{"t": str(k + 1), "text": f.name[:34], "note": f"{datetime.fromtimestamp(f.stat().st_mtime):%m-%d %H:%M} · {f.parent.name}"} for k, f in enumerate(files[:5])], "say": say}], raw, on_sentence)
    return say


def _show(f):
    from . import mac
    r = mac._guard(mac.open_path)(path=str(f))
    return f"打开了，{f.stem[:24]}。" if r.get("ok") else "这个打不开。"


def report(raw, t, on_sentence):
    m = REPORT.match(t)
    if not m:
        return None
    from .. import schedule
    week = "周" in t
    days = [date.today() - timedelta(days=k) for k in range(date.today().weekday(), -1, -1)] if week else [date.today()]
    did, todo_, files = [], [], []
    for d in days:
        for x in schedule.load(d.isoformat())["items"]:
            (did if x.get("done") else todo_).append((f"{d:%m-%d} " if week else "") + f"{x.get('start', '')} {x['title']}".strip() + (f"（{x['note']}）" if x.get("note") else ""))
    first = days[0].isoformat()
    did += [x["text"] for x in _todo() if x.get("done") and x["done"][:10] >= first]
    left = [x["text"] for x in _open()]
    t0 = datetime.combine(days[0], datetime.min.time()).timestamp()
    for root in (DESK, Path.home() / "Documents"):
        r = subprocess.run(["find", str(root), "-maxdepth", "4", "-type", "f", "-newermt", f"{days[0]:%Y-%m-%d} 00:00:00", "-not", "-path", "*/.*", "-not", "-path", "*/node_modules/*", "-not", "-path", "*.app/*"], capture_output=True, text=True, timeout=20)
        files += [Path(l) for l in r.stdout.splitlines()]
    work = {".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".pdf", ".md", ".pages", ".numbers", ".key", ".mp4", ".mov", ".psd"}
    files = sorted({f for f in files if f.suffix.lower() in work and f.exists() and f.stat().st_mtime >= t0 and OUT not in f.parents}, key=lambda f: -f.stat().st_mtime)[:12]
    if not did and not todo_ and not left and not files:
        return "今天没有记录，写不出来。你先说做了什么，比如，记个待办，然后说做完了。"
    kind = "周报" if week else "日报"
    part = lambda h, rows: f"## {h}\n" + ("\n".join(f"- {x}" for x in rows) if rows else "- （没有记录）") + "\n\n"
    body = f"# {kind} {days[0]:%Y-%m-%d}" + (f" 到 {days[-1]:%m-%d}" if week else "") + "\n\n" + part("完成", did) + part("还没做完", todo_ + left) + part("改过的文件", [f"{f.name}" for f in files])
    OUT.mkdir(parents=True, exist_ok=True)
    f = _new(OUT / f"{kind} {date.today():%Y-%m-%d}.md"); f.write_text(body, encoding="utf-8")
    subprocess.run(["open", "-a", "TextEdit", str(f)], timeout=10)
    return f"{kind}写好了，也打开了。完成{len(did)}件，没做完{len(todo_) + len(left)}件，改过{len(files)}个文件。你看一遍，再发给老板。"


def _new(f):
    k, g = 2, f
    while g.exists():
        g = f.with_name(f"{f.stem} {k}{f.suffix}"); k += 1
    return g


def picked():
    """What is selected in Finder."""
    r = subprocess.run(["osascript", "-e", 'tell application "Finder"\nset out to ""\nrepeat with x in (get selection)\nset out to out & POSIX path of (x as alias) & linefeed\nend repeat\nreturn out\nend tell'], capture_output=True, text=True, timeout=30)
    return [Path(l) for l in r.stdout.splitlines() if l.strip()] if r.returncode == 0 else None


def to_pdf(files, out):
    """Pictures and PDF files, in the order of their names, into one PDF. -> pages"""
    import Quartz
    from Foundation import NSURL
    c = Quartz.CGPDFContextCreateWithURL(NSURL.fileURLWithPath_(str(out)), None, None)
    n = 0
    for f in files:
        u = NSURL.fileURLWithPath_(str(f))
        if f.suffix.lower() == ".pdf":
            d = Quartz.CGPDFDocumentCreateWithURL(u)
            for k in range(1, (Quartz.CGPDFDocumentGetNumberOfPages(d) if d else 0) + 1):
                p = Quartz.CGPDFDocumentGetPage(d, k); box = Quartz.CGPDFPageGetBoxRect(p, Quartz.kCGPDFCropBox)
                turn = Quartz.CGPDFPageGetRotationAngle(p) % 180
                r = Quartz.CGRectMake(0, 0, *((box.size.height, box.size.width) if turn else (box.size.width, box.size.height)))
                Quartz.CGContextBeginPage(c, r); Quartz.CGContextConcatCTM(c, Quartz.CGPDFPageGetDrawingTransform(p, Quartz.kCGPDFCropBox, r, 0, True))
                Quartz.CGContextDrawPDFPage(c, p); Quartz.CGContextEndPage(c); n += 1
        else:
            s = Quartz.CGImageSourceCreateWithURL(u, None)
            img = s and Quartz.CGImageSourceCreateThumbnailAtIndex(s, 0, {Quartz.kCGImageSourceCreateThumbnailFromImageAlways: True, Quartz.kCGImageSourceCreateThumbnailWithTransform: True, Quartz.kCGImageSourceThumbnailMaxPixelSize: 3000})
            if img:
                w, h = Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img); z = 842 / max(w, h)
                r = Quartz.CGRectMake(0, 0, w * z, h * z)
                Quartz.CGContextBeginPage(c, r); Quartz.CGContextDrawImage(c, r, img); Quartz.CGContextEndPage(c); n += 1
    Quartz.CGPDFContextClose(c)
    return n


def pdf(raw, t, on_sentence):
    if not PDF.match(t):
        return None
    got = picked()
    if got is None:
        return "我读不到访达里选中的文件。系统问要不要允许控制访达，你点允许，再说一次。"
    ok = [f for f in got if f.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png", ".heic", ".webp", ".tiff")]
    if not ok:
        return "先在访达里选中图片或者PDF，再说，合并成PDF。" + ("Word和表格我转不了，要在软件里导出。" if got else "")
    nums = lambda f: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", f.name)]
    ok.sort(key=lambda f: [(isinstance(x, str), x) for x in nums(f)])
    OUT.mkdir(parents=True, exist_ok=True)
    out = _new(OUT / f"{ok[0].stem[:30]}{' 等' + str(len(ok)) + '个' if len(ok) > 1 else ''}.pdf")
    n = to_pdf(ok, out)
    subprocess.run(["open", "-R", str(out)], timeout=10)
    return f"做好了，一共{n}页，在桌面的Jarvis办公文件夹。" + (f"有{len(got) - len(ok)}个不是图片或PDF，没放进去。" if len(got) > len(ok) else "")


def _cn(s):
    """三千八百 -> 3800, 一万二 -> 12000, 三点五 -> 3.5"""
    if "点" in s:
        a, b = s.split("点", 1)
        return f"{_cn(a) or 0}.{''.join(str(CN.get(x, 0)) for x in b)}"
    total = part = num = 0; unit = 1
    for ch in s:
        if ch in CN and ch != "十":
            num = CN[ch]
        elif ch in "十百千":
            unit = {"十": 10, "百": 100, "千": 1000}[ch]; part += (num or 1) * unit; num = 0
        elif ch in "万亿":
            unit = {"万": 10 ** 4, "亿": 10 ** 8}[ch]; total = (total + part + num) * unit; part = num = 0
    return str(total + part + num * (unit // 10 if unit >= 100 and num and s[-1] in CN and len(s) > 1 and "零" not in s else 1))


def sums(raw, t, on_sentence):
    s = re.sub(r"[\s，。？?=]", "", raw).replace("（", "(").replace("）", ")")
    m = SUM.match(s)
    if not m:
        return None
    e = m["e"].rstrip("的")
    e = re.sub(r"百分之([\d.一二两三四五六七八九十点]+)", lambda q: f"({q[1]}/100)", e)
    e = re.sub(r"(?<![\d.])([一二两三四五六七八九十百千万亿零点]+)", lambda q: _cn(q[1]) if re.search(r"[一二两三四五六七八九十百千]", q[1]) else q[1], e)
    e = re.sub(r"([\d.]+)万", r"(\1*10000)", e); e = re.sub(r"([\d.]+)亿", r"(\1*100000000)", e)
    e = re.sub(r"([\d.]+)%", r"(\1/100)", e); e = re.sub(r"的?打?([\d.]+)折", lambda q: f"*{float(q[1]) / (10 if float(q[1]) < 10 else 100)}", e)
    e = re.sub(r"除以|除|÷", "/", re.sub(r"[乘×xX]以?|的(?=[\d(])", "*", e)).replace("加", "+").replace("减", "-")
    if not re.fullmatch(r"[\d.+\-*/()]{3,80}", e) or not re.search(r"\d\)?[+\-*/]\(?\d", e) or "**" in e or "//" in e:
        return None
    if re.fullmatch(r"\d+([-/]\d+){1,2}", e) and not re.search(r"[除减÷]|等于|多少|算", s):      # a date or a phone number
        return None
    try:
        v = eval(compile(e, "sum", "eval"), {"__builtins__": {}})          # digits and + - * / ( ) only, checked above
    except Exception:
        return None
    v = round(v, 4)
    return f"等于{int(v) if v == int(v) else v}。"


def direct(raw, t, on_sentence=None):
    for fn in (todo, find, report, pdf, sums):
        out = fn(raw, t, on_sentence)
        if out is not None:
            return out
    return None


def provide():
    return [], ""
