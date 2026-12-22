"""A real place as data for the stage (added locally, not upstream): buildings with their heights, water, roads, landmarks and
the lie of the land around a named place. Everything is open data, no key and no account:
  Nominatim (OpenStreetMap)      name -> position; only the place name is sent
  OpenFreeMap vector tiles       buildings, water, roads, points of interest (data (c) OpenStreetMap contributors)
  Terrain Tiles (AWS open data)  elevation
  OpenStreetMap API              the buildings in detail: real heights, building parts, roof shapes and roof colours
  Wikipedia (zh)                 a few sentences about the place and its sights (about(), CC BY-SA)
Places looked up once are kept in ~/.jarvis/places3d/ and need no network the next time."""
import gzip
import hashlib
import io
import json
import math
import re
import struct
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .paths import DATA

DIR = DATA / "places3d"
UA = {"User-Agent": "desktop-stage/1.0", "Accept-Encoding": "gzip"}
SIZE = 44.0                       # the place fills -44..44 units on the stage
_tiles_url = [None, 0.0]
_lock = threading.Lock()


def _get(u, t=12):
    for k in (0, 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=t) as r:
                b = r.read()
            return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b
        except Exception:
            if k:
                raise
            time.sleep(.3)


# -- finding it ------------------------------------------------------------------
GOOD = {"place", "tourism", "natural", "boundary", "historic", "leisure", "waterway", "man_made", "amenity", "highway", "building", "landuse", "aeroway", "railway", "water", "mountain_pass"}


def _plain(s):
    return re.sub(r"[\s·•()（）\-]", "", str(s)).lower()


def _near(a, b):
    """Same name apart from a character or so (the map mixes simplified and traditional ones)."""
    return len(a) == len(b) >= 4 and sum(x == y for x, y in zip(a, b)) >= len(a) * .6


def find(name, strict=False):
    """{name, lat, lon, area, kind, importance} or None. strict: only a well-known place whose own name this is."""
    q = {"q": name, "format": "jsonv2", "limit": 5, "accept-language": "zh-CN,zh", "namedetails": 1}
    rows = [r for r in json.loads(_get("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(q))) if r.get("category") in GOOD]
    if strict:
        def same(r):
            names = {str(v) for v in (r.get("namedetails") or {}).values()} | {r.get("name", "")}
            return any(n == name or n.rstrip("市省县区镇") == name.rstrip("市省县区镇") or _near(n, name) for n in names)
        rows = [r for r in rows if same(r) and (r.get("importance") or 0) >= .3]
    else:
        q0 = _plain(name)

        def like(r):
            return any(len(n) >= 2 and (n in q0 or (q0 in n and len(n) <= len(q0) + 6) or _near(n, q0)) for n in (_plain(v) for v in [r.get("name", ""), *map(str, (r.get("namedetails") or {}).values())]))
        rows = [r for r in rows if like(r) and not (r.get("category") in ("amenity", "highway", "building", "man_made") and (r.get("importance") or 0) < .05)]
    if not rows:
        return None
    r = rows[0] if strict else max(rows[:3], key=lambda r: (r.get("importance") or 0) + (.2 if r.get("category") in ("tourism", "natural", "historic", "place", "boundary") else 0))
    lat, lon = float(r["lat"]), float(r["lon"])
    return {"name": name, "lat": lat, "lon": lon, "area": "，".join([x.strip() for x in r.get("display_name", "").split(",") if not x.strip().isdigit()][1:][-4:][::-1]),
            "kind": r.get("type", ""), "importance": r.get("importance") or 0}


# -- vector tiles ------------------------------------------------------------------
def _vi(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1; r |= (c & 127) << s; s += 7
        if c < 128:
            return r, i


def _fields(b):
    i = 0
    while i < len(b):
        k, i = _vi(b, i)
        w = k & 7
        if w == 0:
            v, i = _vi(b, i)
        elif w == 2:
            n, i = _vi(b, i); v = b[i:i + n]; i += n
        elif w == 5:
            v = b[i:i + 4]; i += 4
        else:
            v = b[i:i + 8]; i += 8
        yield k >> 3, v


def _value(b):
    for f, v in _fields(b):
        return (v.decode("utf-8", "replace") if f == 1 else struct.unpack("<f", v)[0] if f == 2 else struct.unpack("<d", v)[0] if f == 3
                else ((v >> 1) ^ -(v & 1)) if f == 6 else v)


def _pack(b):
    i, o = 0, []
    while i < len(b):
        v, i = _vi(b, i); o.append(v)
    return o


def _tile(b, want):
    out = {}
    for f, l in _fields(b):
        if f != 3:
            continue
        name, K, V, F, ext = "", [], [], [], 4096
        for g, v in _fields(l):
            if g == 1: name = v.decode()
            elif g == 2: F.append(v)
            elif g == 3: K.append(v.decode())
            elif g == 4: V.append(_value(v))
            elif g == 5: ext = v
        if name not in want:
            continue
        res = []
        for x in F:
            tg, gm = [], []
            for g, v in _fields(x):
                if g == 2: tg = _pack(v)
                elif g == 4: gm = _pack(v)
            parts, cur, cx, cy, i = [], [], 0, 0, 0
            while i < len(gm):
                cmd, n = gm[i] & 7, gm[i] >> 3; i += 1
                if cmd == 7:
                    if cur: cur.append(cur[0])
                    continue
                for _ in range(n):
                    cx += (gm[i] >> 1) ^ -(gm[i] & 1); cy += (gm[i + 1] >> 1) ^ -(gm[i + 1] & 1); i += 2
                    if cmd == 1:
                        cur = [(cx / ext, cy / ext)]; parts.append(cur)
                    else:
                        cur.append((cx / ext, cy / ext))
            res.append(({K[tg[k]]: V[tg[k + 1]] for k in range(0, len(tg) - 1, 2)}, parts))
        out[name] = res
    return out


def _tile_url():
    if not _tiles_url[0] or time.time() - _tiles_url[1] > 86400:
        _tiles_url[:] = [json.loads(_get("https://tiles.openfreemap.org/planet"))["tiles"][0], time.time()]
    return _tiles_url[0]


def _xy(lat, lon, z):
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def _terrain(lat, lon, radius, n=97):
    """n*n heights in metres, row by row from north-west, over the square of half-size radius."""
    from PIL import Image
    z = max(9, min(14, int(math.log2(40075016 * math.cos(math.radians(lat)) / (radius * 2 / n) / 256))))
    X, Y = _xy(lat, lon, z)
    half = radius / (40075016 * math.cos(math.radians(lat)) / 2 ** z)
    xs, ys = range(int(X - half), int(X + half) + 1), range(int(Y - half), int(Y + half) + 1)

    def one(p):
        return p, Image.open(io.BytesIO(_get(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{p[0]}/{p[1]}.png"))).convert("RGB")
    with ThreadPoolExecutor(6) as ex:
        T = dict(ex.map(one, [(x, y) for x in xs for y in ys]))
    out = []
    for j in range(n):
        for i in range(n):
            u, v = X - half + 2 * half * i / (n - 1), Y - half + 2 * half * j / (n - 1)
            r, g, b = T[(int(u), int(v))].getpixel((min(255, int(u % 1 * 256)), min(255, int(v % 1 * 256))))
            out.append(r * 256 + g + b / 256 - 32768)
    return out


SIGHT = {"attraction", "museum", "castle", "monument", "park", "place_of_worship", "stadium", "theatre", "zoo", "art_gallery", "viewpoint", "historic", "aquarium", "ruins", "garden", "library", "harbor", "square", "town_hall", "college"}


def _named(d, p):
    """The place itself is always the first sight, in the middle."""
    n = p["name"]
    return {**d, "name": n, "poi": [[n, 0, 0, "here"]] + [x for x in d["poi"] if x[0] != n]}


def _ring(pts, most=60):
    """A closed outline without points that lie on a straight line, at most `most` corners."""
    body = pts[:-1]
    out = [b for a, b, c in zip(body[-1:] + body, body, body[1:] + body[:1]) if abs((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) > .0015]
    out = out[::max(1, math.ceil(len(out) / most))] if len(out) >= 3 else body
    return out + out[:1]


# -- the buildings in detail ---------------------------------------------------------
def _num(v):
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(v or "").replace(",", "."))
    return float(m[1]) if m else None


COMPASS = {k: i * 22.5 for i, k in enumerate("N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split())}


def _osm(lat, lon, radius):
    """All elements in the square, cell by cell. Returns ({id: element}, [cells that failed])."""
    dy, dx = radius / 111320, radius / (111320 * math.cos(math.radians(lat)))

    def cell(c, deep=0):
        x0, y0, x1, y1 = c
        try:
            return json.loads(_get(f"https://api.openstreetmap.org/api/0.6/map.json?bbox={x0:.6f},{y0:.6f},{x1:.6f},{y1:.6f}", 30))["elements"], []
        except Exception as e:
            if getattr(e, "code", 0) == 400 and deep < 2:        # too many points in one go: in quarters
                xm, ym, out, bad = (x0 + x1) / 2, (y0 + y1) / 2, [], []
                for q in ((x0, y0, xm, ym), (xm, y0, x1, ym), (x0, ym, xm, y1), (xm, ym, x1, y1)):
                    a, b = cell(q, deep + 1); out += a; bad += b
                return out, bad
            print(f"place3d detail: {type(e).__name__}", flush=True)
            return [], [c]
    cells = [(lon + i * dx, lat + j * dy, lon + (i + 1) * dx, lat + (j + 1) * dy) for i in (-1, 0) for j in (-1, 0)]
    els, bad = {}, []
    with ThreadPoolExecutor(2) as ex:
        for a, b in ex.map(cell, cells):
            bad += b
            for e in a:
                els[(e["type"], e["id"])] = e
    return els, bad


def _area(r):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:]))) / 2


def _mid(r):
    n = max(1, len(r) - 1)
    return sum(a[0] for a in r[:n]) / n, sum(a[1] for a in r[:n]) / n


def _in(p, r):
    c = False
    for a, b in zip(r, r[1:]):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]:
            c = not c
    return c


def detail(lat, lon, radius, unit, guess):
    """Buildings as [height m, per, ring, base m, extras] and well-known named ones; None when the map cannot be reached.
    guess(x, z): the height the simpler map has at that point, for buildings without one of their own."""
    els, bad = _osm(lat, lon, radius)
    if len(bad) > 1 or not els:
        return None
    kx, ky = 111320 * math.cos(math.radians(lat)) / unit, 111320 / unit
    at = lambda i: (lambda e: ((e["lon"] - lon) * kx, (lat - e["lat"]) * ky))(els[("node", i)])
    full = lambda w: all(("node", i) in els for i in w.get("nodes", []))
    items = []
    for e in list(els.values()):
        t = e.get("tags") or {}
        part = t.get("building:part", "no") != "no"
        if not part and t.get("building", "no") == "no" or t.get("location") == "underground":
            continue
        rings = []
        if e["type"] == "way" and len(e.get("nodes", [])) > 3 and full(e):
            rings = [e["nodes"]]
        elif e["type"] == "relation":
            open_ = [list(els[("way", m["ref"])]["nodes"]) for m in e.get("members", []) if m["type"] == "way" and m.get("role") in ("outer", "outline", "") and ("way", m["ref"]) in els and full(els[("way", m["ref"])])]
            if t.get("type") == "building":
                continue
            while open_:                                         # outlines drawn in several pieces are joined
                r = open_.pop()
                while r[0] != r[-1]:
                    k = next((k for k, o in enumerate(open_) if r[-1] in (o[0], o[-1])), None)
                    if k is None:
                        break
                    o = open_.pop(k); r += (o if o[0] == r[-1] else o[::-1])[1:]
                if len(r) > 3 and r[0] == r[-1]:
                    rings.append(r)
        for r in rings:
            if r[0] != r[-1]:
                continue
            g = [at(i) for i in r]
            m = _mid(g)
            if math.hypot(*m) < SIZE:
                items.append({"t": t, "g": g, "m": m, "a": _area(g), "part": part, "box": (min(a[0] for a in g), min(a[1] for a in g), max(a[0] for a in g), max(a[1] for a in g))})
    grid = {}
    for p in items:
        if p["part"]:
            grid.setdefault((int(p["m"][0] // 4), int(p["m"][1] // 4)), []).append(p)
    out, famous = [], []
    for b in items:                                              # a building described part by part is not drawn as a block as well
        if b["part"]:
            continue
        x0, y0, x1, y1 = b["box"]
        mine = [p for i in range(int(x0 // 4), int(x1 // 4) + 1) for j in range(int(y0 // 4), int(y1 // 4) + 1) for p in grid.get((i, j), []) if _in(p["m"], b["g"])]
        if sum(p["a"] for p in mine) >= b["a"] * .3:
            b["gone"] = True
            for p in mine:
                p.setdefault("of", b)
        t = b["t"]
        n = str(t.get("name:zh-Hans") or t.get("name:zh") or t.get("name") or "").strip()
        if re.search(r"[\u4e00-\u9fff]", n) and len(n) <= 16 and (t.get("wikipedia") or t.get("wikidata")):
            famous.append((n, *b["m"], t.get("wikipedia", "")[3:] if t.get("wikipedia", "").startswith("zh:") else ""))

    def height(t):
        h = _num(t.get("height") or t.get("building:height"))
        if h is None and _num(t.get("building:levels")):
            h = _num(t["building:levels"]) * 3.4 + (_num(t.get("roof:height")) or 0)
        return h
    known = [(b["m"], height(b["t"])) for b in items if not b["part"] and height(b["t"])]
    for b in items:
        if b.get("gone"):
            continue
        t, own = b["t"], b.get("of")
        h = height(t) or (own and height(own["t"]))
        if not h:
            h = guess(*b["m"]) or 0
            if h <= 6:                                           # nobody measured it: about as high as its neighbours, carefully
                near = sorted((math.dist(b["m"], m), v) for m, v in known)[:7]
                near = sorted(v for d, v in near if d < 6)
                h = min(24, max(6, near[len(near) // 2] * .8)) if near and b["a"] * unit * unit > 90 else 5
        lo = _num(t.get("min_height")) or (_num(t.get("building:min_level")) or 0) * 3.4
        if h <= lo:
            continue
        x = {}
        shape = t.get("roof:shape", "flat")
        if shape != "flat":
            x["r"] = {"half-hipped": "hipped", "gambrel": "gabled", "saltbox": "gabled", "side_hipped": "hipped", "cone": "pyramidal"}.get(shape, shape)
            rh = _num(t.get("roof:height")) or (_num(t.get("roof:levels")) or 0) * 3
            if rh:
                x["h"] = round(min(rh, h - lo) / unit, 3)
            d = str(t.get("roof:direction", "")).strip().upper()
            d = COMPASS.get(d, _num(d))
            if d is not None:
                x["d"] = round(d, 1)
            if t.get("roof:orientation") == "across":
                x["x"] = 1
        if t.get("roof:material") == "roof_tiles" or t.get("building") in ("palace", "temple", "pagoda", "shrine"):
            x["t"] = 1
            if "r" not in x and not b["part"]:
                x["r"] = "hipped"
        c = str(t.get("roof:colour") or (own and own["t"].get("roof:colour")) or "")
        if re.fullmatch(r"#[0-9A-Fa-f]{6}", c):
            x["c"] = c
        if own:
            x["g"] = [round(v, 2) for v in own["m"]]
        out.append((h, sum(math.dist(a, c) for a, c in zip(b["g"], b["g"][1:])), [(round(a, 2), round(c, 2)) for a, c in b["g"]], lo, x))
    return out, famous


# -- what there is to say ----------------------------------------------------------------
def _short(s, most=84):
    """The first sentences of an article, fit for the ear."""
    while True:
        s, k = re.subn(r"（[^（）]*）|\([^()]*\)|\[[^\[\]]*\]", "", s)
        if not k:
            break
    out = ""
    for q in re.findall(r"[^。！？\n]+[。！？]", re.sub(r"\s+|中华人民共和国", "", s)):
        if out and len(out) + len(q) > most:
            break
        out += q
        if len(out) > most * .55:
            break
    if len(out) > most * 1.5:                                    # one endless sentence: up to its last comma in reach
        k = out.rfind("，", 20, most)
        out = out[:k] + "。" if k > 0 else ""
    return out


def about(name, p, d, want=4):
    """{name: sentences} from Wikipedia: the place first, then sights that are on the map. Only names are sent."""
    f = DIR / ("w5 " + hashlib.md5(f"{name} {p['lat']:.3f}".encode()).hexdigest()[:14] + ".json")
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        pass
    sights = [x for x in (d or {}).get("poi", []) if x[3] != "here" and _plain(x[0]) != _plain(name)][:38]
    title = {name: name, **{x[0]: (x[4] if len(x) > 4 and x[4] else x[0]) for x in sights}}
    names, got, weight = list(title), {}, {}

    def ask(part):
        q = {"action": "query", "prop": "extracts|coordinates", "exintro": 1, "explaintext": 1, "exlimit": 20, "colimit": 50, "redirects": 1, "titles": "|".join(title[n] for n in part), "format": "json", "variant": "zh-cn", "formatversion": 2}
        return json.loads(_get("https://zh.wikipedia.org/w/api.php?" + urllib.parse.urlencode(q), 8))["query"]
    with ThreadPoolExecutor(2) as ex:
        for part, r in zip([names[:20], names[20:40]], ex.map(ask, [x for x in (names[:20], names[20:40]) if x])):
            to = {x["from"]: x["to"] for k in ("normalized", "redirects", "converted") for x in r.get(k, [])}
            pages = {x["title"]: x for x in r.get("pages", [])}
            for n in part:
                t = title[n]
                for _ in range(4):
                    t = to.get(t, t)
                x = pages.get(t) or {}
                s = _short(x.get("extract") or "")
                if len(s) < 14 or re.search(r"可以指|可能指|消歧义|可指", s):
                    continue
                c = (x.get("coordinates") or [None])[0]
                town = [w.rstrip("市省区县") for w in re.split("，", p.get("area", "")) if len(w) > 1 and w != "中国"]
                here = math.hypot((c["lat"] - p["lat"]) * 111, (c["lon"] - p["lon"]) * 96) < 4 if c else any(w in s for w in [*town, name])
                if here:                                         # the article must be about this very place, not a namesake
                    got[n] = s; weight[n] = len(x.get("extract") or "")
    out = {n: got[n] for n in names if n in got}
    first = {name: out.pop(name)} if name in out else {}
    spot, here, walk = {x[0]: (x[1], x[2]) for x in sights}, (0, 0), []
    best = sorted(out, key=lambda n: -weight[n])[:want]          # the ones with the most to tell, in the order of a walk
    while best:
        n = min(best, key=lambda n: math.dist(spot[n], here)); best.remove(n); walk.append(n); here = spot[n]
    out = {**first, **{n: out[n] for n in walk}}
    if out and d:
        try:
            f.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return out


def build(p):
    """Place from find() -> everything the page needs (hud/stage.html, message stage_place)."""
    key = hashlib.md5(f"v3 {p['lat']:.4f} {p['lon']:.4f}".encode()).hexdigest()[:16]
    f = DIR / f"{key}.json"
    try:
        return _named(json.loads(f.read_text(encoding="utf-8")), p)
    except Exception:
        pass
    lat, lon, z = p["lat"], p["lon"], 14
    wild = p["kind"] in ("peak", "waterfall", "volcano", "nature_reserve", "national_park", "protected_area", "valley", "mountain_range", "ridge", "lake", "glacier", "canyon", "desert")
    radius = 2400 if wild else 1150
    metre = 40075016 * math.cos(math.radians(lat)) / 2 ** z          # metres in one tile
    X, Y = _xy(lat, lon, z)
    h = radius / metre
    url = _tile_url()
    want = {"building", "water", "waterway", "transportation", "poi", "landcover", "mountain_peak"}

    def one(q):
        try:
            return q, _tile(_get(url.format(z=z, x=q[0], y=q[1])), want)
        except Exception as e:
            print(f"place3d tile: {type(e).__name__}", flush=True)
            return q, {}
    cells = [(x, y) for x in range(int(X - h), int(X + h) + 1) for y in range(int(Y - h), int(Y + h) + 1)]
    with ThreadPoolExecutor(8) as ex:
        ter = ex.submit(lambda: _terrain(lat, lon, radius))
        tiles = list(ex.map(one, cells))
        try:
            ter = ter.result(25)
        except Exception as e:
            print(f"place3d terrain: {type(e).__name__}", flush=True); ter = []
    unit = radius / SIZE                                             # metres in one stage unit
    to = lambda q, pt: (round((q[0] + pt[0] - X) * metre / unit, 2), round((q[1] + pt[1] - Y) * metre / unit, 2))
    inside = lambda a, m=0: abs(a[0]) <= SIZE + m and abs(a[1]) <= SIZE + m
    B, W, R, G, P, seen = [], [], [], [], [], set()
    for q, t in tiles:
        for tags, parts in t.get("building", []):
            if tags.get("hide_3d"):
                continue
            H = float(tags.get("render_height") or 6)
            for part in parts:
                pts = [to(q, a) for a in part]
                if len(pts) < 4 or not inside(pts[0]) or not all(-.02 <= a[0] <= 1.02 and -.02 <= a[1] <= 1.02 for a in part[:1]):
                    continue
                per = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
                B.append((H, per, pts, float(tags.get("render_min_height") or 0)))
        for layer, out in (("water", W), ("landcover", G)):
            for tags, parts in t.get(layer, []):
                if layer == "landcover" and tags.get("class") not in ("wood", "grass", "farmland", "wetland"):
                    continue
                for part in parts:
                    pts = [to(q, a) for a in part]
                    if len(pts) >= 4:
                        out.append([c for a in pts[::max(1, len(pts) // 160)] for c in a])
        for layer, classes in (("transportation", ("motorway", "trunk", "primary", "secondary", "tertiary", "minor", "path", "rail")), ("waterway", ("river", "stream", "canal"))):
            for tags, parts in t.get(layer, []):
                c = tags.get("class")
                if c in classes:
                    w = 9 if layer == "waterway" else {"motorway": 5, "trunk": 5, "primary": 4, "secondary": 3, "tertiary": 2}.get(c, 1)
                    for part in parts:
                        pts = [a for a in (to(q, a) for a in part) if inside(a, 3)]
                        if len(pts) > 1:
                            R.append([w] + [v for a in pts for v in a])
        for layer in ("poi", "mountain_peak"):
            for tags, parts in t.get(layer, []):
                n = str(tags.get("name:zh-Hans") or tags.get("name:zh") or tags.get("name") or "").strip()
                c = tags.get("class") or ""
                if not parts or not n or n in seen or len(n) > 24 or not (c in SIGHT or layer == "mountain_peak" or tags.get("subclass") in SIGHT):
                    continue
                a = to(q, parts[0][0])
                if inside(a, -2):
                    seen.add(n)
                    rank = {"attraction": 0, "castle": 0, "monument": 1, "museum": 1, "viewpoint": 1, "historic": 1, "zoo": 2, "theatre": 2, "art_gallery": 2, "stadium": 2, "park": 2, "place_of_worship": 3}.get(c, 4)
                    P.append((rank * 8 + math.hypot(*a) * .25, n, a[0], a[1], c or "peak"))
    simple = [(_mid(b[2]), b[0]) for b in B]

    def guess(x, y):
        m = min(simple, key=lambda s: (s[0][0] - x) ** 2 + (s[0][1] - y) ** 2, default=None)
        return m[1] if m and math.dist(m[0], (x, y)) < .6 else None
    fine = None
    if not wild:
        try:
            fine = detail(lat, lon, radius, unit, guess)
        except Exception as e:
            print(f"place3d detail: {type(e).__name__}: {str(e)[:80]}", flush=True)
    B = [(*b, {}) for b in B]
    if fine and len(fine[0]) > 20:
        B = fine[0]
        for n, x, y, w in fine[1]:
            P = [q for q in P if q[1] != n]
            P.append((-4 + math.hypot(x, y) * .25, n, round(x, 2), round(y, 2), "attraction", w))
    P = [q if len(q) > 5 else (*q, "") for q in P]
    B.sort(key=lambda b: -(b[0] / unit * 9 + b[1] * 3 - math.hypot(*b[2][0]) * .5 + (4 if b[4] else 0)))      # when there are too many, the tall, the large and the near stay
    B = B[:3600]
    R.sort(key=lambda r: -r[0])
    P.sort()
    zh = [x for x in P if re.search(r"[\u4e00-\u9fff]", x[1])]
    P = zh if len(zh) >= 5 else [x for x in P if re.search(r"[\u4e00-\u9fffA-Za-z]", x[1])]
    out = {"lat": lat, "lon": lon, "radius": radius, "unit": unit, "b": [[round(H / unit, 2), round(lo / unit, 2), [c for a in _ring(pts) for c in a], *([x] if x else [])] for H, _, pts, lo, x in B], "tall": round(max([b[0] for b in B] or [0])),
           "w": W[:260], "g": G[:200], "r": R[:1500], "t": [], "n": 97, "relief": 0, "poi": [[n, x, y, c, w] for _, n, x, y, c, w in P[:40]], "fine": bool(fine)}
    if ter:
        s = sorted(ter); lo, hi = s[len(s) // 50], s[-len(s) // 50]
        out["relief"], out["low"] = round(hi - lo), round(lo)
        out["t"] = [round(max(0, v - lo) / unit, 2) for v in ter]
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    except OSError:
        pass
    return _named(out, p)
