"""The Jarvis window: the HUD in a native web view (WebKit on macOS, WebView2 on Windows).
The voice service runs as a child process only while this window is open."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from jarvis import paths  # noqa: E402

import webview  # noqa: E402

LOG = paths.DATA / "voice.log"


def start_service():
    paths.DATA.mkdir(parents=True, exist_ok=True)
    if LOG.exists() and LOG.stat().st_size > 5_000_000:      # keep the log small: start a fresh one
        LOG.replace(LOG.with_suffix(".log.old"))
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    if paths.IS_MAC and ".app/Contents/" in str(ROOT):
        env["JARVIS_APP_BUNDLE"] = str(ROOT).split(".app/Contents/")[0] + ".app"
    flags = subprocess.CREATE_NO_WINDOW if paths.IS_WIN else 0
    exe = sys.executable.replace("pythonw.exe", "python.exe")
    return subprocess.Popen([exe, "-m", "jarvis"], cwd=str(ROOT), env=env, stdout=open(LOG, "a", encoding="utf-8"),
                            stderr=subprocess.STDOUT, creationflags=flags)


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()


ORB_W, ORB_H = 720, 680


def feishu_banner(state, message):
    """One small, click-through AppKit panel. Always called on the main thread."""
    import AppKit as A
    import Quartz
    from PyObjCTools import AppHelper
    scr=(A.NSScreen.mainScreen() or A.NSScreen.screens()[0]).visibleFrame()
    width,height=min(314, scr.size.width-32),68
    rect=((scr.origin.x+scr.size.width-width-14,scr.origin.y+scr.size.height-height-12),(width,height))
    if "panel" not in state:
        panel=A.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            rect,A.NSWindowStyleMaskBorderless|A.NSWindowStyleMaskNonactivatingPanel,A.NSBackingStoreBuffered,False)
        panel.setReleasedWhenClosed_(False)
        panel.setHidesOnDeactivate_(False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(A.NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setIgnoresMouseEvents_(True)
        panel.setLevel_(A.NSStatusWindowLevel)
        panel.setCollectionBehavior_(A.NSWindowCollectionBehaviorCanJoinAllSpaces |
                                     A.NSWindowCollectionBehaviorStationary |
                                     A.NSWindowCollectionBehaviorFullScreenAuxiliary)
        view=panel.contentView()
        view.setWantsLayer_(True)
        layer=view.layer()
        layer.setCornerRadius_(15)
        layer.setBackgroundColor_(A.NSColor.colorWithCalibratedWhite_alpha_(0.11,0.96).CGColor())
        icon=A.NSImageView.alloc().initWithFrame_(((13,15),(38,38)))
        icon.setImage_(A.NSWorkspace.sharedWorkspace().iconForFile_("/Applications/Lark.app"))
        view.addSubview_(icon)
        for key,y in (("heading",35),("body",13)):
            label=A.NSTextField.labelWithString_("")
            label.setFrame_(((61,y),(width-76,20)))
            label.setFont_(A.NSFont.boldSystemFontOfSize_(13) if key=="heading" else A.NSFont.systemFontOfSize_(13))
            label.setTextColor_(A.NSColor.colorWithCalibratedWhite_alpha_(1,1 if key=="heading" else .82))
            label.setMaximumNumberOfLines_(1)
            label.cell().setLineBreakMode_(A.NSLineBreakByTruncatingTail)
            view.addSubview_(label)
            state[key]=label
        state["panel"]=panel
    panel=state["panel"]
    panel.setFrame_display_(rect,True)
    count=message.get("count",1)
    title="飞书 · "+str(message.get("sender","")) if count==1 else f"飞书 · {count} 个会话有新消息"
    body=str(message.get("preview","")) if count==1 else "打开飞书查看详情"
    state["heading"].setStringValue_(" ".join(title.split()))
    state["body"].setStringValue_(" ".join(body.split()))
    token=state["token"]=object()
    panel.orderFrontRegardless()
    def dismiss():
        if state["token"] is token:
            panel.orderOut_(None)
            state["heading"].setStringValue_("")
            state["body"].setStringValue_("")
    AppHelper.callLater(4.0,dismiss)


def orb_on_wake(main_win, orb_win, flash_win=None, stage_win=None):
    """Added locally: call Jarvis and only its particle core appears, floating over the desktop: no window, no frame,
    clicks pass through it. It fades away again once the conversation is over.
    Switch off with {"orb": false} in ~/.jarvis/config.json; {"orb_pos": "right"} puts it bottom right."""
    import asyncio
    import json
    import queue
    import threading
    import time
    from AppKit import NSApp, NSScreen, NSColor, NSAnimationContext
    from PyObjCTools import AppHelper
    st = {"ready": False, "on": False, "hide_at": 0.0}

    def note(s):
        try:
            with open(paths.DATA / "orb.log", "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + s + "\n")
        except Exception:
            pass

    def nswin(w):
        n = getattr(w, "native", None)
        if n is not None and hasattr(n, "orderOut_"):
            return n
        for x in NSApp.windows():
            if str(x.title()) == w.title:
                return x
        return None

    def setup():
        w = nswin(orb_win)
        if w is None:
            return
        w.setOpaque_(False); w.setBackgroundColor_(NSColor.clearColor()); w.setHasShadow_(False)
        w.setIgnoresMouseEvents_(True)
        w.setLevel_(25)                                   # status-window level: above ordinary windows
        w.setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 8))   # every Space, stays put, also over full-screen apps
        w.setAlphaValue_(0.0); w.orderOut_(None)
        st["ready"] = True
        note("orb ready")

    def cfg(key, default):
        try:
            from jarvis import config
            return config.get(key, default)
        except Exception:
            return default

    def show():
        if cfg("orb", True) is False:
            return
        w, m = nswin(orb_win), nswin(main_win)
        if w is None:
            return
        if not st["ready"]:
            setup()
        if NSApp.isActive() and m is not None and m.isVisible() and not m.isMiniaturized():
            note("full window is in front: orb not needed")
            return                                        # the full window is already in front of the user
        if NSApp.isHidden():                              # hidden with ⌘H: bring back the orb only
            if m is not None:
                m.orderOut_(None)
            NSApp.unhideWithoutActivation()
        if st["on"]:
            return
        scr = (NSScreen.mainScreen() or NSScreen.screens()[0]).visibleFrame()
        if cfg("orb_pos", "center") == "right":
            x, y = scr.origin.x + scr.size.width - ORB_W - 10, scr.origin.y + 10
        else:
            x, y = scr.origin.x + (scr.size.width - ORB_W) / 2, scr.origin.y + (scr.size.height - ORB_H) / 2
        w.setFrame_display_(((x, y), (ORB_W, ORB_H)), True)
        w.setAlphaValue_(0.0); w.orderFrontRegardless()
        NSAnimationContext.beginGrouping(); NSAnimationContext.currentContext().setDuration_(0.5)
        w.animator().setAlphaValue_(1.0); NSAnimationContext.endGrouping()
        st["on"] = True
        note("orb shown")
        def poke():                                       # off the main thread: evaluate_js waits for the page
            try:
                orb_win.evaluate_js("try{ if (SK.core && SK.core.msg) SK.core.msg({type:'orb_show'}); }catch(e){}")
            except Exception:
                pass
        threading.Thread(target=poke, daemon=True).start()

    def flash():
        """Added locally: the whole screen answers when Jarvis is called (hud/wake.html, about two seconds, clicks pass
        through). Off with {"wake_flash": false} in ~/.jarvis/config.json."""
        if flash_win is None or cfg("wake_flash", True) is False:
            return
        f = nswin(flash_win)
        if f is None:
            return
        if not st.get("flash_ready"):
            f.setOpaque_(False); f.setBackgroundColor_(NSColor.clearColor()); f.setHasShadow_(False)
            f.setIgnoresMouseEvents_(True); f.setLevel_(24)             # just under the orb
            f.setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 8))
            st["flash_ready"] = True
        scr = (NSScreen.mainScreen() or NSScreen.screens()[0]).frame()
        f.setFrame_display_(((scr.origin.x, scr.origin.y), (scr.size.width, scr.size.height)), True)
        f.setAlphaValue_(1.0); f.orderFrontRegardless()
        st["flash_n"] = n = st.get("flash_n", 0) + 1
        note("wake flash")
        def go():
            try:
                flash_win.evaluate_js("try{ play(); }catch(e){}")
            except Exception:
                pass
        threading.Thread(target=go, daemon=True).start()
        AppHelper.callLater(2.6, lambda: (f.orderOut_(None) if st.get("flash_n") == n else None))

    jobs = queue.Queue()                                  # messages for the stage page, in order, off the main thread

    def feed():
        while True:
            m = jobs.get()
            try:
                if m["type"] == "_orb":                   # the stage has its own subtitles: the core's are put away meanwhile
                    orb_win.evaluate_js("document.documentElement.classList.toggle('staged'," + ("true" if m["on"] else "false") + ")")
                    continue
                stage_win.evaluate_js("try{ stageMsg(" + json.dumps(m, ensure_ascii=False).replace("\u2028", " ").replace("\u2029", " ") + "); }catch(e){}")
            except Exception as e:
                note(f"stage js: {type(e).__name__}")

    def soften(w, radius=28):
        """Blur what shines through from the desktop, so that its words do not disturb the picture. Without it: only darker."""
        try:
            import ctypes
            q = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            q.CGSDefaultConnectionForThread.restype = ctypes.c_void_p
            q.CGSSetWindowBackgroundBlurRadius.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int]
            q.CGSSetWindowBackgroundBlurRadius(q.CGSDefaultConnectionForThread(), int(w.windowNumber()), radius)
        except Exception as e:
            note(f"soften: {type(e).__name__}")

    def stage_show():
        """Added locally: the whole screen becomes the stage while Jarvis talks something through (hud/stage.html)."""
        f = nswin(stage_win)
        if f is None:
            return
        f.setStyleMask_(0)                                # no window shape at all: no round corners, the menu bar is covered too
        f.setOpaque_(False); f.setBackgroundColor_(NSColor.clearColor())                # the desktop shines through, darkened
        f.setHasShadow_(False); f.setLevel_(26); f.setIgnoresMouseEvents_(False)        # above the orb; a double click closes it
        f.setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 8))
        soften(f)
        if not st.get("stage_up"):
            st["stage_up"] = True
            scr = (NSScreen.mainScreen() or NSScreen.screens()[0]).frame()
            f.setFrame_display_(((scr.origin.x, scr.origin.y), (scr.size.width, scr.size.height)), True)
            f.setAlphaValue_(0.0); note("stage up")
            if (cfg("stage", {}) or {}).get("sound", True):
                try:
                    subprocess.Popen(["afplay", "-v", "0.55", str(ROOT / "hud" / "media" / "stage-open.wav")])
                except OSError:
                    pass
        f.orderFrontRegardless()
        NSAnimationContext.beginGrouping(); NSAnimationContext.currentContext().setDuration_(0.45)
        f.animator().setAlphaValue_(1.0); NSAnimationContext.endGrouping()

    def orb_to(place):
        """The user's own core is the one on stage: in the middle for an opening, small in the corner beside a scene."""
        w = nswin(orb_win)
        if w is None or (st.get("orb_at") == place and st["on"]):
            return
        st["orb_at"] = place
        scr = (NSScreen.mainScreen() or NSScreen.screens()[0]).frame()
        if place == "corner":
            k = 0.52
            box = ((scr.origin.x + scr.size.width - ORB_W * k - 24, scr.origin.y + 96), (ORB_W * k, ORB_H * k))
        else:
            box = ((scr.origin.x + (scr.size.width - ORB_W) / 2, scr.origin.y + (scr.size.height - ORB_H) / 2 + 40), (ORB_W, ORB_H))
        st["on"] = True
        w.setLevel_(27)                                   # above the stage
        def fade(to, secs):
            NSAnimationContext.beginGrouping(); NSAnimationContext.currentContext().setDuration_(secs)
            w.animator().setAlphaValue_(to); NSAnimationContext.endGrouping()
        fade(0.0, 0.22)
        def put():
            if st.get("orb_at") == place and st.get("stage_up"):
                w.setFrame_display_(box, True); w.orderFrontRegardless(); fade(1.0, 0.45)
        AppHelper.callLater(0.25, put)

    def stage_hide():
        f = nswin(stage_win)
        if f is None or not st.get("stage_up"):
            return
        st["stage_up"] = False
        o = nswin(orb_win)
        if o is not None:
            o.setLevel_(25)                               # back to its usual place, if the conversation is still open
            st["on"] = False; o.setAlphaValue_(0.0); o.orderOut_(None)
            if st.get("last") in ("listening", "thinking", "speaking"):
                st["hide_at"] = time.time() + cfg("orb_linger", 90)
                AppHelper.callLater(0.6, lambda: (None if st.get("stage_up") else safe(show)))
        st["orb_at"] = ""
        jobs.put({"type": "stage_off"}); jobs.put({"type": "_orb", "on": False})
        NSAnimationContext.beginGrouping(); NSAnimationContext.currentContext().setDuration_(0.5)
        f.animator().setAlphaValue_(0.0); NSAnimationContext.endGrouping()
        AppHelper.callLater(0.6, lambda: (None if st.get("stage_up") else f.orderOut_(None)))
        note("stage down")

    def orb_mid():
        orb_to("middle")

    def orb_gone():                                       # the hand page has its own big sphere
        o = nswin(orb_win)
        if o is not None:
            st["on"] = False; st["orb_at"] = ""; o.setAlphaValue_(0.0); o.orderOut_(None)

    def orb_corner():
        orb_to("corner")

    def deck_front():
        """A demo with the user's own pages: the stage takes the keys, so arrows and a clicker turn the pages."""
        from AppKit import NSWorkspace, NSRunningApplication
        st["deck_back"] = NSWorkspace.sharedWorkspace().frontmostApplication()
        f, o = nswin(stage_win), nswin(orb_win)
        if o is not None:
            st["on"] = False; st["orb_at"] = ""; o.setAlphaValue_(0.0); o.orderOut_(None)
        if f is None:
            return
        main = nswin(main_win)
        if main is not None and not main.isVisible():
            main = None
        f.focus = True
        NSApp.activateIgnoringOtherApps_(True); f.makeKeyAndOrderFront_(None)
        try:
            f.makeFirstResponder_(f.contentView())
        except Exception:
            pass

    def deck_back():
        f, a = nswin(stage_win), st.pop("deck_back", None)
        if f is not None:
            f.focus = False
        stage_hide()
        if a is not None and a.processIdentifier() != os.getpid():
            a.activateWithOptions_(2)

    def stage_msg(m):
        t = m.get("type")
        if t == "deck":
            st["deck"] = True; st["stage_until"] = time.time() + 6 * 3600
            jobs.put(m); AppHelper.callAfter(safe, stage_show); AppHelper.callAfter(safe, deck_front)
            return
        if t == "deck_end":
            if st.get("deck"):
                st["deck"] = False; AppHelper.callAfter(safe, deck_back)
            return
        if t == "hand":
            if m.get("hands") and st.get("hand_page"):       # playing with the particles: it stays while a hand is there
                st["stage_until"] = max(st.get("stage_until", 0), time.time() + 40)
            return
        if st.get("deck"):
            if t == "deck_go" or t == "stage_go":
                jobs.put({"type": "deck_go", "i": m["i"]})
            return
        if t == "stage":
            st["stage_until"] = time.time() + 45          # nothing follows: leave by itself
            st["kinds"] = [s.get("kind") for s in m.get("scenes") or []]; st["placed"] = False
            st["hand_page"] = "hand" in st["kinds"]
            jobs.put({"type": "_orb", "on": True})
            m = {**m, "dim": (cfg("stage", {}) or {}).get("dim", 0.95)}                   # how dark the desktop gets: 0 clear, 1 black
            jobs.put(m); AppHelper.callAfter(safe, stage_show); AppHelper.callAfter(safe, orb_gone if st["hand_page"] else orb_mid)
        elif t == "stage_place":                          # a real place is being projected: the core moves aside
            st["stage_until"] = time.time() + 45
            st["placed"] = True
            jobs.put(m); AppHelper.callAfter(safe, orb_corner)
        elif t == "stage_add":
            st["stage_until"] = time.time() + 45
            st.setdefault("kinds", []).append((m.get("scene") or {}).get("kind")); jobs.put(m)
        elif t == "stage_go":
            st["stage_until"] = time.time() + 60
            jobs.put(m)
            if st.get("hand_page"):
                return
            k = st.get("kinds") or []
            AppHelper.callAfter(safe, orb_mid if not st.get("placed") and m["i"] < len(k) and k[m["i"]] == "core" else orb_corner)
        elif t == "stage_end":
            st["stage_until"] = time.time() + (0.1 if m.get("cut") else 45 if st.get("hand_page") else cfg("stage_linger", 9))
            jobs.put(m)
        elif (t == "dismiss" or t == "you" and not st.get("hand_page")) and st.get("stage_up"):      # the next request: the desktop comes back unless it has a stage too
            st["stage_until"] = time.time() + (0.1 if t == "dismiss" else 1.2)

    def hide():
        w = nswin(orb_win)
        if w is None or not st["on"] or st.get("stage_up"):
            return
        st["on"] = False
        NSAnimationContext.beginGrouping(); NSAnimationContext.currentContext().setDuration_(0.35)
        w.animator().setAlphaValue_(0.0); NSAnimationContext.endGrouping()
        AppHelper.callLater(0.45, lambda: (None if st["on"] else w.orderOut_(None)))
        note("orb hidden")

    def safe(fn):
        try:
            fn()
        except Exception as e:
            note(f"{fn.__name__}: {type(e).__name__}: {e}")

    passive_banner={}
    def on_msg(m):
        t = m.get("type")
        if t=="feishu_banner":
            AppHelper.callAfter(safe,lambda: feishu_banner(passive_banner,m))
            return
        if stage_win is not None:
            stage_msg(m)
        if st.get("deck") and t not in ("dismiss", "enroll"):
            return
        if t in ("wake", "timeout", "state", "dismiss"):
            note(f"msg {t} {m.get('state', '')}")
        s = m.get("state") if t == "state" else ""
        if s or t in ("timeout", "dismiss"):
            st["last"] = s or "idle"
        if t == "enroll":                                 # reading the voiceprint lines: stay until it is over
            st["enrolling"] = not (m.get("done") or m.get("error") or m.get("cancelled"))
            st["hide_at"] = 0.0 if st["enrolling"] else time.time() + 3.0
            if st["enrolling"]:
                AppHelper.callAfter(safe, show)
            return
        if st.get("enrolling") and t != "dismiss":
            return
        if t == "wake" or s in ("listening", "thinking", "speaking"):
            # stays while Jarvis listens, thinks or speaks. It leaves when the service says the conversation is over
            # (timeout / idle / dismiss); the long linger is only a safety net in case that message is lost.
            st["hide_at"] = time.time() + cfg("orb_linger", 90) if (t == "wake" or s == "listening") else 0.0
            if t == "wake" and m.get("keyword") != "alone" and not st["on"]:      # called from standby, not Jarvis speaking up by itself
                AppHelper.callAfter(safe, flash)
            AppHelper.callAfter(safe, show)
        elif t == "dismiss":                              # "不需要你了": gone at once
            st["hide_at"] = 0.0
            AppHelper.callAfter(safe, hide)
        elif t == "timeout" or s == "idle":
            st["hide_at"] = time.time() + (0.2 if t == "timeout" else 1.0)

    async def listen():
        import websockets
        port = int(os.environ.get("JARVIS_VOICE_PORT", 8765))
        while True:
            try:
                async with websockets.connect(f"ws://127.0.0.1:{port}", max_size=None) as ws:
                    cam, cam_at = False, 0.0
                    while True:
                        try:
                            raw = await asyncio.wait_for(ws.recv(), 0.5)
                            if '"level"' not in raw[:20]:
                                on_msg(json.loads(raw))
                        except asyncio.TimeoutError:
                            pass
                        up = bool(st.get("stage_up"))      # the camera may look for hands only while the stage is really up
                        if up != cam or (up and time.time() - cam_at > 4):
                            cam, cam_at = up, time.time()
                            await ws.send(json.dumps({"type": "camera", "stage": True, "on": up}))
                        if st["hide_at"] and time.time() > st["hide_at"]:
                            st["hide_at"] = 0.0
                            AppHelper.callAfter(safe, hide)
                        if st.get("stage_up") and time.time() > st.get("stage_until", 0):
                            AppHelper.callAfter(safe, stage_hide)
            except Exception as e:
                if not isinstance(e, ConnectionRefusedError):
                    note(f"listen: {type(e).__name__}: {e}")
            await asyncio.sleep(2)

    def park():                                           # the flash window waits out of sight until it is needed
        f = nswin(flash_win) if flash_win is not None else None
        if f is not None:
            f.setOpaque_(False); f.setBackgroundColor_(NSColor.clearColor()); f.setHasShadow_(False)
            f.setIgnoresMouseEvents_(True); f.setAlphaValue_(0.0); f.orderOut_(None)
        s = nswin(stage_win) if stage_win is not None else None
        if s is not None:
            s.setOpaque_(False); s.setBackgroundColor_(NSColor.clearColor()); s.setHasShadow_(False); s.setAlphaValue_(0.0); s.orderOut_(None)

    def boot():
        time.sleep(2.5)
        AppHelper.callAfter(safe, setup)
        AppHelper.callAfter(safe, park)
        asyncio.run(listen())

    threading.Thread(target=boot, daemon=True).start()
    if stage_win is not None:
        threading.Thread(target=feed, daemon=True).start()


def main():
    svc = start_service()
    try:
        win = webview.create_window("Jarvis", str(ROOT / "hud" / "index.html"), width=1440, height=900,
                                    min_size=(1100, 700), background_color="#000000")
        if paths.IS_MAC:
            try:
                orb = webview.create_window("Jarvis Orb", str(ROOT / "hud" / "orb.html"), width=ORB_W, height=ORB_H,
                                            frameless=True, transparent=True, on_top=True, resizable=False, shadow=False,
                                            focus=False, easy_drag=False)
                win.events.closed += lambda *a: orb.destroy()      # closing the main window still quits Jarvis
                flash = None
                try:
                    flash = webview.create_window("Jarvis Wake", str(ROOT / "hud" / "wake.html"), width=400, height=300,
                                                  frameless=True, transparent=True, on_top=True, resizable=False, shadow=False,
                                                  focus=False, easy_drag=False)
                    win.events.closed += lambda *a: flash.destroy()
                except Exception as e:
                    print(f"wake flash: {e}", flush=True)
                stage = None
                try:
                    stage = webview.create_window("Jarvis Stage", str(ROOT / "hud" / "stage.html"), width=640, height=400,
                                                  frameless=True, transparent=True, on_top=True, resizable=False, shadow=False,
                                                  focus=False, easy_drag=False)
                    win.events.closed += lambda *a: stage.destroy()
                except Exception as e:
                    print(f"stage: {e}", flush=True)
                orb_on_wake(win, orb, flash, stage)
            except Exception as e:
                print(f"orb: {e}", flush=True)
        # private_mode: no disk cache, so an updated HUD shows on the next launch
        webview.start(http_server=True, private_mode=True)
    finally:
        stop(svc)


if __name__ == "__main__":
    main()
