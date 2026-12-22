"""Cloud speech recognition for what the user says AFTER the wake word (added locally, not upstream).

Uses Volcengine's 豆包流式语音识别模型2.0 (the user's choice, 2026-12-16: 1 yuan an hour of speech), in the "nostream" mode
that answers once the whole sentence is in and is the more accurate one:
  wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_nostream     resource volc.seedasr.sauc.duration
The wake word is still heard on this computer only; nothing is sent until Jarvis has been called. If the cloud does
not answer in time, the caller falls back to the local model.

Keys live in ~/.jarvis/config.json, typed in by the user (python -m jarvis.cloud_asr), never logged:
  {"volc_asr": {"api_key": "..."}}                          new console
  {"volc_asr": {"app_id": "...", "access_token": "..."}}    old console
  {"volc_asr": {..., "on": false}}                          switch off without deleting the key
  {"volc_asr": {..., "names": true}}                        also send the names of the Feishu chats as words to listen for
                                                            (asked at setup; off unless the user said yes)
"""
import gzip
import json
import struct
import time
import uuid

import numpy as np

from . import config

URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_nostream"
RESOURCE = "volc.seedasr.sauc.duration"
WORDS = ["艾拉", "飞书", "剪映", "微信", "访达", "抖音", "小红书", "视频号", "OpenFilm", "热点雷达", "日程", "文案", "口播稿",
         "发吧", "不发", "退下吧"]
SR = 16000
_down_until = 0.0          # after a failure, stay local for a short while instead of waiting on every sentence


def _cfg():
    return config.section("volc_asr")


def on():
    c = _cfg()
    return c.get("on", True) is not False and bool(c.get("api_key") or (c.get("app_id") and c.get("access_token")))


def _words():
    out = list(WORDS) + [str(w) for w in (_cfg().get("words") or [])]
    if _cfg().get("names", True) is not False:
        import re
        for mod_name in ("larkapp", "wechatapp"):
            try:
                mod = __import__(f"jarvis.plugins.{mod_name}", fromlist=["_known"])
                for n in mod._known():
                    out += [x for x in re.split(r"[（()）]", n) if 2 <= len(x.strip()) <= 12]
            except Exception:
                pass
    return list(dict.fromkeys(w.strip() for w in out if w.strip()))[:300]


def _frame(kind, flags, payload, json_body=False):
    z = gzip.compress(payload)
    return bytes([0x11, kind << 4 | flags, (0x10 if json_body else 0) | 1, 0]) + struct.pack(">I", len(z)) + z


def _parse(m):
    """One message of the server -> (is it the last one, its JSON). Raises on an error message."""
    size, kind, flags, comp = (m[0] & 15) * 4, m[1] >> 4, m[1] & 15, m[2] & 15
    b = m[size:]
    if kind == 15:
        code, n = struct.unpack(">II", b[:8])
        msg = b[8:8 + n]
        raise RuntimeError(f"Volcengine ASR {code}: {(gzip.decompress(msg) if comp == 1 else msg).decode('utf-8', 'replace')[:160]}")
    if flags & 1:
        b = b[4:]                                             # the sequence number
    n = struct.unpack(">I", b[:4])[0]
    p = b[4:4 + n]
    return bool(flags & 2), json.loads((gzip.decompress(p) if comp == 1 else p) or b"{}") if n else {}


FLASH_URL = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/recognize/flash"
_HTTPS_POOL = []
_POOL_LOCK = __import__("threading").Lock()


def _post_flash_keepalive(body: bytes, head: dict, timeout: float):
    import http.client, ssl
    ctx = ssl.create_default_context()
    conn = None
    with _POOL_LOCK:
        if _HTTPS_POOL:
            conn = _HTTPS_POOL.pop()
    for attempt in (0, 1):
        try:
            if conn is None:
                conn = http.client.HTTPSConnection("openspeech.bytedance.com", 443, timeout=timeout, context=ctx)
            else:
                conn.timeout = timeout
            req_head = {**head, "Connection": "keep-alive"}
            conn.request("POST", "/api/v3/auc/bigmodel/recognize/flash", body=body, headers=req_head)
            resp = conn.getresponse()
            code = resp.getheader("X-Api-Status-Code") or ""
            msg = resp.getheader("X-Api-Message") or ""
            raw = resp.read().decode("utf-8", "ignore")
            with _POOL_LOCK:
                if len(_HTTPS_POOL) < 2:
                    _HTTPS_POOL.append(conn)
                else:
                    conn.close()
            return code, msg, raw
        except Exception:
            try:
                if conn:
                    conn.close()
            except Exception:
                pass
            conn = None
            if attempt == 1:
                raise


def _recognize_flash_auc(samples, timeout, c):
    import base64, io, wave
    pcm = (np.clip(np.asarray(samples, np.float32), -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm)
    body = json.dumps({
        "user": {"uid": "jarvis"},
        "audio": {"data": base64.b64encode(buf.getvalue()).decode("ascii")},
        "request": {
            "model_name": "bigmodel",
            "enable_itn": True,
            "enable_punc": True,
            "corpus": {"context": json.dumps({"hotwords": [{"word": w} for w in _words()]}, ensure_ascii=False)},
        },
    }, ensure_ascii=False).encode("utf-8")
    head = {
        "Content-Type": "application/json",
        "X-Api-Resource-Id": c.get("resource_id") or "volc.seedasr.auc",
        "X-Api-Request-Id": str(uuid.uuid4()),
    }
    if c.get("api_key"):
        head["x-api-key"] = c["api_key"]
    else:
        head["X-Api-App-Key"], head["X-Api-Access-Key"] = str(c.get("app_id", "")), c.get("access_token", "")
    code, msg, raw = _post_flash_keepalive(body, head, timeout)
    if code and code != "20000000":
        if code == "20000003":
            return ""
        raise RuntimeError(f"Volcengine Flash ASR {code}: {msg}")
    d = json.loads(raw or "{}")
    res = d.get("result") or {}
    if isinstance(res, list):
        res = res[0] if res else {}
    return (res.get("text") or "").strip()


def recognize(samples, timeout=6.0, url=URL):
    """Text of 16 kHz mono float samples. '' for silence. Raises on any failure."""
    c = _cfg()
    if c.get("mode") == "flash_auc":
        return _recognize_flash_auc(samples, timeout, c)
    try:
        return _recognize_sauc(samples, timeout, url, c)
    except Exception as sauc_err:
        # Automatic fallback to Flash File ASR 2.0 (volc.seedasr.auc) if streaming SAUC fails or exhausts quota
        try:
            fc = dict(c, resource_id="volc.seedasr.auc")
            return _recognize_flash_auc(samples, timeout, fc)
        except Exception:
            raise sauc_err


def _recognize_sauc(samples, timeout, url, c):
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect as ws_connect
    end = time.time() + timeout
    head = {"X-Api-Resource-Id": RESOURCE, "X-Api-Request-Id": str(uuid.uuid4()), "X-Api-Connect-Id": str(uuid.uuid4()), "X-Api-Sequence": "-1"}
    if c.get("api_key"):
        head["x-api-key"] = c["api_key"]
    else:
        head["X-Api-App-Key"], head["X-Api-Access-Key"] = str(c.get("app_id", "")), c.get("access_token", "")
    ask = {"user": {"uid": "jarvis"},
           "audio": {"format": "pcm", "codec": "raw", "rate": SR, "bits": 16, "channel": 1, "language": "zh-CN"},
           "request": {"model_name": "bigmodel", "enable_itn": True, "enable_punc": True, "enable_ddc": False,
                       "corpus": {"context": json.dumps({"hotwords": [{"word": w} for w in _words()]}, ensure_ascii=False)}}}
    pcm = (np.clip(np.asarray(samples, np.float32), -1.0, 1.0) * 32767).astype("<i2").tobytes()
    step, out = SR * 2 // 5, ""                                # 200 ms a packet
    with ws_connect(url, additional_headers=head, open_timeout=min(4.0, timeout), close_timeout=0.2, proxy=None, max_size=None) as ws:
        try:
            ws.send(_frame(1, 0, json.dumps(ask, ensure_ascii=False).encode(), True))
            for k in range(0, len(pcm), step):
                ws.send(_frame(2, 2 if k + step >= len(pcm) else 0, pcm[k:k + step]))
        except ConnectionClosed:
            pass                                               # refused half way: the reason is waiting to be read below
        while True:
            left = end - time.time()
            if left <= 0:
                raise TimeoutError("no final answer in time")
            last, d = _parse(ws.recv(timeout=left))
            r = d.get("result") or {}
            if isinstance(r, list):
                r = r[0] if r else {}
            out = (r.get("text") or "").strip() or out
            if last:
                return out


def text(samples):
    """Recognised text, or None when the cloud is off or failed (the caller then uses the local model)."""
    global _down_until
    if not on() or time.time() < _down_until or len(samples) < 0.25 * SR:
        return None
    t0 = time.time()
    try:
        out = recognize(samples)
        print(f"cloud asr {time.time() - t0:.2f}s: {out}", flush=True)
        return out
    except Exception as e:
        _down_until = time.time() + 30
        print(f"cloud asr failed, local for 30s: {type(e).__name__}: {str(e)[:160]}", flush=True)
        return None


def connect():
    import getpass
    print("\n=== 把豆包语音识别（火山引擎）接入 Jarvis ===\n")
    print("在火山引擎「豆包语音」控制台领取「豆包流式语音识别模型2.0」的试用后，把密钥粘贴在这里。\n"
          "新版控制台只有一个 API Key；旧版控制台是 APP ID 和 Access Token。\n")
    while True:
        key = getpass.getpass("API Key（输入时不会显示；用旧版控制台就直接回车）: ").strip()
        if key.lower().startswith("api-key-") or "*" in key or (key and len(key) < 20):
            print("\n✗ 这不是密钥：看起来是密钥的「名称」，或者是带星号的隐藏显示。\n"
                  "  请在 API Key 页面点密钥那一列旁边的「复制」图标（或先点小眼睛显示完整），再粘贴一次。\n")
            continue
        break
    if key:
        new = {"api_key": key}
    else:
        app = input("APP ID: ").strip()
        tok = getpass.getpass("Access Token（输入时不会显示）: ").strip()
        if not app or not tok:
            print("没有填完整，已退出。")
            return 1
        new = {"app_id": app, "access_token": tok}
    print("\n要不要把你飞书里见过的聊天名字也发给豆包？这样人名听得更准，但同事的名字会传到火山引擎。")
    new["names"] = input("要就输入 y 再回车，不要就直接回车: ").strip().lower() in ("y", "yes", "要", "是")
    config.update(volc_asr=new)
    print("\n正在用一句测试语音检查……")
    try:
        from scipy.signal import resample_poly
        from . import models
        a = models.tts().generate("今天下午三点提醒我开会。", sid=15, speed=1.0)
        x = resample_poly(np.asarray(a.samples, np.float32), SR, a.sample_rate).astype(np.float32)
        t0 = time.time()
        out = recognize(x, timeout=15)
        print(f"✓ 识别成功（{time.time() - t0:.1f} 秒）：{out}")
        print("\n完成。现在起，唤醒之后说的话就由豆包来识别。这个窗口可以关掉了。\n")
        return 0
    except Exception as e:
        if "401" in str(e):
            print("✗ 火山引擎说这个密钥不对。请重新复制完整的 API Key，再运行一次。")
            return 1
        print(f"✗ 没有成功：{e}\n  常见原因：密钥填错，或者还没有领取「豆包流式语音识别模型2.0」的试用（资源 {RESOURCE}）。\n"
              "  密钥已保存；Jarvis 识别失败时会自动用本地模型，不会影响使用。")
        return 1


if __name__ == "__main__":
    raise SystemExit(connect())
