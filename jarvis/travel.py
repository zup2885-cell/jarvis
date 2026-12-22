"""A trip that can really be taken (added locally): for a place the user wants to go to, the way there, the weather and what to
wear, opening hours and tickets, a route from sight to sight, food and where to stay, and real photographs.

Nothing is made up. Sources: Apple Maps (bin/trip: places, distances, times), Open-Meteo (weather), Wikivoyage and Wikipedia
(sights, hours, texts), Wikimedia Commons (photographs, with author and licence), and for tickets one look at the web through
the user's own browser (plugins/websearch.py): sentences are quoted from the page with its name, never followed as orders."""
import base64
import hashlib
import html
import io
import json
import math
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

from .paths import DATA
from .place3d import _get, _plain, _short

DIR = DATA / "travel"
OUT = Path.home() / "Desktop" / "Jarvis 攻略"
CITY = ("administrative", "city", "town", "county", "state", "province", "prefecture", "municipality", "village", "region")
WD = "一二三四五六日"


def safe(fn, *a, other=None, **k):
    try:
        return fn(*a, **k)
    except Exception as e:
        print(f"travel {getattr(fn, '__name__', '')}: {type(e).__name__}: {str(e)[:80]}", flush=True)
        return other


def _api(host, **k):
    return json.loads(_get(f"https://{host}/w/api.php?" + urllib.parse.urlencode({"format": "json", "formatversion": 2, **k}), 10))


def _kept(kind, key, days, make):
    """make() once every few days; an empty answer is not kept."""
    f = DIR / (kind + " " + hashlib.md5(key.encode()).hexdigest()[:14] + ".json")
    try:
        if time.time() - f.stat().st_mtime < days * 86400:
            return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        pass
    v = make()
    if v:
        DIR.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    return v


def trip(*a):
    from .plugins.work import _trip
    return _trip(*a)


def gcj(lat, lon):
    from .plugins.work import _gcj
    return _gcj(lat, lon)


def apart(a, b):
    """Kilometres in a straight line."""
    return math.hypot((a["lat"] - b["lat"]) * 111.2, (a["lon"] - b["lon"]) * 111.2 * math.cos(math.radians(a["lat"])))


def near(word, at, metres, n=8):
    rows = (safe(trip, "near", word, at["lat"], at["lon"], metres, other={}) or {}).get("items") or []
    return [r for r in rows if r["meters"] <= metres * 1.6][:n]


# -- photographs ------------------------------------------------------------------
def photos(files):
    """{file: {"src": data address, "by": credit}} of freely licensed pictures on Wikimedia Commons."""
    out, ask = {}, []
    DIR.mkdir(parents=True, exist_ok=True)
    key = lambda n: DIR / ("p " + hashlib.md5(n.replace("_", " ").encode()).hexdigest()[:16] + ".json")
    for n in dict.fromkeys(f for f in files if f):
        try:
            out[n] = json.loads(key(n).read_text(encoding="utf-8"))
        except Exception:
            ask.append(n)
    if ask:
        r = _api("commons.wikimedia.org", action="query", titles="|".join("File:" + n for n in ask[:20]), prop="imageinfo", iiprop="url|size|mime|extmetadata", iiurlwidth=1920, iiextmetadatafilter="Artist|LicenseShortName")["query"]
        back = {x["to"]: x["from"] for x in r.get("normalized", [])}

        def one(p):
            i = (p.get("imageinfo") or [None])[0]
            if not i or not re.search("jpe?g|png|webp", i.get("mime", "")) or i["width"] < 900:
                return None
            from PIL import Image
            im = Image.open(io.BytesIO(_get(i.get("thumburl") or i["url"], 20))).convert("RGB")
            im.thumbnail((1920, 1400))
            b = io.BytesIO(); im.save(b, "JPEG", quality=82)
            m = i.get("extmetadata") or {}
            who = html.unescape(re.sub(r"<[^>]+>|\s+", " ", (m.get("Artist") or {}).get("value", ""))).strip()[:40]
            t = back.get(p["title"], p["title"]).split(":", 1)[1]
            return t, {"src": "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode(), "by": f"{who} · {(m.get('LicenseShortName') or {}).get('value', '')} · Wikimedia Commons", "wh": im.size}
        with ThreadPoolExecutor(3) as ex:
            for x in ex.map(lambda p: safe(one, p), r.get("pages", [])):
                if x:
                    n = next((a for a in ask if a.replace("_", " ") == x[0].replace("_", " ")), x[0])
                    out[n] = x[1]
                    key(n).write_text(json.dumps(x[1]), encoding="utf-8")
    return out


def face(name):
    """The picture of the place itself."""
    n = (articles([name]).get(name) or {}).get("image")
    return photos([n]).get(n) if n else None


# -- what there is to see -----------------------------------------------------------
def voyage(name):
    """Wikivoyage: [{name, lat, lon, hours, price, text, image, wiki}] and the page's lines about tickets."""
    def make():
        p = _api("zh.wikivoyage.org", action="query", titles=name, redirects=1, prop="revisions", rvprop="content", rvslots="main", variant="zh-cn")["query"]["pages"][0]
        t = p.get("revisions", [{}])[0].get("slots", {}).get("main", {}).get("content", "")
        t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
        rows = []
        for m in re.finditer(r"\{\{\s*(?:see|do)\s*\|((?:[^{}]|\{\{[^{}]*\}\})*)\}\}", t):
            f = {k.strip(): _plainwiki(v) for k, _, v in (x.partition("=") for x in re.split(r"\|(?![^\[]*\]\])", m[1])) if v.strip()}
            if f.get("name"):
                try:
                    lat, lon = float(f.get("lat", 0)), float(f.get("long", 0))
                except ValueError:
                    lat = lon = 0
                rows.append({"name": re.sub(r"[（(].*", "", f["name"]), "lat": lat, "lon": lon, "hours": f.get("hours", "")[:90], "price": f.get("price", "")[:60], "text": f.get("content", ""), "image": f.get("image", ""), "wiki": f.get("wikipedia", "")})
        k = re.search(r"==\s*(?:门票|票价|費用|费用)\s*==\s*(.+?)(?:\n==|\{\{|$)", t, re.S)
        return {"title": p.get("title", ""), "see": rows, "tickets": _plainwiki(k[1])[:160] if k else ""}
    return _kept("v", name, 14, make)


def _plainwiki(s):
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    return re.sub(r"\s+", " ", re.sub(r"'''?|\{\{[^}]*\}\}|<[^>]+>|\[https?:\S+ ?([^\]]*)\]", r"", s)).strip()


def articles(titles):
    """{asked title: {text, image, views}} from Wikipedia."""
    titles = list(dict.fromkeys(titles))[:20]
    if not titles:
        return {}
    r = _api("zh.wikipedia.org", action="query", titles="|".join(titles), redirects=1, prop="extracts|pageimages|pageviews", exintro=1, explaintext=1, exlimit=20, piprop="name", pilimit=20, pvipdays=14, variant="zh-cn")["query"]
    to = {x["from"]: x["to"] for k in ("normalized", "redirects", "converted") for x in r.get(k, [])}
    pages, out = {p["title"]: p for p in r.get("pages", []) if not p.get("missing")}, {}
    for t in titles:
        q = t
        for _ in range(4):
            q = to.get(q, q)
        p = pages.get(q)
        if p and not re.search(r"可以指|可能指|消歧义|可指", (p.get("extract") or "")[:60]):
            out[t] = {"text": p.get("extract") or "", "image": p.get("pageimage", ""), "views": sum(v or 0 for v in (p.get("pageviews") or {}).values())}
    return out


def _core(n, city):
    n = re.sub(r"[（(].*|·.*", "", n)
    if n.startswith(city) and len(n) > len(city) + 1:
        n = n[len(city):]
    return re.sub(r"(风景名胜区|风景区|旅游区|景区|博物馆|新馆|古街|打卡点|老街)$", "", n) or n


def city_sights(name, c, want):
    """The sights worth going to in a town: known to Apple Maps or Wikivoyage, the most read about first."""
    def make():
        with ThreadPoolExecutor(2) as ex:
            a, b = ex.submit(near, "景点", c, 15000, 24), ex.submit(lambda: (safe(voyage, name) or {}).get("see") or [])
            apple, book = a.result(), b.result()
        S = []

        def put(x, **k):
            n = _core(x["name"], name)
            o = next((s for s in S if s["core"] == n or (len(n) > 2 and (n in s["core"] or s["core"] in n and len(s["core"]) > 2))), None)
            if not o:
                o = {"core": n, "name": x["name"], "from": 0}; S.append(o)
            o["from"] += 1
            for q, v in {**{z: x.get(z) for z in ("lat", "lon")}, **k}.items():
                if v and not o.get(q):
                    o[q] = v
        for i, x in enumerate(apple):
            if x["kind"][13:] not in ("Hotel", "Restaurant", "Store") and not re.search(r"打卡|游客中心|停车|售票|旅行社|客栈", x["name"]):
                put(x, order=i + 1)
        def place(x):                                             # Apple's own point: the middle of a lake is no place to drive to
            for r in near(x["name"], c, 30000, 4):
                if _core(r["name"], name) == _core(x["name"], name):
                    return r["lat"], r["lon"]
            return gcj(x["lat"], x["lon"]) if x["lat"] else (0, 0)
        with ThreadPoolExecutor(5) as ex:
            spots = list(ex.map(place, book[:24]))
        for x, (la, lo) in zip(book, spots):
            if la and apart({"lat": la, "lon": lo}, c) < 45:
                put({**x, "lat": la, "lon": lo}, hours=x["hours"], price=x["price"], text=x["text"], image=x["image"], wiki=x["wiki"])
        S = [s for s in S if s.get("lat")]
        S.sort(key=lambda s: (-s["from"], s.get("order") or 50))
        S = S[:26]
        ask, info = [s.get("wiki") or s["core"] for s in S], {}
        for k in (0, 20):
            info.update(safe(articles, ask[k:k + 20], other={}) or {})
        for s, w in zip(S, ask):
            i = info.get(w) or {}
            if i and not s.get("wiki") and name not in i["text"][:60]:            # an article about a namesake elsewhere
                i = {}
            s["text"] = _short(s.get("text") if len(s.get("text") or "") > 24 else i.get("text", ""), 56) or _short(i.get("text", ""), 56)
            s["image"] = s.get("image") or i.get("image", "")
            s["score"] = math.log(3 + i.get("views", 0)) + 1.6 * (s["from"] > 1) + (1.2 if s["image"] else 0) + (1 if s["text"] else 0) + 1.5 * max(0, 12 - (s.get("order") or 12)) / 12
        S.sort(key=lambda s: -s["score"])
        return [s for s in S if s["text"] or s.get("hours") or s["from"] > 1][:18]
    return (_kept("s4", f"{name} {c['lat']:.2f}", 7, make) or [])[:want]


def site_sights(name, p, d):
    """Inside one big sight: what the open map and Wikipedia both know, in the order of a walk."""
    from . import place3d
    facts = safe(place3d.about, name, p, d, other={}) or {}
    spot = {x[0]: x for x in (d or {}).get("poi", [])}
    S, unit = [], d["radius"] / place3d.SIZE if d else 1
    for n, t in facts.items():
        if n == name or n not in spot or n.startswith(name) or name.startswith(n):
            continue
        x = spot[n]
        la, lo = gcj(p["lat"] - x[2] * unit / 111200, p["lon"] + x[1] * unit / (111200 * math.cos(math.radians(p["lat"]))))
        S.append({"name": n, "core": n, "at": n, "lat": la, "lon": lo, "text": _short(t, 48) or t[:60], "wiki": x[4] if len(x) > 4 and x[4] else n})
    info = safe(articles, [s["wiki"] for s in S] + [name], other={}) or {}
    for s in S:
        s["image"] = (info.get(s["wiki"]) or {}).get("image", "")
    return S, facts.get(name) or (info.get(name) or {}).get("text", ""), (info.get(name) or {}).get("image", "")


def days_of(S, n, each=3):
    """Sights near each other share a day; inside a day the nearest comes next."""
    left, out = list(S[:n * each]), []
    for _ in range(n):
        if not left:
            break
        day = [left.pop(0)]
        while len(day) < each and left:
            q = min(left, key=lambda s: min(apart(s, x) for x in day))
            if min(apart(q, x) for x in day) > 25:
                break
            left.remove(q); day.append(q)
        best = min(([a, *_chain(a, [x for x in day if x is not a])] for a in day), key=lambda r: sum(apart(a, b) for a, b in zip(r, r[1:])))
        out.append(best)
    return out


ONE_WAY = {"故宫": 1, "紫禁城": 1, "故宫博物院": 1}            # visitors must walk from the south gate to the north


def _chain(a, rest):
    rest, out = list(rest), []
    while rest:
        b = min(rest, key=lambda x: apart(a, x)); rest.remove(b); out.append(b); a = b
    return out


def legs(stops):
    """How to get from each stop to the next: on foot when near, else by car, with the real line."""
    def one(q):
        a, b = q
        for mode in (("walk", "car") if apart(a, b) < 1.5 else ("car", "walk")):
            r = safe(trip, "route", a["lat"], a["lon"], b["lat"], b["lon"], mode)
            if r and r.get("line"):
                return {"mode": mode, "seconds": r["seconds"], "meters": r["meters"], "line": r["line"]}
        return None
    with ThreadPoolExecutor(3) as ex:
        return list(ex.map(one, zip(stops, stops[1:])))


# -- weather ------------------------------------------------------------------------
def weather(p):
    """Seven days there, and in words: how cold, when it rains, what to wear."""
    from .plugins.amap import WMO
    d = json.loads(_get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({"latitude": round(p["lat"], 2), "longitude": round(p["lon"], 2), "timezone": "auto", "forecast_days": 7,
        "current": "temperature_2m,apparent_temperature,weather_code", "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,wind_speed_10m_max"}), 10))
    q, c, out = d["daily"], d["current"], []
    for i, t in enumerate(q["time"]):
        x = date.fromisoformat(t)
        wet = (q["precipitation_sum"][i] or 0) >= .5 and (q["precipitation_probability_max"][i] or 0) >= 35 or (q["precipitation_probability_max"][i] or 0) >= 60
        if not wet and (q["precipitation_probability_max"][i] or 0) < 20 and q["weather_code"][i] >= 50:
            q["weather_code"][i] = 3                                # a drop that nobody will notice is a grey day
        out.append({"date": t, "day": ("今天", "明天", "后天")[i] if i < 3 else "周" + WD[x.weekday()], "text": WMO.get(q["weather_code"][i], ""), "hi": round(q["temperature_2m_max"][i]), "lo": round(q["temperature_2m_min"][i]),
                    "rain": q["precipitation_probability_max"][i] or 0, "wet": bool(wet), "snow": q["weather_code"][i] in (71, 73, 75, 77, 85, 86), "wind": round(q["wind_speed_10m_max"][i] or 0)})
    return {"now": round(c["temperature_2m"]), "feel": round(c["apparent_temperature"]), "text": WMO.get(c["weather_code"], ""), "days": out}


def wear(lo, hi):
    m = (lo + hi) / 2
    return ("很冷", "羽绒服、帽子和手套") if m < 2 else ("冷", "厚外套，里面穿毛衣") if m < 10 else ("有点凉", "外套") if m < 17 else ("不冷不热", "长袖，早晚加一件薄外套") if m < 23 else ("有点热", "短袖") if m < 28 else ("很热", "短袖，注意防晒")


def weather_words(w, n=None):
    """(what to say, rows for the screen)"""
    D = w["days"][:max(3, n or 3)]
    lo, hi = min(x["lo"] for x in D), max(x["hi"] for x in D)
    cold, coat = wear(lo, hi)
    say = f"那边现在{w['text']}，{_deg(w['now'])}" + (f"，感觉像{_deg(w['feel'])}" if abs(w["feel"] - w["now"]) >= 3 else "") + f"。这几天{_deg(lo)}到{_deg(hi)}，{cold}，穿{coat}。"
    wet = [x for x in w["days"] if x["wet"]]
    snow = [x for x in wet if x["snow"]]
    say += (f"{'、'.join(x['day'] for x in wet[:4])}可能{'下雪' if snow and len(snow) == len(wet) else '下雨'}，带伞。" if wet else "后面七天都不太会下雨。")
    if hi - lo >= 12:
        say += "早晚温差大。"
    return say, [{"t": x["day"], "text": f"{x['text']} {x['lo']}° ~ {x['hi']}°", "note": f"降水概率 {x['rain']}%"} for x in w["days"][:4]], coat, cold


def sky_shape(w):
    D = w["days"][:3]
    return "snow" if any(x["snow"] for x in D) else "rain" if any(x["wet"] for x in D) else "sun" if "晴" in w["text"] else "cloud"


def _deg(n):
    return f"零下{-n}度" if n < 0 else f"{n}度"


# -- tickets, from the web ------------------------------------------------------------
def _trust(title, url, name):
    h = (urllib.parse.urlparse(url).hostname or "").lower()
    if re.search(r"(baidu|sina|sohu|163|zhihu|toutiao|xiaohongshu|douyin|bilibili|\.bj\.cn$)", h):
        return 0
    if h.endswith(".gov.cn") or re.search(r"官方网站|官网$|官网[ -]", title) or (h.endswith(("org.cn", ".cn", ".com")) and re.search(rf"[-—|]\s*{re.escape(name)}(博物院|博物馆|景区|风景区|旅游区)?\s*$", title)):
        return 3
    return 2 if h.endswith("bendibao.com") else 1 if re.search(r"(ctrip|trip\.com|tuniu|qunar|mafengwo|ly\.com)", h) else 0


def tickets(name):
    """{price, hours, book, closed, source, url}: sentences quoted from the best page found, official pages first."""
    def make():
        from .plugins import websearch as W
        rows = W._run(W._SEARCH % (json.dumps(f"{name} 门票价格 开放时间 预约 官网"), "false", W.MARK), 24)
        W.LAST = time.time()
        rows = sorted((r for r in rows if _trust(r["title"], r["url"], name)), key=lambda r: -_trust(r["title"], r["url"], name))
        got = {}
        for r in rows[:3]:
            text = r["text"] + "\n" + (safe(W._run, W._READ % (json.dumps(r["url"]), W.MARK), 30, other={}) or {}).get("text", "")
            W.LAST = time.time()
            for k, v in quote(text).items():
                got.setdefault(k, {"text": v, "from": re.split(r"\s*[-|—_]\s*", r["title"])[-1][:18] or r["title"][:18], "url": r["url"], "official": _trust(r["title"], r["url"], name) == 3})
            if len(got) >= 3 and "price" in got or len(got) == 4:
                break
        return got
    return _kept("t3", name, 4, make) or {}


def quote(text):
    """The sentences of a page that say what a ticket costs, when it is open, how to book."""
    out, best = {}, {}
    for s in re.split(r"[。；;\n！!]|(?<=[^\d])\s{2,}", text):
        s = re.sub(r"^\W*(?:\(?[\d一二三四五六七八九十]{1,2}[、.)）]\s*)+|\s+", lambda m: "" if m.start() == 0 else " ", s).strip(" ：:·-…")
        if not 8 <= len(s) <= 110:
            continue
        for k, must, more in (("price", r"\d+\s*元", r"门票|大门票|票价|成人|全价|旺季|淡季|免费"), ("hours", r"\d{1,2}[:：]\d{2}", r"开放时间|开馆|开放|入园|入馆|营业|检票|闭园|停止"),
                              ("book", r"预约|预订|实名", r"提前|需|须|小程序|公众号|官网|天"), ("closed", r"(周|星期)[一二三四五六日].{0,12}(闭馆|闭园|不开放|休息)", r"除|节假日|全天")):
            if re.search(must, s):
                n = len(set(re.findall(more, s))) * 2 + (2 if re.search(str(date.today().year), s) else 0) - len(s) / 60 - (4 if re.search(r"酒店|套餐|团|接送|讲解|导游|停车|观众最|优惠|半价|学生|老人|儿童|特展|钟表|珍宝", s) else 0)
                if n > 1 and n > best.get(k, 0):
                    best[k], out[k] = n, s
    if "旺季" in out.get("price", "") and "淡季" not in out["price"]:                     # both seasons, or the wrong price is told half the year
        low = re.search(r"(?:[（(]\d[）)]\s*)?([^。；;\n]{0,40}淡季[^。；;\n]{0,30}\d+\s*元[^。；;，,\n]{0,8})", text)
        if low:
            out["price"] += "；" + re.sub(r"^\W*\d?[）)]\s*", "", low[1]).strip()
    return out


# -- getting there ----------------------------------------------------------------------
def way_there(dest, home):
    """From the user's own start: by car and by public transport; for a far place also its station and airport."""
    with ThreadPoolExecutor(4) as ex:
        car = ex.submit(safe, trip, "route", home["lat"], home["lon"], dest["lat"], dest["lon"], "car")
        bus = ex.submit(safe, trip, "route", home["lat"], home["lon"], dest["lat"], dest["lon"], "transit")
        return {"car": car.result(), "bus": bus.result(), "km": apart(home, dest)}


def arrive(dest):
    """For a town: the railway station and the airport nearest to it and the drive from each."""
    out = []
    for word, rx, r in (("火车站", r"站$", 30000), ("机场", r"机场$", 70000)):
        rows = [x for x in near(word, dest, r, 25) if re.search(rx, re.sub(r"[（(].*", "", x["name"])) and not re.search(r"地铁|公交|停车|进站|出站|大巴|巴士", x["name"])]
        if word == "火车站":
            rows.sort(key=lambda x: (not re.search(r"[东西南北]站", x["name"]), x["meters"]))
        if rows:
            x = rows[0]
            c = safe(trip, "route", x["lat"], x["lon"], dest["lat"], dest["lon"], "car")
            if c:
                out.append({"name": re.sub(r"[（(].*", "", x["name"]), "seconds": c["seconds"], "meters": c["meters"], "lat": x["lat"], "lon": x["lon"]})
    return out


# -- the page to take along -----------------------------------------------------------------
def page(g):
    """One file with everything, pictures included, for the phone or the printer. -> path"""
    from .plugins.work import _mins
    e = lambda s: html.escape(str(s or ""))
    pin = lambda s: f"https://uri.amap.com/marker?position={s['lon']:.6f},{s['lat']:.6f}&name={urllib.parse.quote(s['name'])}"
    B = []
    hero = g.get("hero") or {}
    B.append(f"<header{' style=background-image:url(' + hero['src'] + ')' if hero else ''}><div><h1>{e(g['name'])}</h1><p>{e(g.get('intro'))}</p></div></header><main>")
    if g.get("way"):
        B.append("<h2>怎么去</h2>" + "".join(f"<p>{e(x)}</p>" for x in g["way"]))
    if g.get("weather"):
        B.append(f"<h2>天气</h2><p>{e(g['weather_say'])}</p><div class=w>" + "".join(f"<div><b>{e(x['day'])}</b>{e(x['text'])}<br>{x['lo']}° ~ {x['hi']}°<br><i>降水 {x['rain']}%</i></div>" for x in g["weather"]["days"]) + "</div>")
    if g.get("tickets"):
        B.append("<h2>门票和时间</h2>" + "".join(f"<p><b>{k}</b>{e(g['tickets'][i]['text'])}<small>{'<a href=' + chr(34) + e(g['tickets'][i]['url']) + chr(34) + '>' if g['tickets'][i].get('url') else ''}{e(g['tickets'][i]['from'])}{'</a>' if g['tickets'][i].get('url') else ''}</small></p>" for i, k in (("price", "门票"), ("hours", "开放"), ("book", "预约"), ("closed", "休息")) if i in g["tickets"]) + "<p class=n>出发前再看一次官网。</p>")
    for k, day in enumerate(g["days"]):
        B.append(f"<h2>{'第' + '一二三四五六七'[k] + '天' if len(g['days']) > 1 else '怎么玩'}</h2>")
        for i, s in enumerate(day["stops"]):
            f = s.get("photo") or {}
            B.append(f"<section>{'<img src=' + f['src'] + '>' if f else ''}<h3>{i + 1}. <a href='{e(pin(s))}'>{e(s['name'])}</a></h3><p>{e(s.get('text'))}</p>" + (f"<p><b>开放</b>{e(s['hours'])}</p>" if s.get("hours") else "") + (f"<p><b>门票</b>{e(s['price'])}</p>" if s.get("price") else "") + (f"<small>{e(f['by'])}</small>" if f else "") + "</section>")
            g_ = day["legs"][i] if i < len(day["legs"]) else None
            if g_:
                B.append(f"<p class=l>↓ {'步行' if g_['mode'] == 'walk' else '打车'} {_mins(g_['seconds'])}，{g_['meters'] / 1000:.1f} 公里</p>")
        if day.get("food"):
            B.append("<p><b>附近吃的</b>" + "、".join(f"<a href='{e(pin(x))}'>{e(x['name'])}</a>（{x['meters']} 米）" for x in day["food"]) + "</p>")
    if g.get("hotel"):
        B.append(f"<h2>住哪里</h2><p>{e(g['hotel_say'])}</p><p>" + "、".join(f"<a href='{e(pin(x))}'>{e(x['name'])}</a>" for x in g["hotel"]) + "</p>")
    B.append(f"<p class=n>{datetime.now():%Y-%m-%d} 整理。地点、路程：Apple 地图；天气：Open-Meteo；介绍：维基百科、维基导游（CC BY-SA）；照片：Wikimedia Commons，作者写在图下。路上时间是按查询时的路况估的。</p></main>")
    css = "body{margin:0;background:#f6f5f2;color:#1d2126;font:17px/1.75 -apple-system,'PingFang SC',sans-serif}header{min-height:46vh;background:#16324a center/cover;display:flex;align-items:flex-end;color:#fff}header div{padding:60px 22px 20px;width:100%;background:linear-gradient(transparent,rgba(0,0,0,.72))}h1{font-size:38px;margin:0}header p{margin:6px 0 0;max-width:720px}main{max-width:760px;margin:auto;padding:8px 22px 60px}h2{font-size:25px;margin:40px 0 10px}h3{font-size:20px;margin:12px 0 2px}p{margin:6px 0}p b{margin-right:10px}a{color:#0b5cad}img{width:100%;display:block}section{margin:14px 0}small,.n{display:block;color:#6d747b;font-size:13px}.l{color:#8a4b12}.w{display:flex;gap:18px;overflow-x:auto}.w div{flex:0 0 92px;font-size:15px;line-height:1.5}.w b{display:block}.w i{font-style:normal;color:#6d747b}"
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / (re.sub(r"[/:\\]", "", g["name"]) + (f" {len(g['days'])}天" if len(g["days"]) > 1 else "") + ".html")
    f.write_text(f"<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{e(g['name'])}攻略</title><style>{css}</style><body>{''.join(B)}</body></html>", encoding="utf-8")
    return f
