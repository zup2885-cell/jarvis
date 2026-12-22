"""Real work without a language model (added locally, not upstream). direct(text) answers, or None when it is something else:
  出门    明天下午三点去张江见王总 / 去虹桥站要多久 / 几点出门   route and time from Apple Maps (bin/trip), weather from Open-Meteo
  演示    演示黑灯工厂 / 下一页 / 讲这一页 / 结束演示            the user's own pictures, PDF, PPT and videos, full screen
  飞书    给小王说我晚点到 / 回他说好的 / 小王说了什么           through larkapp; sending always waits for the user's yes
Everything said is read from those sources; when one has nothing, that is what is said."""
import json
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from .. import config, schedule
from ..tools import CTX

APP = Path(__file__).resolve().parents[2]
TRIP = APP / "jarvis" / "bin" / "trip"
DECK = APP / "hud" / "_deck"
SHOWS = Path.home() / "Desktop" / "Jarvis 演示"
_await = {"what": "", "until": 0.0, "data": None}


def _wait_for(what, data=None, later=0):
    """later: seconds until the question is spoken (after a long tour)."""
    _await.update(what=what, at=time.time() + later, until=time.time() + later + 60, data=data)


def _norm(t):
    return re.sub(r"[\s，。！？!?,.、：:；;“”\"']", "", t or "")


# -- time words ---------------------------------------------------------------
N = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"两": 2, "〇": 0}
NUM = r"(?:\d{1,2}|[零一二两三四五六七八九十]{1,3})"
DAYW = r"今天|今晚|明天|明早|明晚|后天|大后天|(?:下个?|这个?|本)?(?:周|星期|礼拜)[一二三四五六日天]"
WHEN = re.compile(rf"(?P<d>{DAYW})?的?(?P<p>凌晨|早上|上午|中午|下午|傍晚|晚上)?(?P<h>{NUM})(?:点钟?|[:：])(?:(?P<half>半)|(?P<q>[一三]刻)|(?P<m>{NUM})分?)?")


def _int(s):
    if s.isdigit():
        return int(s)
    if "十" in s:
        a, b = s.split("十", 1)
        return (N.get(a, 1) if a else 1) * 10 + (N.get(b, 0) if b else 0)
    return int("".join(str(N[c]) for c in s))


def day_of(word, now=None):
    now = now or datetime.now()
    d = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if not word or word in ("今天", "今晚"):
        return d
    for k, n in (("大后天", 3), ("后天", 2), ("明", 1)):
        if k in word:
            return d + timedelta(days=n)
    w = "一二三四五六日".index(word[-1].replace("天", "日"))
    if word.startswith("下"):
        return d + timedelta(days=7 - d.weekday() + w)
    return d + timedelta(days=(w - d.weekday()) % 7)


def when(text, now=None):
    """(datetime, the text without the time words, sure) or None. sure is False when morning or afternoon was a guess."""
    now = now or datetime.now()
    m = WHEN.search(text)
    if not m:
        return None
    h = _int(m["h"])
    mi = 30 if m["half"] else 15 if m["q"] == "一刻" else 45 if m["q"] else _int(m["m"]) if m["m"] else 0
    p = m["p"] or ("晚上" if (m["d"] or "")[-1:] == "晚" else "早上" if m["d"] == "明早" else "")
    if p in ("下午", "傍晚", "晚上") and h < 12 or p == "中午" and h < 11:
        h += 12
    if h > 23 or mi > 59:
        return None
    d = day_of(m["d"], now).replace(hour=h, minute=mi)
    sure = bool(p) or h > 12
    if not sure and h < 8:                                 # 三点 at work is the afternoon
        d += timedelta(hours=12)
    if not m["d"] and d <= now:
        d += timedelta(hours=12) if not p and d.hour < 12 and d + timedelta(hours=12) > now else timedelta(days=1)
    return d, (text[:m.start()] + text[m.end():]), sure


def say_time(d):
    h, p = d.hour, "凌晨" if d.hour < 6 else "上午" if d.hour < 12 else "中午" if d.hour == 12 else "下午" if d.hour < 18 else "晚上"
    return f"{p}{h - 12 if h > 12 else h}点" + ("" if not d.minute else "半" if d.minute == 30 else f"{d.minute}分")


def say_day(d):
    k = (d.date() - datetime.now().date()).days
    return {0: "今天", 1: "明天", 2: "后天"}.get(k, f"{d.month}月{d.day}号")


# -- 出门 ----------------------------------------------------------------------
def _trip(*a):
    r = subprocess.run([str(TRIP), *map(str, a), "-AppleLanguages", "(zh-Hans)"], capture_output=True, text=True, timeout=16)
    d = json.loads(r.stdout or "{}")
    if d.get("error"):
        raise RuntimeError("trip " + str(d["error"])[:60])
    return d


def spot(name, near=None):
    """The place on Apple Maps, near the user's own start when that is known; None when there is none."""
    try:
        rows = _trip("search", name, *([near["lat"], near["lon"]] if near else [])).get("items") or []
    except Exception as e:
        print(f"work spot: {type(e).__name__}: {str(e)[:60]}", flush=True)
        return None
    if not rows:
        return None
    r = rows[0]
    return {"name": name, "found": r["name"], "address": r["address"], "lat": r["lat"], "lon": r["lon"], "city": r["city"]}


def home():
    h = config.section("start")
    if h.get("lat"):
        return h
    try:
        from . import amap
        city = (amap.detect_city().get("city") or "").strip()
        if city:
            p = spot(city)
            if p:
                return p
    except Exception:
        pass
    return None


def set_home(name):
    p = spot(name)
    if not p:
        return f"地图上没找到{name}。带上城市名，说附近的地铁站，再试一次。"
    config.update(start={k: p[k] for k in ("name", "found", "lat", "lon", "city")})
    return p


def _mins(s):
    m = max(1, round(s / 60))
    return f"{m}分钟" if m < 60 else f"{m // 60}小时" + (f"{m % 60}分钟" if m % 60 else "")


def sky(lat, lon, at):
    q = urllib.parse.urlencode({"latitude": round(lat, 2), "longitude": round(lon, 2), "hourly": "temperature_2m,weather_code,precipitation_probability", "timezone": "auto", "forecast_days": 8})
    with urllib.request.urlopen("https://api.open-meteo.com/v1/forecast?" + q, timeout=8) as r:
        d = json.load(r); h = d["hourly"]
    if at is None:                                         # now, by the clock over there
        at = datetime.utcnow() + timedelta(seconds=d.get("utc_offset_seconds", 0))
    i = h["time"].index(at.strftime("%Y-%m-%dT%H:00"))
    from .amap import WMO
    return {"text": WMO.get(h["weather_code"][i], ""), "temp": round(h["temperature_2m"][i]), "rain": h["precipitation_probability"][i]}


def _gcj(lat, lon):
    """WGS-84 -> the shifted coordinates Chinese maps use (Apple Maps too, in China), so open map data lies under the route."""
    from math import cos, pi, sin, sqrt
    if not (73 < lon < 135.1 and 18 < lat < 53.6):
        return lat, lon
    x, y = lon - 105, lat - 35
    s = (20 * sin(6 * x * pi) + 20 * sin(2 * x * pi)) * 2 / 3
    a = -100 + 2 * x + 3 * y + .2 * y * y + .1 * x * y + .2 * sqrt(abs(x)) + s + (20 * sin(y * pi) + 40 * sin(y / 3 * pi)) * 2 / 3 + (160 * sin(y / 12 * pi) + 320 * sin(y * pi / 30)) * 2 / 3
    o = 300 + x + 2 * y + .1 * x * x + .1 * x * y + .1 * sqrt(abs(x)) + s + (20 * sin(x * pi) + 40 * sin(x / 3 * pi)) * 2 / 3 + (150 * sin(x / 12 * pi) + 300 * sin(x / 30 * pi)) * 2 / 3
    r = lat / 180 * pi
    m = 1 - .00669342162296594323 * sin(r) ** 2
    return lat + a * 180 / (6378245 * (1 - .00669342162296594323) / (m * sqrt(m)) * pi), lon + o * 180 / (6378245 / sqrt(m) * cos(r) * pi)


def ground(cx, cy, k, z):
    """The real roads and water under the route, in the route's own -1..1 coordinates (OpenStreetMap, from OpenFreeMap)."""
    from concurrent.futures import ThreadPoolExecutor
    from math import atan, degrees, log2, pi, sinh
    from .. import place3d as P
    wide = 1.7
    zoom = max(6, min(14, round(log2(360 / (2 * z * wide / k)) + 1.6)))
    x0, y0 = P._xy(cy + z * 1.25, cx - z * wide / k, zoom)
    x1, y1 = P._xy(cy - z * 1.25, cx + z * wide / k, zoom)
    url, n = P._tile_url(), 2 ** zoom
    cells = [(x, y) for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)][:48]

    def one(q):
        try:
            return q, P._tile(P._get(url.format(z=zoom, x=q[0], y=q[1])), {"water", "transportation"})
        except Exception:
            return q, {}
    R, W = [], []
    with ThreadPoolExecutor(10) as ex:
        for q, t in ex.map(one, cells):
            def put(part, out, edge=False):
                run, last = [], None
                for a in part:
                    cut = edge and last and any((a[i] <= 0 and last[i] <= 0) or (a[i] >= 1 and last[i] >= 1) for i in (0, 1))      # the tile's own border is no shore
                    last = a
                    lat, lon = _gcj(degrees(atan(sinh(pi * (1 - 2 * (q[1] + a[1]) / n)))), (q[0] + a[0]) / n * 360 - 180)
                    v = (round((lon - cx) * k / z, 3), round((lat - cy) / z, 3))
                    if cut or abs(v[0]) > wide or abs(v[1]) > 1.25:
                        if len(run) > 1: out.append(run)
                        run = []
                        if not cut: continue
                    if not run or v != run[-1]: run.append(v)
                if len(run) > 1: out.append(run)
            for tags, parts in t.get("water", []):
                if tags.get("class") != "swimming_pool":
                    for p in parts: put(p, W, True)
            for tags, parts in t.get("transportation", []):
                c = tags.get("class")
                if c in ("motorway", "trunk", "primary") or c == "secondary" and z < .05:
                    for p in parts: put(p, R)
    return {"roads": R[:6000], "water": W[:3000]}


def route_scenes(dest, at=None, who="", origin=None, spare=15):
    """The way there as scenes. at: when the user has to be there."""
    a = origin or home()
    b = spot(dest, a)
    if not b:
        return None
    from concurrent.futures import ThreadPoolExecutor
    ex = ThreadPoolExecutor(3)
    car_ = ex.submit(_trip, "route", a["lat"], a["lon"], b["lat"], b["lon"], "car", *([at.timestamp()] if at else []))
    bus_ = ex.submit(_trip, "route", a["lat"], a["lon"], b["lat"], b["lon"], "transit", *([at.timestamp()] if at else []))
    sky_ = ex.submit(sky, b["lat"], b["lon"], at)

    def got(f):
        try:
            return f.result(timeout=16)
        except Exception as e:
            print(f"work route: {type(e).__name__}: {str(e)[:60]}", flush=True)
            return None
    car, bus, w = got(car_), got(bus_), got(sky_)
    ex.shutdown(wait=False)
    if not car and not bus:
        return None
    km = (car or bus)["meters"] / 1000
    km_ = f"{km:.0f}" if km >= 10 else f"{km:.1f}"
    out = [{"kind": "core", "en": "Trip", "title": who or dest, "shape": "pin",
            "say": (f"{say_day(at)}{say_time(at)}，{who or '到' + dest}。" if at else f"好，去{dest}。") + f"我找到的是{b['found']}。"}]
    ways = ([{"t": _mins(car["seconds"]), "text": "开车或打车", "note": f"{km_} 公里"}] if car else []) + ([{"t": _mins(bus["seconds"]), "text": "地铁公交", "note": ""}] if bus else [])
    line = "，".join(([f"开车大约{_mins(car['seconds'])}"] if car else []) + ([f"坐地铁公交大约{_mins(bus['seconds'])}"] if bus else []))
    if car and car.get("line"):
        la, lo = [p[0] for p in car["line"]], [p[1] for p in car["line"]]
        from math import cos, radians
        k = cos(radians(sum(la) / len(la)))
        cx, cy = (min(lo) + max(lo)) / 2, (min(la) + max(la)) / 2
        z = max((max(lo) - min(lo)) * k, max(la) - min(la), 1e-6) / 2
        pts = [[round((x - cx) * k / z, 4), round((y - cy) / z, 4)] for y, x in car["line"]]
        try:
            land = ground(cx, cy, k, z)
        except Exception as e:
            print(f"work ground: {type(e).__name__}", flush=True); land = None
        out.append({"land": land, "kind": "route", "en": "Route", "title": f"{a['name']} → {dest}", "tag": "Apple 地图", "holo": {"segs": [{"p": pts}]}, "from": a["name"], "to": dest, "eta": "", "via": car.get("name") or "",
                    "items": ways, "say": f"一共{km_}公里，{line}。" + (f"走{car['name']}。" if car.get("name") else "")})
    else:
        out.append({"kind": "object", "en": "Route", "title": f"{a['name']} → {dest}", "shape": "pin", "items": ways, "say": f"一共{km_}公里，{line}。"})
    if w:
        wet = "雨" in w["text"] or (w["rain"] or 0) >= 50
        out.append({"kind": "object", "en": "Weather", "title": dest + (f" {at:%H:%M}" if at else ""), "shape": "rain" if wet else "snow" if "雪" in w["text"] else "sun" if "晴" in w["text"] else "cloud", "big": f"{w['temp']}°",
                    "items": [{"text": w["text"], "note": f"降雨概率 {w['rain']}%" if w["rain"] is not None else ""}], "say": ("那边到时候" if at else "那边现在") + f"{w['text']}，{w['temp']}度" + ("，带把伞。" if "雨" in w["text"] else "，可能会下雨，带把伞。" if wet else "。")})
    leave = None
    if at:
        slow = max(x["seconds"] for x in (car, bus) if x)      # in time whichever way they take
        leave = at - timedelta(seconds=slow, minutes=spare)
        leave -= timedelta(minutes=leave.minute % 5, seconds=leave.second, microseconds=leave.microsecond)
    if leave and leave > datetime.now():
        out.append({"kind": "final", "en": "Leave at", "title": "出门时间", "shape": "clock", "big": f"{leave:%H:%M}", "items": [{"text": f"{at:%H:%M} 到 {dest}", "note": f"多留了 {spare} 分钟"}],
                    "say": f"最晚{say_time(leave)}出门，我多留了{spare}分钟。"})
    elif leave:
        out.append({"kind": "final", "en": "Go now", "title": "现在就走", "shape": "alert", "big": "现在", "items": [{"text": f"{at:%H:%M} 到 {dest}", "note": ""}], "say": "时间很紧，现在就该出门了。"})
    else:
        eta = datetime.now() + timedelta(seconds=(car or bus)["seconds"])
        out.append({"kind": "final", "en": "Arrival", "title": dest, "shape": "pin", "big": f"{eta:%H:%M}", "items": [{"text": b["found"], "note": b["address"][:34]}], "say": f"现在走，{say_time(eta)}左右到。要导航就说，打开导航。"})
    _last.update(a=a, b=b)
    return out, leave


_last = {}
GO = re.compile(r"^(?:我|我们|咱们|帮我|请|你|要|得|需要|准备|打算|记一下|安排一下|安排)*(?:去|到|在)(?P<d>[^，。]{2,18}?)(?:(?P<v>见|拜访|找|和|跟|陪|谈|开|参加|看|拿|做|签)(?P<w>.{1,14}))?$")
WAY = re.compile(r"^(?:从(?P<o>.{2,14}?))?(?:我|现在|开车|打车|坐地铁)*(?:去|到)(?P<d>[^，。？?]{2,18}?)(?:怎么走|怎么去|要?多久|要?多长时间|多远|远不远|的?路线|堵不堵|堵车吗)(?:啊|呀|呢)?$")
LEAVE = re.compile(r"(几点|什么时候|啥时候)(该|要|得)?(出门|出发|走)|(下一个|下个|今天|明天|后天)的?客户.{0,4}(在哪|怎么去|怎么走|路线|准备)|见客户.{0,4}(怎么去|怎么走|准备)")
BASE = re.compile(r"^(?:以后|我|现在)*(?:都)?(?:从(?P<a>[^，,。！？帮给去到安排规划看查要想]{2,12}?)出发|我?(?:现在|目前)?(?:家|公司|住|上班|人|位置|定位)?(?:住|就)?在(?P<b>[^，,。！？帮给去到安排规划看查要想]{2,12}?)(?:市|区|县|这边|这里)?)(?:吧|的|了)?$")
PLANV = r"见|拜访|开会|会议|面试|约|谈|去|到|拍|录|交|签|培训|上课|复盘|汇报|吃饭|聚餐|接|送|剪|发布|直播|看牙|体检|彩排|演示"


def _play(make, text, on_sentence):
    from . import stage
    if not stage.on() or on_sentence is None:
        return None
    CTX.ui({"type": "stage", "wait": True, "user": text[:40]})
    try:
        r = make()
        if r:
            return stage.show(r, text, on_sentence)
    except Exception as e:
        print(f"work: {type(e).__name__}: {str(e)[:120]}", flush=True)
    CTX.ui({"type": "stage_end", "cut": True})
    return None


def go(text, dest, at, who, on_sentence, origin=None, remind=False):
    if not origin and not home():
        _wait_for("home", (text, dest, at, who, remind))
        return ("记下了。" if remind else "") + "你平时从哪里出发？说城市加附近的地铁站，我只问这一次。"
    gone = []

    def make():
        r = route_scenes(dest, at, who, origin)
        if not r:
            return None
        sc, leave = r
        if remind and leave and leave > datetime.now() + timedelta(minutes=2):
            from . import reminders
            if reminders.set_reminder(f"该出门了，{at:%H:%M} {who or '到' + dest}", leave.strftime("%Y-%m-%d %H:%M")).get("ok"):
                sc[-1]["say"] = sc[-1]["say"] + "到点我叫你。"
        gone.append(1)
        return sc
    out = _play(make, text, on_sentence)
    return out if gone else ("行程记下了，不过" if remind else "") + f"地图上没查到去{dest}的路线。换个附近的地标再说一次。"


def plan(text, t, on_sentence):
    """A time and something to do: into the day plan, and with a place also the way there."""
    w = when(t)
    if not w or re.search(r"提醒|叫我|闹钟|飞书|吗$|什么|怎么|多久|几点|删|取消|改到|改成|推迟|昨天", t):
        return None
    d, rest, _sure = w
    rest = re.sub(rf"^(?:{DAYW})|^(?:我|我们|帮我|请|你|记一下|安排一下|安排|加个?|要|得|有个?|日程|，)+|(?:吧|啊|呀|哦)$", "", rest)
    if len(rest) < 2 or len(rest) > 34 or not re.search(PLANV, rest):
        return None
    m = GO.match(rest)
    place = m["d"] if m else ""
    who = ((m["v"] or "") + (m["w"] or "")) if m else ""
    title = who or (f"去{place}" if place else rest)
    r = schedule.manage("add", day=d.date().isoformat(), items=[{"start": f"{d:%H:%M}", "title": title[:20], "note": f"地点：{place}" if place else ""}])
    if not r.get("ok"):
        return "没记上，再说一次。"
    if place and not re.search(r"家$|公司$|楼下|厕所|食堂", place):
        return go(text, place, d, who, on_sentence, remind=True)
    return f"记下了，{say_day(d)}{say_time(d)}，{title}。到时候我提前五分钟叫你。" if d.date() == datetime.now().date() else f"记下了，{say_day(d)}{say_time(d)}，{title}。"


def next_visit(t):
    """The next item of the day plan that has a place."""
    now = datetime.now()
    for k in ([1] if "明天" in t else [2] if "后天" in t else range(0, 4)):
        day = (now + timedelta(days=k)).date()
        for i in sorted(schedule.load(day.isoformat())["items"], key=lambda i: i.get("start") or "99"):
            m = re.search(r"地点[：:]\s*(.+)", i.get("note") or "")
            if m and i.get("start") and not i.get("done"):
                at = datetime.combine(day, datetime.strptime(i["start"], "%H:%M").time())
                if at > now:
                    return m[1].strip(), at, i["title"]
    return None


def out_of_door(text, t, on_sentence):
    if _await["what"] == "home" and _await.get("at", 0) <= time.time() < _await["until"] and not (WAY.match(t) or LEAVE.search(t) or when(t)):
        _await["what"] = ""
        name = re.sub(r"^(?:我|就|是|平时|一般|都|从|在|住|家|公司)+|(?:出发|附近|这边|那边|吧|啊|呀|那里)+$", "", t)
        if 2 <= len(name) <= 18 and not re.search(r"不用|算了|取消|不告诉|打开|什么|怎么|说|看|吗$", t):
            p = set_home(name)
            if isinstance(p, str):
                _wait_for("home", _await["data"]); return p
            if _await["data"]:
                q, dest, at, who, rem = _await["data"]
                return go(q, dest, at, who, on_sentence, remind=rem)
            return f"好，以后都从{name}出发。"
        if re.search(r"不用|算了|取消|不告诉", t):
            return "好，先不算路线。"
    m = BASE.match(t)
    if m:
        name = m["a"] or m["b"]
        p = set_home(name)
        if not isinstance(p, str):
            config.update(city=p.get("city") or name)
            try:
                from . import amap
                if amap.key():
                    amap.save_place("home", name)
            except Exception:
                pass
        return p if isinstance(p, str) else f"记住了，你现在在{name}，以后路线和天气都默认从这里算。"
    if re.fullmatch(r"(?:帮我|给我|请)*(?:打开|开始|开|开启)?导航(?:吧|一下)?", t) and _last.get("b"):
        b = _last["b"]
        subprocess.run(["open", "maps://?" + urllib.parse.urlencode({"daddr": f"{b['lat']},{b['lon']}", "q": b["found"], "dirflg": "d"})], timeout=8)
        return "地图打开了，路线在上面。"
    m = WAY.match(t)
    if m and not re.search(r"这里|那里|哪里|下一步", m["d"]):
        o = None
        if m["o"]:
            o = spot(m["o"], home())
            if not o:
                return f"地图上没找到{m['o']}。"
        return go(text, m["d"], None, "", on_sentence, origin=o)
    if len(t) <= 18 and LEAVE.search(t):
        v = next_visit(t)
        if not v:
            return "日程里还没有带地点的安排。你说，明天下午三点去哪里见谁，我就帮你记下来，把路线算好。"
        return go(text, v[0], v[1], v[2], on_sentence)
    return plan(text, t, on_sentence)


REMIND = re.compile(rf"^(?:帮我|请|你|记得|麻烦)*(?:(?P<n>{NUM}|半)个?(?P<u>分钟|小时|钟头)(?:以?后|之后)?)?(?:记得)?(?:提醒我|叫我)(?P<w>.{{1,40}})$")


def remind(t):
    m = REMIND.match(t)
    from . import reminders
    if m and m["n"]:
        n = .5 if m["n"] == "半" else _int(m["n"])
        n = n * 60 if m["u"] != "分钟" else n
        r = reminders.set_reminder(m["w"], in_minutes=n)
        return f"好，{_mins(n * 60)}后提醒你{m['w']}。" if r.get("ok") else None
    w = when(t)
    if w and re.search(r"提醒我|叫我", w[1]):
        what = re.sub(r"^.*?(?:提醒我|叫我)", "", w[1]) or re.sub(r"(?:提醒我|叫我).*$", "", w[1])
        if 1 <= len(what) <= 40 and w[0] > datetime.now() and reminders.set_reminder(what, w[0].strftime("%Y-%m-%d %H:%M")).get("ok"):
            return f"好，{say_day(w[0])}{say_time(w[0])}提醒你{what}。"
    return None


# -- 飞书 ----------------------------------------------------------------------
TO = re.compile(r"^(?:你|请|帮我|麻烦|在飞书里?|用飞书|飞书上?|去飞书)*(?P<v>给|跟|和|向|回复?|告诉|通知)(?P<n>他|她|.{1,12}?)(?:发(?:一?条|一?个)?(?:飞书)?(?:消息|信息)?|回(?:一?条|一?个)?(?:消息|信息)?)?(?:说一?声|说一?下|讲一?下|说|讲|，|：|:)+(?P<w>.+)$")
READ = re.compile(r"^(?:你|帮我|看看|看一下|看下|念一下|读一下|飞书里?|刚才|刚刚)*(?P<n>.{1,12}?)(?:刚才|刚刚|给我|跟我)*(?:说了什么|说了啥|说什么了|发了什么|发了啥|发什么了|的消息|的聊天记录)$")


LOOK = re.compile(r"^(?:你|请|帮我|给我|麻烦)*查(?:一?下|看|一查)?(?:有没有|飞书的?)*(?:最新|最近|新)的?(?:消息|信息)$|^(?:你|请|帮我|给我|麻烦|现在|再|先)*(?:看|查看|念|读|翻)(?:一?下|看|一看|一遍)?(?:我的|我|最近的|新的?|有什么|有没有|飞书的?|里的?|上的?)*(?:消息|信息)(?:吧|吗|呢)?$")
FIND = re.compile(r"^(?:你|请|帮我|给我|麻烦|在|去|飞书里?|用飞书)*(?:查|搜|找|搜索|查找)(?:一?下|查|找|一找)?(?:飞书里?|消息里?|聊天记录里?)*(?:关于|提到|说到|有关)?(?P<w>.{1,20}?)(?:的|相关的?)*(?:消息|信息|聊天记录)$")
FIND0 = re.compile(r"^(?:你|请|帮我|给我|麻烦)*(?:查|搜|找|搜索)(?:一?下|查|找)?(?:飞书的?|我的)*(?:消息|信息|聊天记录)$")
BACK = re.compile(r"^(?:你|请|帮我|给我|麻烦|我要|我想)*(?:回复?)(?:一?下|个|一?条)*(?P<n>.{0,10}?)(?:的)?(?:一?条|一?个)?(?:飞书)?(?:消息|信息)?(?:吧)?$")
DROP = re.compile(r"^(?:算了|不用了?|取消|不回了?|不发了?|没事了?|不查了?|别发了?|退下|停)(?:吧)?$")


def _send(larkapp, who, words, raw):
    """Read back to the user first; it goes out only after their own yes (larkapp.feishu_send, confirm.py)."""
    from .. import tools
    tools.SAID.append((time.time(), raw)); del tools.SAID[:-80]
    r = larkapp.feishu_send(who, words)
    return r.get("ask_line") or ("飞书没有辅助功能权限，发不了。" if r.get("error") == larkapp.NEED else r.get("line") or "没发出去，再说一次对方的名字和内容。")


def _search(larkapp, word):
    who, how = larkapp._resolve(word, larkapp._known())
    if how != "as said":
        return _read(larkapp, who)
    r = larkapp.feishu_search(word)
    if not r.get("ok"):
        return "飞书没有辅助功能权限，查不了。" if r.get("error") == larkapp.NEED else "飞书没打开，查不了。"
    f = r["found"]
    return (f"查到{len(f)}条带「{word}」的，都在屏幕上。第一条：{f[0]['text']}。" if f else f"飞书里没看到带「{word}」的消息，搜索结果在屏幕上。")


def _read(larkapp, who):
    r = larkapp.feishu_read_chat(who)
    if not r.get("ok"):
        return f"没能打开{who}的对话。"
    rows = [x.strip() for x in r["screen_text"].split("\n") if len(x.strip()) > 1 and not re.fullmatch(r"[\d:：\s月日昨天星期周一二三四五六上下午已读未全部人]+|发送给.*|输入.*", x.strip())]
    larkapp.LAST_FROM.update(name=who, at=time.time())
    return f"{who}的对话打开了，最后几句是：{'；'.join(x[:40] for x in rows[-3:])}。要回，就说，回他说什么。" if rows else f"{who}的对话打开了，你看一眼。"


def feishu(raw, t, on_sentence):
    from . import larkapp
    if not larkapp.installed():
        return None
    if _await["what"] in ("reply", "replyto", "find") and time.time() < _await["until"]:
        what, who, _await["what"] = _await["what"], _await["data"], ""
        if DROP.match(t):
            return "好，不弄了。"
        if not (TO.match(re.sub(r"\s+", "", raw)) or LOOK.match(t) or READ.match(t)):
            if what == "reply":
                return _send(larkapp, who, re.sub(r"^(?:就|你)?(?:说|回)(?:他|她)?[，,：:]?", "", raw.strip()).strip(" 。") or raw.strip(), raw)
            if what == "find":
                return _search(larkapp, t)
            who, how = larkapp._resolve(re.sub(r"^(?:给|回|是)|(?:吧|的)$", "", t), larkapp._known())
            if how == "as said":
                return f"没找到叫{t[:8]}的对话，再说一次名字。" if len(t) < 12 else None
            _wait_for("reply", who)
            return f"回{who}什么？你说，我先念一遍再发。"
    if LOOK.match(t):
        rows, err = larkapp._look()
        if err or not larkapp._chats(rows):
            larkapp._front()
        from . import stage
        return _play(stage.chat_scenes, raw, on_sentence) or "没看到消息列表。把飞书停在消息那一页，再叫我看。"
    if FIND0.match(t):
        _wait_for("find")
        return "查谁的，或者查什么词？"
    m = FIND.match(t)
    if m and not re.search(r"新闻|网上|最新|热点", t):
        return _search(larkapp, m["w"])
    m = TO.match(re.sub(r"\s+", "", raw).strip("。！!"))
    if m:
        if "微信" in raw:
            return None
        try:
            from . import wechatapp
            if time.time() - getattr(wechatapp, "_LAST_USED", 0.0) < 240 and "飞书" not in raw:
                return None
        except Exception:
            pass
        n, w = m["n"], m["w"].strip("，：:。 ")
        if n in ("他", "她", "他们"):
            n = larkapp.LAST_FROM.get("name", "") if time.time() - larkapp.LAST_FROM.get("at", 0) < 1800 else ""
            if not n:
                return None                                    # let the LLM resolve "他/她" from conversation history
        if n != "我" and w:
            who, how = larkapp._resolve(n, larkapp._known())
            if how == "as said" and m["v"] not in ("给",) and "消息" not in t and "飞书" not in t:
                return None                                    # 跟客户说... may be no message at all
            return _send(larkapp, who, w, raw)
    b = BACK.match(t) if not m else None
    if b and (b["n"] or "消息" in t or "信息" in t):
        if "微信" in raw:
            return None
        try:
            from . import wechatapp
            if time.time() - getattr(wechatapp, "_LAST_USED", 0.0) < 240 and "飞书" not in raw:
                return None
        except Exception:
            pass
        n, last = b["n"], larkapp.LAST_FROM
        if n in ("", "他", "她"):
            n = last.get("name", "") if time.time() - last.get("at", 0) < 1800 else ""
            if not n:
                return None                                    # let the LLM resolve from conversation history
        who, how = larkapp._resolve(n, larkapp._known())
        if how != "as said" or n == last.get("name"):
            _wait_for("reply", who)
            return f"回{who}什么？你说，我先念一遍再发。"
    m = READ.match(t)
    if m:
        n = m["n"]
        if n in ("他", "她"):
            n = larkapp.LAST_FROM.get("name", "")
        who, how = larkapp._resolve(n, larkapp._known())
        if n and (how != "as said" or "飞书" in t):
            return _read(larkapp, who)
    if "飞书" in t or "日程" in t and "建" in t:
        w = when(t)
        if w and re.search(r"加|建|约|安排|订|定", t) and re.search(r"日程|会|约", t):
            title = re.sub(r"在?飞书(?:里|上|日历)*|帮我|请|你|给我|(?:新建|加|建|安排|订|定)(?:一个|个|一下)?|日程|，", "", w[1]).strip("的") or "会议"
            r = larkapp.feishu_new_event(title, w[0].strftime("%Y-%m-%d %H:%M"))
            return f"填好了，{say_day(w[0])}{say_time(w[0])}，{title}。你看一眼，点保存。" if r.get("ok") else "没能打开飞书。"
        if re.search(r"日程|日历|有什么会", t):
            d = day_of(next(iter(re.findall(DAYW, t)), ""))
            r = larkapp.feishu_read_calendar(d.strftime("%Y-%m-%d"))
            ev = re.findall(r"(\d{1,2}:\d\d)\s*[-–—~至]\s*\d{1,2}:\d\d", r.get("screen_text", "")) if r.get("ok") else []
            return f"飞书日历打开了，是{say_day(d)}的。" + (f"我看到{len(ev)}个安排，最早的是{ev[0]}。" if ev else "具体的你看一眼屏幕，我没读清楚。")
    return None


# -- 演示 ----------------------------------------------------------------------
SHOW = {"on": False, "name": "", "pages": [], "i": 0}
PIC, MOV = (".png", ".jpg", ".jpeg", ".webp", ".heic", ".gif", ".tif", ".tiff"), (".mp4", ".mov", ".m4v")
START = re.compile(r"^(?:请|你|帮我|给我|给(?:客户|老板|大家|他们?|她)|我要|现在|开始|准备|来|打开|全屏)*(?P<v>演示|展示|放映|放|讲解)(?:一下|下)?(?P<n>.{0,20}?)(?:的?(?:资料|文件夹|幻灯片|PPT|ppt|PDF|pdf))?(?:吧|啊)?$")
NEXT, PREV = re.compile(r"(?:好|那|来|嗯|我们|咱们|请|看|再|翻到?|到|换)*(?:下一?页|下一?张|下一个|往后翻|翻页|往后)(?:吧|啊)?"), re.compile(r"(?:好|那|来|嗯|我们|请|看|再|翻|回|退|到)*(?:上一?页|上一?张|上一个|往前翻|往回翻|前一页)(?:吧|啊)?")
JUMP = re.compile(rf"(?:好|那|我们|看|翻|跳|回|切|到)*第(?P<k>{NUM})[页张](?:吧)?|(?P<a>回到?(?:开头|首页|封面))|(?P<z>(?:到|看)?最后一[页张])")
STOP = re.compile(r"(?:好|那|请|你|贾维斯|，)*(?:结束|退出|关掉|关闭|停止)(?:演示|展示|放映|幻灯片)(?:吧|了)?|演示(?:结束|完了|到这里)(?:了|吧)?")
TALK, TOUR = re.compile(r"(?:你|来|请|帮我|给(?:大家|他们|客户))*(?:讲|讲讲|讲一下|讲解|讲解一下|介绍|介绍一下|念|念一下|说说)(?:一下)?(?:这一?页|这一?张|这个)(?:吧)?"), re.compile(r"(?:你|来|请|帮我|给(?:大家|他们|客户))*(?:自动(?:讲|演示|播放)(?:一遍)?|从头讲(?:一遍|到尾)?|全部讲一遍|你来讲(?:吧)?)")


def showing():
    return SHOW["on"]


def _key(p):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", p.name)]


def _usable(p):
    try:
        if p.is_dir():
            return any(q.suffix.lower() in (*PIC, *MOV, ".pdf", ".pptx") for q in p.iterdir() if q.name[0] not in ".~")
    except OSError:
        return False
    return p.suffix.lower() in (".pdf", ".pptx", *MOV)


def _find_show(name):
    """The user's own folder or file whose name holds these words. The demo folder first, then the desktop and downloads."""
    from .larkapp import _pinyin
    roots = [SHOWS, Path.home() / "Desktop", Path.home() / "Desktop" / "热点雷达和openfilm", Path.home() / "Downloads"]
    n = _norm(name).lower()
    for root in roots:
        try:
            rows = sorted((p for p in root.iterdir() if p.name[0] not in ".~" and p.suffix != ".app" and p != SHOWS), key=_key)
        except OSError:
            continue
        for same in (lambda s: n == s, lambda s: n in s, lambda s: len(s) >= 2 and s in n and root == SHOWS, lambda s: len(n) >= 2 and _pinyin(n) in _pinyin(s)):
            for p in rows:
                if same(_norm(p.stem if p.is_file() else p.name).lower()) and _usable(p):
                    return p
    return None


def _jpeg(img, f):
    import Quartz
    from Foundation import NSURL
    d = Quartz.CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(str(f)), "public.jpeg", 1, None)
    Quartz.CGImageDestinationAddImage(d, img, {Quartz.kCGImageDestinationLossyCompressionQuality: .9})
    return Quartz.CGImageDestinationFinalize(d)


def _picture(src, f):
    import Quartz
    from Foundation import NSURL
    s = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(src)), None)
    img = s and Quartz.CGImageSourceCreateThumbnailAtIndex(s, 0, {Quartz.kCGImageSourceCreateThumbnailFromImageAlways: True, Quartz.kCGImageSourceCreateThumbnailWithTransform: True, Quartz.kCGImageSourceThumbnailMaxPixelSize: 2880})
    return bool(img) and _jpeg(_flat(img), f)


def _flat(img):
    """On white: a transparent picture would be black otherwise."""
    import Quartz
    w, h = Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img)
    c = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaNoneSkipLast)
    Quartz.CGContextSetRGBFillColor(c, 1, 1, 1, 1); Quartz.CGContextFillRect(c, ((0, 0), (w, h))); Quartz.CGContextDrawImage(c, ((0, 0), (w, h)), img)
    return Quartz.CGBitmapContextCreateImage(c)


def _pdf_page(src, k, f):
    import Quartz
    from Foundation import NSURL
    pg = Quartz.CGPDFDocumentGetPage(Quartz.CGPDFDocumentCreateWithURL(NSURL.fileURLWithPath_(str(src))), k)
    (x, y), (w, h) = Quartz.CGPDFPageGetBoxRect(pg, Quartz.kCGPDFCropBox)
    if Quartz.CGPDFPageGetRotationAngle(pg) % 180:
        w, h = h, w
    z = min(2880 / w, 1800 / h)
    W, H = int(w * z), int(h * z)
    c = Quartz.CGBitmapContextCreate(None, W, H, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaNoneSkipLast)
    Quartz.CGContextSetRGBFillColor(c, 1, 1, 1, 1); Quartz.CGContextFillRect(c, ((0, 0), (W, H)))
    Quartz.CGContextScaleCTM(c, z, z)
    Quartz.CGContextConcatCTM(c, Quartz.CGPDFPageGetDrawingTransform(pg, Quartz.kCGPDFCropBox, ((0, 0), (w, h)), 0, True))
    Quartz.CGContextDrawPDFPage(c, pg)
    return _jpeg(Quartz.CGBitmapContextCreateImage(c), f)


def _pptx(src):
    """[{title, lines, pic (bytes name), note}] of each slide: its words, its largest picture and the speaker notes."""
    import posixpath
    import zipfile
    import xml.etree.ElementTree as ET
    A, RR = "{http://schemas.openxmlformats.org/drawingml/2006/main}", "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    z, out = zipfile.ZipFile(src), []

    def rels(part):
        f = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        return {r.get("Id"): (r.get("Type", "").rsplit("/", 1)[-1], posixpath.normpath(posixpath.join(posixpath.dirname(part), r.get("Target", ""))).lstrip("/")) for r in ET.fromstring(z.read(f))} if f in z.namelist() else {}

    def paras(el):
        return [s for s in ("".join(t.text or "" for t in p.iter(A + "t")).strip() for p in el.iter(A + "p")) if s]
    top = rels("ppt/presentation.xml")
    for sid in ET.fromstring(z.read("ppt/presentation.xml")).iter(P + "sldId"):
        part = top[sid.get(RR + "id")][1]
        root, rl = ET.fromstring(z.read(part)), rels(part)
        if root.get("show") == "0":
            continue
        title, lines = "", []
        for sp in root.iter(P + "sp"):
            ph = next(sp.iter(P + "ph"), None)
            kind = ph.get("type", "") if ph is not None else ""
            if kind in ("sldNum", "dt", "ftr"):
                continue
            ps = paras(sp)
            if kind in ("title", "ctrTitle") and not title:
                title = " ".join(ps)
            else:
                lines += ps
        if not title and lines:
            title = lines.pop(0)
        pics = [(z.getinfo(p).file_size, p) for k, p in rl.values() if k == "image" and p in z.namelist() and p.lower().endswith((".png", ".jpg", ".jpeg"))]
        note = next((" ".join(x for sp in ET.fromstring(z.read(p)).iter(P + "sp") if any(h.get("type") == "body" for h in sp.iter(P + "ph")) for x in paras(sp)) for k, p in rl.values() if k == "notesSlide" and p in z.namelist()), "")
        out.append({"title": title[:60], "lines": [x[:90] for x in lines[:8]], "pic": max(pics)[1] if pics else "", "note": note})
    return out


def _notes(folder):
    """讲稿.txt: 第3页：... by number, else one paragraph a page."""
    f = next((folder / n for n in ("讲稿.txt", "讲稿.md", "notes.txt") if (folder / n).is_file()), None)
    if not f:
        return {}
    s = f.read_text(encoding="utf-8", errors="replace").strip()
    parts = re.split(r"(?m)^\s*第\s*(\d+)\s*[页张]\s*[：:、.]?\s*", s)
    if len(parts) > 2:
        return {int(parts[i]): " ".join(parts[i + 1].split()) for i in range(1, len(parts) - 1, 2)}
    return {i + 1: " ".join(p.split()) for i, p in enumerate(re.split(r"\n\s*\n", s)) if p.strip()}


DRAFT = re.compile(r"参考|草稿|备份|废稿|不放|旧版|样稿")


def _for_show(files, src):
    """What a customer should see: no reference pictures or drafts. In a working folder (not the demo folder) that has a
    numbered series, 镜头01 镜头02 ..., only that series."""
    files = [p for p in files if not DRAFT.search(p.stem)] or files
    if SHOWS in src.parents:
        return files
    runs = {}
    for p in files:
        m = re.fullmatch(r"(.*?)[\s_-]*\d+", p.stem)
        if m and p.suffix.lower() in PIC:
            runs.setdefault(m[1], []).append(p)
    best = max(runs.values(), key=len, default=[])
    return best if len(best) >= 3 and len(best) * 2 > len(files) else files


def load_show(src):
    """Pages for hud/stage.html and the work that still has to be drawn."""
    import shutil
    shutil.rmtree(DECK, ignore_errors=True); DECK.mkdir(parents=True)
    pages, jobs, stamp = [], [], str(int(time.time()))
    files = sorted((p for p in src.iterdir() if p.is_file() and p.name[0] not in ".~"), key=_key) if src.is_dir() else [src]
    if src.is_dir():
        files = _for_show(files, src)

    def add(fn=None, ext="jpg", **k):
        n = f"{stamp}-{len(pages)}.{ext}"
        pages.append({"src": f"_deck/{n}" if fn else "", "note": "", **k})
        if fn:
            jobs.append((fn, DECK / n))
    for p in files:
        e = p.suffix.lower()
        if len(pages) >= 300:
            break
        if e in PIC:
            add(lambda f, p=p: _picture(p, f))
        elif e in MOV:
            add(lambda f, p=p: subprocess.run(["cp", "-c", str(p), str(f)], capture_output=True).returncode == 0 or shutil.copyfile(p, f), ext=e[1:], video=True)
        elif e == ".pdf":
            import Quartz
            from Foundation import NSURL
            d = Quartz.CGPDFDocumentCreateWithURL(NSURL.fileURLWithPath_(str(p)))
            for k in range(1, min(300, Quartz.CGPDFDocumentGetNumberOfPages(d) if d else 0) + 1):
                add(lambda f, p=p, k=k: _pdf_page(p, k, f))
        elif e == ".pptx":
            for s in _pptx(p):
                def pull(f, p=p, pic=s["pic"]):
                    import zipfile
                    raw = f.with_suffix(".raw"); raw.write_bytes(zipfile.ZipFile(p).read(pic)); ok = _picture(raw, f); raw.unlink(); return ok
                add(pull if s["pic"] else None, title=s["title"], lines=s["lines"], note=s["note"])
    for k, v in (_notes(src).items() if src.is_dir() else ()):
        if 0 < k <= len(pages):
            pages[k - 1]["note"] = v
    return pages, jobs


def _draw(jobs):
    for fn, f in jobs:
        try:
            tmp = f.with_name("w-" + f.name)
            if fn(tmp):
                pass
            if tmp.exists():
                tmp.replace(f)
        except Exception as e:
            print(f"work page: {type(e).__name__}: {str(e)[:80]}", flush=True)


def start(src):
    try:
        pages, jobs = load_show(src)
    except Exception as e:
        print(f"work show: {type(e).__name__}: {str(e)[:100]}", flush=True)
        return f"{src.stem}打不开，文件可能坏了。"
    if not pages:
        return f"{src.name}里没有能放的图片、视频、PDF或PPT。"
    _draw(jobs[:1])
    threading.Thread(target=_draw, args=(jobs[1:],), daemon=True).start()
    SHOW.update(on=True, name=src.stem if src.is_file() else src.name, pages=pages, i=0)
    CTX.ui({"type": "deck", "title": SHOW["name"], "pages": [{k: v for k, v in p.items() if k != "note"} for p in pages]})
    print(f"show: {len(pages)} pages", flush=True)
    return f"开始演示，一共{len(pages)}页。"


def turn(i):
    i = max(0, min(len(SHOW["pages"]) - 1, i))
    SHOW["i"] = i
    CTX.ui({"type": "deck_go", "i": i})


def stop_show():
    if SHOW["on"]:
        SHOW.update(on=False, pages=[], i=0)
        CTX.ui({"type": "deck_end"})
        import shutil
        threading.Timer(2, lambda: None if SHOW["on"] else shutil.rmtree(DECK, ignore_errors=True)).start()


def heard(i):
    if SHOW["on"]:
        SHOW["i"] = i


def is_show_command(text):
    t = _norm(text)
    return any(r.fullmatch(t) for r in (NEXT, PREV, JUMP, STOP, TALK, TOUR))


def show_command(text, on_sentence=None):
    """During a demo only these words count. '' = done, nothing to say; None = not for Jarvis (talk with the customer)."""
    t = _norm(text)
    if STOP.fullmatch(t):
        stop_show(); return ""
    if NEXT.fullmatch(t):
        turn(SHOW["i"] + 1); return ""
    if PREV.fullmatch(t):
        turn(SHOW["i"] - 1); return ""
    m = JUMP.fullmatch(t)
    if m:
        turn(0 if m["a"] else len(SHOW["pages"]) - 1 if m["z"] else _int(m["k"]) - 1); return ""
    if TALK.fullmatch(t):
        return SHOW["pages"][SHOW["i"]]["note"] or "这一页没有写讲稿。"
    if TOUR.fullmatch(t):
        from .stage import Line
        told = [(i, p["note"]) for i, p in enumerate(SHOW["pages"]) if p["note"]]
        if not told or on_sentence is None:
            return "还没有讲稿。在文件夹里放一个讲稿点txt，我就能自己讲。"
        for i, n in told:
            on_sentence(Line(n, i))
        return "".join(n for _, n in told)
    return None


def demo(text, t):
    if _await["what"] == "show" and time.time() < _await["until"]:
        _await["what"] = ""
        p = _find_show(re.sub(r"^(?:就|演示|放|那个|第一个)+|(?:吧|那个)$", "", t)) if len(t) <= 20 else None
        if p:
            return start(p)
    m = START.match(re.sub(r"\s+", "", text).strip("，。！!"))
    if not m:
        return None
    n = re.sub(r"^(?:我的|我们的?|公司的?|那个|这个)", "", m["n"])
    if n:
        p = _find_show(n)
        if p:
            return start(p)
        return f"没找到叫{n}的资料。把图片、PDF或PPT放进桌面的Jarvis演示文件夹，再叫我。" if m["v"] in ("演示", "放映") else None
    if m["v"] not in ("演示", "放映"):
        return None
    SHOWS.mkdir(exist_ok=True)
    have = [p for p in sorted(SHOWS.iterdir(), key=_key) if p.name[0] not in ".~" and _usable(p)]
    if _usable(SHOWS) and not any(p.is_dir() for p in have) and not have:
        return start(SHOWS)
    if len(have) == 1:
        return start(have[0])
    if have:
        _wait_for("show")
        return "有" + "、".join((p.stem if p.is_file() else p.name) for p in have[:5]) + "，演示哪个？"
    subprocess.run(["open", str(SHOWS)], timeout=8)
    return "演示文件夹还是空的，我给你打开了。把图片、PDF、PPT或视频放进去，再说开始演示。"


def direct(text, on_sentence=None):
    """The reply, '' when done without words, or None when this is not for here."""
    t = _norm(text)
    if SHOW["on"]:
        return show_command(text, on_sentence)
    if not 2 <= len(t) <= 120:
        return None
    from . import office
    for fn in (lambda: demo(text, t), lambda: remind(t), lambda: feishu(text, t, on_sentence), lambda: office.direct(text, t, on_sentence), lambda: out_of_door(text, t, on_sentence)):
        out = fn()
        if out is not None:
            return out
    return None


def provide():
    return [], ""
