"""Feishu (飞书): the user's own calendar and tasks, and notes sent to their own Feishu (added locally, not upstream).

It works through a Feishu app the user creates themselves (open.feishu.cn > 企业自建应用):
  ~/.jarvis/config.json   {"feishu": {"app_id": "cli_...", "app_secret": "..."}}     typed in by the user, never logged
  ~/.jarvis/feishu.json   the user's sign-in tokens, readable by this user only

Connect once with:   python -m jarvis.plugins.feishu      (asks for the app id and secret, then opens the Feishu
sign-in page; the app needs the redirect URL  http://127.0.0.1:8766/callback  and the scopes in SCOPES).
Until that is done the plugin offers no tools, so Jarvis simply says Feishu is not connected.

Reading uses the user's own identity. Messages go out as the app's bot and only ever to the user themself.
Nothing here writes to Feishu in the same breath as web content reaching the model (see plugins.websearch.LAST).
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from .. import config
from ..paths import DATA

BASE = "https://open.feishu.cn/open-apis"
STORE = DATA / "feishu.json"
PORT = 8766
REDIRECT = f"http://127.0.0.1:{PORT}/callback"
SCOPES = "offline_access calendar:calendar task:task:read task:task:write"
_tenant = {"token": "", "until": 0}
_cal = {}


# -- plumbing --------------------------------------------------------------
def _app():
    c = config.section("feishu")
    return c.get("app_id", ""), c.get("app_secret", "")


def _load():
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(d):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, STORE)


def _http(method, url, token="", body=None, params=None):
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            raise RuntimeError(f"Feishu HTTP {e.code}")
    code = data.get("code", 0)
    if code not in (0, "0", None):
        raise RuntimeError(f"Feishu error {code}: {data.get('msg') or data.get('error_description') or data.get('error')}")
    return data


def _token_call(body):
    app_id, secret = _app()
    d = _http("POST", f"{BASE}/authen/v2/oauth/token", body={**body, "client_id": app_id, "client_secret": secret})
    d = d.get("data") or d
    now = time.time()
    s = _load()
    s.update(access_token=d["access_token"], expires_at=now + int(d.get("expires_in", 7200)) - 120)
    if d.get("refresh_token"):
        s.update(refresh_token=d["refresh_token"], refresh_expires_at=now + int(d.get("refresh_token_expires_in", 604800)) - 300)
    _save(s)
    return s


def user_token():
    s = _load()
    if s.get("access_token") and time.time() < s.get("expires_at", 0):
        return s["access_token"]
    if s.get("refresh_token") and time.time() < s.get("refresh_expires_at", 0):
        return _token_call({"grant_type": "refresh_token", "refresh_token": s["refresh_token"]})["access_token"]
    raise RuntimeError("Feishu sign-in has expired: the user needs to run the Feishu connect step again")


def tenant_token():
    if _tenant["token"] and time.time() < _tenant["until"]:
        return _tenant["token"]
    app_id, secret = _app()
    d = _http("POST", f"{BASE}/auth/v3/tenant_access_token/internal", body={"app_id": app_id, "app_secret": secret})
    _tenant.update(token=d["tenant_access_token"], until=time.time() + int(d.get("expire", 7200)) - 120)
    return _tenant["token"]


def connected():
    s = _load()
    now = time.time()
    return bool(_app()[0] and ((s.get("refresh_token") and now < s.get("refresh_expires_at", 0))
                               or (s.get("access_token") and now < s.get("expires_at", 0))))


def _guard():
    """Refuse to write to Feishu right after web text reached the model: a web page must not be able to cause it."""
    try:
        from . import websearch
        if time.time() - websearch.LAST < 90:
            return {"ok": False, "error": "just read the web: ask the user to confirm, and do this on their next request"}
    except Exception:
        pass
    return None


# -- time ------------------------------------------------------------------
def _day(day):
    d = (day or "today").strip().lower()
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if d in ("today", "今天", ""):
        return base
    if d in ("tomorrow", "明天"):
        return base + timedelta(days=1)
    if d in ("后天",):
        return base + timedelta(days=2)
    return datetime.strptime(d[:10], "%Y-%m-%d")


def _when(text):
    t = (text or "").strip().replace("T", " ").replace("/", "-")
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(t, f)
        except ValueError:
            pass
    raise ValueError("time must look like 2026-12-15 15:00")


def _clock(ts):
    return datetime.fromtimestamp(int(ts)).strftime("%m-%d %H:%M")


# -- calendar --------------------------------------------------------------
def _calendar_id():
    if not _cal.get("id"):
        d = _http("POST", f"{BASE}/calendar/v4/calendars/primary", user_token())
        _cal["id"] = d["data"]["calendars"][0]["calendar"]["calendar_id"]
    return _cal["id"]


def agenda(day="today", days=1, **_):
    start = _day(day)
    end = start + timedelta(days=max(1, min(int(days or 1), 14)))
    d = _http("GET", f"{BASE}/calendar/v4/calendars/{urllib.parse.quote(_calendar_id(), safe='')}/events/instance_view",
              user_token(), params={"start_time": int(start.timestamp()), "end_time": int(end.timestamp())})
    out = []
    for e in (d.get("data") or {}).get("items") or []:
        if e.get("status") == "cancelled":
            continue
        st, en = e.get("start_time") or {}, e.get("end_time") or {}
        out.append({"title": e.get("summary") or "(无标题)",
                    "start": _clock(st["timestamp"]) if st.get("timestamp") else st.get("date", ""),
                    "end": _clock(en["timestamp"]) if en.get("timestamp") else en.get("date", ""),
                    "all_day": not st.get("timestamp"), "place": (e.get("location") or {}).get("name", "")})
    out.sort(key=lambda x: x["start"])
    return {"ok": True, "from": start.strftime("%Y-%m-%d"), "to": end.strftime("%Y-%m-%d"), "events": out}


def add_event(title, start, minutes=60, **_):
    g = _guard()
    if g:
        return g
    s = _when(start)
    e = s + timedelta(minutes=max(5, int(minutes or 60)))
    d = _http("POST", f"{BASE}/calendar/v4/calendars/{urllib.parse.quote(_calendar_id(), safe='')}/events", user_token(),
              body={"summary": title, "start_time": {"timestamp": str(int(s.timestamp()))},
                    "end_time": {"timestamp": str(int(e.timestamp()))}})
    return {"ok": True, "title": title, "start": s.strftime("%Y-%m-%d %H:%M"), "end": e.strftime("%H:%M"),
            "event_id": ((d.get("data") or {}).get("event") or {}).get("event_id", "")}


# -- tasks -----------------------------------------------------------------
def tasks(**_):
    d = _http("GET", f"{BASE}/task/v2/tasks", user_token(), params={"completed": "false", "page_size": 50, "type": "my_tasks"})
    out = []
    for t in (d.get("data") or {}).get("items") or []:
        due = (t.get("due") or {}).get("timestamp")
        out.append({"title": t.get("summary", ""), "due": _clock(int(due) // 1000) if due else ""})
    return {"ok": True, "open_tasks": out}


def add_task(title, due="", **_):
    g = _guard()
    if g:
        return g
    body = {"summary": title}
    me = _load().get("open_id")
    if me:
        body["members"] = [{"id": me, "type": "user", "role": "assignee"}]
    if due:
        w = _when(due)
        body["due"] = {"timestamp": str(int(w.timestamp() * 1000)), "is_all_day": len(due.strip()) <= 10}
    _http("POST", f"{BASE}/task/v2/tasks", user_token(), body=body, params={"user_id_type": "open_id"})
    return {"ok": True, "title": title, "due": due}


# -- a note to the user's own Feishu ---------------------------------------
def send_to_me(text, **_):
    g = _guard()
    if g:
        return g
    me = _load().get("open_id")
    if not me:
        return {"ok": False, "error": "not signed in"}
    _http("POST", f"{BASE}/im/v1/messages", tenant_token(), params={"receive_id_type": "open_id"},
          body={"receive_id": me, "msg_type": "text", "content": json.dumps({"text": str(text)[:4000]}, ensure_ascii=False)})
    return {"ok": True}


# -- tools for the language model ------------------------------------------
def tools():
    if not connected():
        return []
    f = lambda name, desc, props, req=(): {"type": "function", "function": {
        "name": name, "description": desc, "parameters": {"type": "object", "properties": props, "required": list(req)}}}
    return [
        f("feishu_agenda", "The user's Feishu calendar: meetings and events for a day (or several days).",
          {"day": {"type": "string", "description": "today, tomorrow, or a date YYYY-MM-DD"},
           "days": {"type": "integer", "description": "how many days from that day, default 1"}}),
        f("feishu_add_event", "Put an event on the user's Feishu calendar.",
          {"title": {"type": "string"}, "start": {"type": "string", "description": "local time, YYYY-MM-DD HH:MM"},
           "minutes": {"type": "integer", "description": "length, default 60"}}, ("title", "start")),
        f("feishu_tasks", "The user's open Feishu tasks.", {}),
        f("feishu_add_task", "Add a task for the user in Feishu.",
          {"title": {"type": "string"}, "due": {"type": "string", "description": "optional, YYYY-MM-DD or YYYY-MM-DD HH:MM"}}, ("title",)),
        f("feishu_send_to_me", "Send a text note to the user's own Feishu (from the Jarvis bot), e.g. a summary or a "
          "reminder they asked to have on their phone. It cannot message anyone else.", {"text": {"type": "string"}}, ("text",)),
    ]


HINT = (" Feishu is connected: for meetings or the schedule in Feishu use feishu_agenda; to book time use "
        "feishu_add_event; for to-dos use feishu_tasks / feishu_add_task; to put something on the user's phone use "
        "feishu_send_to_me. Work out dates from the current time. Say times the way people speak them.")

RUN = {"feishu_agenda": agenda, "feishu_add_event": add_event, "feishu_tasks": tasks, "feishu_add_task": add_task,
       "feishu_send_to_me": send_to_me}


def provide():
    return [(t, RUN[t["function"]["name"]]) for t in tools()], HINT


# -- connect: python -m jarvis.plugins.feishu -------------------------------
def connect():
    import getpass
    import secrets
    import threading
    import webbrowser
    from http.server import BaseHTTPRequestHandler, HTTPServer

    print("\n=== 把飞书接入 Jarvis ===\n")
    app_id, secret = _app()
    if app_id and secret and input(f"已保存过应用 {app_id}，继续用它吗？(回车=是 / n=重新填) ").strip().lower() != "n":
        pass
    else:
        app_id = input("App ID（cli_ 开头）: ").strip()
        secret = getpass.getpass("App Secret（输入时不会显示）: ").strip()
        if not app_id or not secret:
            print("没有填完整，已退出。")
            return 1
        config.update(feishu={"app_id": app_id, "app_secret": secret})
    try:
        _tenant.update(token="", until=0)
        tenant_token()
        print("✓ App ID 和 App Secret 正确")
    except Exception as e:
        print(f"✗ 应用验证失败：{e}\n  请检查 App ID / App Secret 是否填对。")
        return 1

    state = secrets.token_urlsafe(16)
    got = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            ok = self.path.startswith("/callback") and q.get("state", [""])[0] == state and q.get("code")
            if ok:
                got["code"] = q["code"][0]
            elif self.path.startswith("/callback"):
                got["error"] = q.get("error", ["授权没有完成"])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(("<h2 style='font-family:sans-serif'>" + ("飞书已连接，可以关掉这个页面了。" if ok else "授权没有完成，请回到终端查看。") + "</h2>").encode())

    try:
        srv = HTTPServer(("127.0.0.1", PORT), H)
    except OSError as e:
        print(f"✗ 本机端口 {PORT} 被占用：{e}")
        return 1
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    scopes = config.section("feishu").get("scopes") or SCOPES
    url = "https://accounts.feishu.cn/open-apis/authen/v1/authorize?" + urllib.parse.urlencode(
        {"client_id": app_id, "redirect_uri": REDIRECT, "scope": scopes, "state": state, "response_type": "code"})
    print("\n正在打开飞书授权页面，请在浏览器里点「授权」。\n如果没有自动打开，请手动打开这个地址：\n" + url + "\n")
    webbrowser.open(url)
    t0 = time.time()
    while not got and time.time() - t0 < 300:
        time.sleep(0.3)
    srv.shutdown()
    if not got.get("code"):
        print("✗ 没有拿到授权：" + got.get("error", "等了 5 分钟没有结果"))
        return 1
    try:
        s = _token_call({"grant_type": "authorization_code", "code": got["code"], "redirect_uri": REDIRECT})
        me = (_http("GET", f"{BASE}/authen/v1/user_info", s["access_token"]).get("data") or {})
        s = _load()
        s.update(open_id=me.get("open_id", ""), name=me.get("name", ""))
        _save(s)
    except Exception as e:
        print(f"✗ 换取登录凭证失败：{e}")
        return 1
    if not s.get("refresh_token"):
        print("! 已登录，但飞书没有给长期凭证（应用可能没开 offline_access 权限），大约 2 小时后需要重新连接。")
    print(f"✓ 飞书已连接：{s.get('name') or s.get('open_id')}")
    for name, fn in (("读日历", lambda: agenda()), ("读任务", lambda: tasks())):
        try:
            fn()
            print(f"✓ {name} 正常")
        except Exception as e:
            print(f"✗ {name} 失败：{e}")
    print("\n完成。重新打开 Jarvis 后，就可以说「今天飞书上有什么安排」。\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(connect())
