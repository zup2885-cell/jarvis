"""The day's brief (added locally, not upstream): weather, today's plan and today's reminders in a few spoken sentences.
Said once each morning when Jarvis starts (service.morning_question), and on request through daily_brief."""
from datetime import datetime


def parts():
    out = {"date": f"{datetime.now():%m月%d日} 星期{'一二三四五六日'[datetime.now().weekday()]}"}
    try:
        from . import amap
        w = amap.weather()
        if w.get("ok"):
            d = (w.get("days") or [{}])[0]
            out["weather"] = {"city": w.get("city"), "now": w.get("now"), "temp": w.get("temp"), "high": d.get("high"),
                              "low": d.get("low"), "rain_chance": d.get("rain_chance"), "day": d.get("day")}
    except Exception as e:
        print(f"brief weather: {type(e).__name__}: {str(e)[:100]}", flush=True)
    try:
        from .. import schedule
        out["plan"] = [{"start": i.get("start", ""), "title": i.get("title", "")} for i in schedule.load()["items"] if not i.get("done")]
    except Exception:
        out["plan"] = []
    try:
        from . import reminders
        out["reminders"] = [{"time": i["at"][11:16], "text": i["text"]} for i in reminders.today()]
    except Exception:
        out["reminders"] = []
    return out


def compose():
    p, s = parts(), []
    w = p.get("weather")
    if w:
        line = f"今天{w['city'] or ''}{w.get('day') or w['now']}，{w['low']}到{w['high']}度，现在{w['temp']}度"
        rain = w.get("rain_chance")
        if (rain or 0) >= 50 or "雨" in str(w.get("day") or ""):
            line += "，可能下雨，记得带伞"
        s.append(line + "。")
    if p["plan"]:
        first = "、".join(f"{i['start']}{i['title']}".strip() for i in p["plan"][:4])
        s.append(f"今天有{len(p['plan'])}项安排：{first}。")
    if p["reminders"]:
        s.append("提醒有：" + "、".join(f"{i['time']}{i['text']}" for i in p["reminders"][:3]) + "。")
    return "".join(s), p


def provide():
    tool = {"type": "function", "function": {"name": "daily_brief", "parameters": {"type": "object", "properties": {}},
            "description": "Today at a glance: date, weather, the day plan and today's reminders. Use for 今天怎么样/今天有什么/简报."}}
    return [(tool, lambda **_: {"ok": True, **parts()})], ""
