"""Voice state machine: always standing by, wake on "嗨，贾维斯", barge-in while speaking.

Feed 16 kHz mono float32 audio in any chunk size with feed(). The engine never keeps
audio or text from speech that did not start with the wake phrase.

Events (on_event(name, data)):
  wake      KWS heard the wake phrase; UI should light up right away
  ack       woke with no command yet ("嗨，贾维斯" alone); say "我在" and wait
  command   {'text': ...} the words after the wake phrase; run it
  rejected  KWS fired but ASR found no wake phrase (TV, similar words)
  barge_in  user started talking over Jarvis; stop TTS now
  stop      the barge-in was just "停/别说了"; stay quiet
  timeout   woke but nothing followed
"""
import os, re
import time
import numpy as np
from . import models
from .wake import split_wake, greet_wake, compact

WAKE_REMNANT = re.compile(r"^(?:[嗨嘿海开哎诶]?[艾爱埃哀蔼哎唉][拉啦辣喇娜纳呐]|(?:aila|ella)\b)[，,。.!\s]*", re.I)
NAME_LIKE = re.compile(r"(?:jar|jer|ja|tra|dja|cha|har|gar)\s?v[aei]?[sz]\b", re.I)
# added locally: sentences that stop on a word that needs something after it ("你打开飞书然后给我 …", "给他发一句消息 …")
UNFINISHED2 = re.compile(r"(?:给(?:我|他|她|你)?|[跟向让叫请]|[跟和对给](?:他|她|我).{0,2}[说讲]|打开|发(?:一句|一条|条|个|一个)?(?:消息|信息|飞书|微信)|告诉(?:他|她)?|帮我(?:给|发|写|找|查|看|打开).{0,3}|并且|还要|再)$")
UNFINISHED = re.compile(r"(?:的是|但是|可是|就是|然后|因为|所以|如果|还有|而且|比如说?|我说|我想|我希望|我想让你|我想问|帮我|帮我把|帮我看看|能不能|你能不能|我需要|我的意思|是这样|关于|比如说就是|我觉得|我感觉|我的意思是|就是说|的时候|的话|或者|以及|那个|把|让)$")
FILLER = re.compile(r"^(?:[嗯啊哦呃额唉哎嗷噢 ]{1,3}|(?:um+|uh+|hmm+|mm+|ah+|oh)(?:[ ,]+(?:um+|uh+|hmm+|mm+|ah+|oh))*)[。.!！?？]*$", re.I)
STOP_WORDS = re.compile(r"^(?:停|停一下|停下|别说了|不用说了|闭嘴|好了|可以了|行了|算了|(?:okay|ok|alright)?[ ,]*(?:stop|wait|hold on|enough|that's enough|never mind|nevermind|cancel|shut up|be quiet|quiet|thanks|thank you|got it|okay|ok)(?:[ ,]+(?:jarvis|please|now|thanks|that's fine|it))*)[。.!！?？]*$", re.I)


class VoiceEngine:
    def __init__(self, on_event, *, follow_window=8.0, barge_ms=350, echo_ratio=0.6,
                 asr_fallback=True, max_segment=15.0, wake_trust=0.6, vad_tail=0.45, preroll=0.6, pad=0.25, wake=None, vad=None, asr=None):
        self.emit = on_event
        self.follow_window = follow_window
        self.barge_ms = barge_ms
        self.echo_ratio = echo_ratio
        self.asr_fallback = asr_fallback
        self.max_segment = max_segment
        self.preroll = preroll
        self.pad = pad
        self.wake = wake or models.wake()
        self.vad = vad or models.vad()
        self.asr = asr or models.Transcriber()
        self.state = "standby"      # standby | awake | thinking | speaking
        self.n = 0                  # samples consumed
        self.buf = np.zeros(0, np.float32)
        self.woke_at = None         # time KWS fired
        self.wait_until = None      # awake: deadline for the follow-up command
        self.follow = False         # next segment is a command without wake phrase
        self.speech_run = 0.0       # seconds of continuous speech while speaking
        self.ref_rms = 0.0          # playback level reported by the player
        self.cut_from = None
        self.kw_strong = False
        self.wake_peak = 0.0
        self.vad_tail = vad_tail       # = the VAD's min_silence
        if vad is None:
            try:
                from . import config as _c; self.vad_tail = float(_c.get("vad_silence", 0.38))
            except Exception:
                self.vad_tail = 0.38
        self.wake_trust = wake_trust   # acoustic score that wakes even if the transcript missed "Jarvis"
        self.verify_at = None
        self.held_audio = None
        self.wake_audio = None
        self.held = ""
        self.held_until = 0.0
        self.held_guest = False
        self.vp_cmd, self.vp_owner_at = None, -1e9
        self.last_cmd_text, self.last_cmd_at = "", -1e9
        self.busy_since = 0.0
        self.barged = False
        self.said = ""              # what Jarvis just said, to drop its own echo
        self.drop_before = None
        self.pending_ack = False    # wake confirmed while the user was still talking
        self.ring = np.zeros(int(30 * models.SR), np.float32)   # last 30 s, for onset padding
        self.log = []
        self.voice = None           # voiceprint.Voiceprint, set by the service: only the user's voice counts

    # -- app hooks -------------------------------------------------------
    def now(self):
        return self.n / models.SR

    def set_thinking(self):
        self._cancel_pending()
        self.state, self.follow = "thinking", False
        self.wait_until = self.verify_at = self.woke_at = None
        self.speech_run = 0.0
        self.busy_since = self.now()

    def _cancel_pending(self):
        self.held, self.held_until, self.held_guest = "", 0.0, False
        self.held_audio = self.wake_audio = None
        self.pending_ack = False

    def cancel_reply(self):
        self._cancel_pending()
        if self.state in ("thinking", "speaking"):
            self.state = "speaking"
            self.set_speaking(False)

    def set_speaking(self, on: bool, said: str = ""):
        """Jarvis started (on) or finished (off) talking. When it finishes on its own, the
        conversation stays open: the next thing the user says is heard without the wake word."""
        if on:
            self.last_cmd_text = ""            # once Jarvis actually starts speaking, previous command is answered
            if self.state in ("standby", "awake", "thinking"):
                self._cancel_pending()
                self.verify_at = None
                self.state = "speaking"
                self.follow = False         # let the user's voice barge in
                self.wait_until = None
                self.speech_run = 0.0
                self.busy_since = self.now()
        elif self.state == "speaking":
            t = self.now()
            self.woke_at = self.verify_at = None
            self.cut_from = None
            self.drop_before = t            # segments that ended while it talked were its own voice
            self.said = said
            if getattr(self, "last_was_guest", False):
                # After answering a guest, close open-mic follow-up immediately so room chatter isn't answered!
                self.last_was_guest = False
                self.state, self.follow, self.barged = "standby", False, False
                self.wait_until = None
            else:
                self.state, self.follow, self.barged = "awake", True, False
                self.wait_until = t + self.follow_window

    def set_playback_level(self, rms: float):
        self.ref_rms = rms

    # -- audio -----------------------------------------------------------
    def feed(self, chunk):
        chunk = np.asarray(chunk, dtype=np.float32)
        self.buf = np.concatenate([self.buf, chunk])
        while len(self.buf) >= 512:
            frame, self.buf = self.buf[:512], self.buf[512:]
            self._frame(frame)

    def _frame(self, frame):
        self.ring = np.roll(self.ring, -len(frame)); self.ring[-len(frame):] = frame
        self.n += len(frame)
        t = self.now()
        # 1) fast acoustic wake check
        hit = self.wake.process(frame)
        # 2) voice activity
        self.vad.accept_waveform(frame)
        speaking_now = self.vad.is_speech_detected()
        rms = float(np.sqrt(np.mean(frame ** 2)) + 1e-9)

        if hit:
            self._on_kws(hit, t)

        if self.state in ("speaking", "thinking") and not self.follow:
            loud = rms > self.echo_ratio * self.ref_rms + 0.004
            self.speech_run = self.speech_run + len(frame) / models.SR if (speaking_now and loud) else 0.0
            if self.speech_run * 1000 >= self.barge_ms:
                # added locally: with a voiceprint, only the user's own voice may cut Jarvis off. Jarvis's own voice
                # leaking into the microphone, a cough or the TV kept ending the conversation after a second.
                mine = True
                if self.voice is not None and self.voice.ready():
                    mine = None
                    if self.speech_run >= 0.85 and t >= getattr(self, "barge_check_at", 0.0):
                        # checked as early as a voiceprint can tell (0.8 s of speech), then again every 0.15 s while
                        # the sound goes on, so the user cuts in quickly; any other sound never does
                        self.barge_check_at = t + 0.15
                        try:
                            mine = self.voice.verify(self._span(t - self.speech_run - 0.1, t), "barge-in")
                        except Exception:
                            mine = None
                        if mine is False and self.speech_run > 2.5:
                            self.speech_run = 0.0          # a long sound that is not the user: start counting again
                if mine is True:
                    self._barge(t, "voice")

        while not self.vad.empty():
            seg = self.vad.front
            core = np.asarray(seg.samples, dtype=np.float32)
            self.vad.pop()
            # Use the VAD's own samples and place them in time from "now": a segment is emitted
            # once min_silence of quiet follows it. (seg.start is not reliable across sherpa versions.)
            end = t - self.vad_tail
            start = end - len(core) / models.SR
            pre = self._span(max(0.0, start - self.pad), start)   # silero tends to clip the first syllable
            if os.environ.get("JARVIS_DEBUG_HEARD", "1") == "1":
                print(f"vad seg {len(core) / models.SR:.2f}s (vad start {seg.start / models.SR:.2f}, est {start:.2f})", flush=True)
            self._on_segment(np.concatenate([pre, core]), start - len(pre) / models.SR, t)

        if self.state == "awake" and self.verify_at is not None:
            self.wake_peak = max(self.wake_peak, getattr(self.wake, "score", 0.0))
            if t >= self.verify_at:
                self._verify(t)

        if self.held and self.state == "awake":
            if speaking_now:
                self.held_until = max(self.held_until, t + 0.35)
            elif t >= self.held_until:
                self._flush_held()
        if self.state == "awake" and self.wait_until and t > self.wait_until and not speaking_now and not self.held:
            self._event("timeout", {})
            self._reset()

    # -- transitions -----------------------------------------------------
    def _event(self, name, data):
        self.log.append((round(self.now(), 2), name, data))
        if len(self.log) > 256:
            del self.log[:64]
        self.emit(name, data)

    def _reset(self):
        self.state = "standby"
        self.woke_at = self.wait_until = self.cut_from = self.verify_at = None
        self.follow = self.barged = self.pending_ack = False
        self.said = ""
        self._cancel_pending()
        if getattr(self.voice,"recheck",None):self.voice.recheck.clear()
        self.vp_cmd, self.vp_owner_at = None, -1e9
        self.speech_run = 0.0
        self.drop_before = None

    def _on_kws(self, keyword, t):
        if self.state in ("speaking", "thinking"):
            self._barge(t, "wake")
            return
        if self.state == "standby":
            self.state = "awake"
            self.woke_at = t
            self.kw_strong = keyword.startswith(("嗨", "嘿", "hey", "艾拉"))
            self.wake_peak = max(getattr(self.wake, "score", 0.0), 0.88 if "艾拉" in keyword else 0.0)
            self.wait_until = None
            self._event("wake", {"keyword": keyword})
            # Snappy 0.10 s settle window instead of 0.25 s so "艾拉" replies almost immediately
            self.verify_at = t + 0.10
            self._cancel_pending()

    def _verify(self, t):
        self.verify_at = None
        a = max(0.0, self.woke_at - 2.0)
        text = self._text(self._span(a, t))
        woke, _ = split_wake(text, trusted=True)
        # the acoustic detector already fired, so near-misses of the name count too ("Hi, Travis")
        woke = woke or bool(NAME_LIKE.search(text)) or greet_wake(text)[0]   # claude-greet-wake
        ok = woke or self.kw_strong or self.wake_peak >= self.wake_trust
        print(f"wake check: score {self.wake_peak:.2f}, heard {text!r} -> {'yes' if ok else 'no'}", flush=True)
        if ok and self._vp(self._span(max(0.0, self.woke_at - 1.6), t), "wake") is False:
            self._not_you("wake")
            ok = False
        if not ok:
            self._event("rejected", {"heard": "(discarded)"})
            self._reset()
            return
        # answer right away; whatever is said next (or is still being said) is the command
        self.follow, self.barged, self.cut_from = True, False, None
        self.wait_until = t + self.follow_window
        held, self.wake_audio = self.wake_audio, None
        if held:
            self.pending_ack = True
            self._on_segment(held[0], held[1], t)
            return   # "Hey Jarvis, turn on the light" in one breath
        if self.state == "awake" and not self.held:
            if self.vad.is_speech_detected():
                self.pending_ack = True     # still talking: maybe the request follows in the same breath
            else:
                self._event("ack", {})

    def _barge(self, t, why):
        was_thinking = (self.state == "thinking")
        self.state = "awake"
        self.follow = True              # the words being spoken are the new command
        self.wait_until = t + self.follow_window
        self.cut_from = t - self.speech_run - self.preroll   # drop any echo before the user spoke
        self.barged = True
        self.speech_run = 0.0
        # If the user paused briefly to breathe and kept talking while we were still thinking (before speaking),
        # preserve the first half of their sentence so it merges seamlessly with the continuation!
        if was_thinking and self.last_cmd_text and (t - getattr(self, "last_cmd_at", -1e9) <= 4.5):
            self.held = self.last_cmd_text
            self.held_guest = False
            self.last_cmd_text = ""
        self._event("barge_in", {"by": why})

    def _span(self, start, end):
        a = int((self.now() - start) * models.SR)
        b = int((self.now() - end) * models.SR)
        a = min(a, len(self.ring))
        return self.ring[len(self.ring) - a: len(self.ring) - b if b > 0 else None].copy()

    def _text(self, samples, mixed=False):
        return self.asr.text(samples, mixed=mixed) if mixed else self.asr.text(samples)

    def _text_cmd(self, samples):
        """Added locally: what the user says once Jarvis has been called goes to the cloud recogniser when one is
        set up (jarvis.cloud_asr); otherwise, or when it fails, the local model as before."""
        try:
            from . import cloud_asr
            out = cloud_asr.text(samples)
            if out is not None:
                return out
        except Exception as e:
            print(f"cloud asr: {type(e).__name__}: {e}", flush=True)
        return self._text(samples, mixed=True)

    def _vp(self, samples, why):
        """Is this the user's voice? True / False / None (no voiceprint, or too short to tell)."""
        if self.voice is None or not self.voice.ready():
            return None
        try:
            r = self.voice.verify(samples[: int(6.0 * models.SR)], why)
        except Exception as ex:
            print(f"voiceprint failed: {ex}", flush=True)
            return None
        from . import config
        if not config.get("guest_chat", True):
            return r
        # added locally: other voices are not ignored, they are guests: Jarvis talks with them but does nothing for
        # them. So nothing is rejected here; the verdict of the latest command is kept for _command.
        if "wake" in why:
            if r is True or getattr(self.voice, "chat_match", False):
                self.vp_owner_at = self.now()
                r = True
        if "command" in why:
            # Accept secondary voice_check match OR a slight near-miss right after owner was verified (continuous speech)
            recent_owner = (self.now() - getattr(self, "vp_owner_at", -1e9)) <= 30.0
            if r is not True and (getattr(self.voice, "chat_match", False) or (recent_owner and getattr(self.voice, "near_miss", False))):
                r = True
            self.vp_cmd = r
            if r is True:
                self.vp_owner_at = self.now()
            # Do NOT wipe vp_owner_at to -1e9 on a single dipped short phrase during an active owner turn
        return None if r is False else r

    def _flush_held(self):
        cmd, guest = self.held, self.held_guest
        self._cancel_pending()
        if not cmd:
            return
        if not guest:
            self.last_cmd_text = cmd
            self.last_cmd_at = self.now()
        self.follow = self.barged = False
        self.woke_at = self.wait_until = self.cut_from = None
        self.state = "thinking"
        self.busy_since = self.now()
        self.last_was_guest = bool(guest)
        self._event("command", {"text": cmd, "guest": guest})

    def _guest(self):
        """Is the command being delivered from someone other than the user?
        Strict rule: only explicit voiceprint match (r is True) is owner, except <0.8s confirm words within 8s of owner."""
        if self.voice is None or not self.voice.ready():
            return False
        from . import config
        if not config.get("guest_chat", True):
            return False
        r, self.vp_cmd = getattr(self, "vp_cmd", None), None
        if r is None:
            return self.now() - getattr(self, "vp_owner_at", -1e9) > 8
        return r is not True

    def _not_you(self, why):
        print(f"ignored (not your voice): {why}", flush=True)
        self.emit("not_you", {"why": why})

    def _on_segment(self, samples, start, t):
        dur = len(samples) / models.SR
        end = start + dur
        if self.voice is not None and self.voice.enrolling and self.state not in ("speaking", "thinking"):
            r = self.voice.add(samples)                 # enrolment: every line read goes to the voiceprint
            self._event("enroll", r)
            if r.get("done") or r.get("error"):
                self._reset()
            return
        if os.environ.get("JARVIS_DEBUG_HEARD", "1") == "1":
            print(f"segment {dur:.1f}s while {self.state}", flush=True)
        if self.state == "standby":
            # speech that never contained the wake phrase is dropped unheard,
            # unless the cheap acoustic check missed and the local text check catches it
            if not self.asr_fallback or dur > self.max_segment:
                return
            # the wake phrase has to open the utterance, so the first few seconds are enough to check
            heard = self._text(samples[: int(3.0 * models.SR)])
            woke, cmd = split_wake(heard)
            if woke and dur > 3.0:
                # Decode the whole local segment only after hearing the wake word.
                full = self._text(samples, mixed=True)
                woke, cmd = split_wake(full)
            if os.environ.get("JARVIS_DEBUG_HEARD", "1") == "1":
                # the words of people talking nearby are not kept; only a very short utterance that did not wake is
                # (it is most likely a missed call of the name, and the only way to see what the recogniser made of it)
                print("heard (standby):", len(heard), "chars", repr(heard) if (not woke and len(compact(heard)) <= 5) else "", flush=True)
                self.emit("heard", {"text": heard})
            if not woke:
                return
            if self._vp(samples, "wake+command (heard)" if cmd else "wake (heard)") is False:
                self._not_you("wake (heard)")
                return
            self.state, self.woke_at = "awake", start
            self._event("wake", {"keyword": "asr"})
            self._deliver(cmd, t)
            return

        if self.state == "awake" and self.verify_at is not None:
            self.wake_audio = (samples, start)          # may hold the command said in the same breath
            return

        if self.state == "awake":
            if self.follow:
                if self.drop_before is not None and end < self.drop_before:
                    return
                if self.cut_from is not None:
                    if end < self.cut_from:
                        return
                    samples = samples[max(0, int((self.cut_from - start) * models.SR)):]
                    start = max(start, self.cut_from)
                    self.cut_from = None
                holds_wake = self.woke_at is not None and start < self.woke_at and end >= self.woke_at - 0.35
                if holds_wake:
                    # the wake phrase is inside this segment: cut earlier TV/chatter, take what follows it
                    off = int(max(0.0, self.woke_at - 1.8 - start) * models.SR)
                    samples, start = samples[off:], start + off / models.SR
                if not holds_wake and self.woke_at is not None and end < self.woke_at - 0.35:
                    return
                if self._vp(samples, "command") is False:
                    self._not_you("command")
                    return
                if not holds_wake and self.vp_cmd is not True:
                    # Within 25s of a verified owner utterance, short follow-up segments (<1.6s) that were too brief
                    # or slightly dipped in embedding score are allowed to continue naturally.
                    recent_owner = (self.now() - getattr(self, "vp_owner_at", -1e9)) <= 25.0
                    allow_short_owner = recent_owner and (self.vp_cmd is None or dur <= 1.6)
                    if not allow_short_owner:
                        # Still check if they actually called the wake word in this segment!
                        heard_try = self._text(samples[: int(3.5 * models.SR)])
                        w_try, _ = split_wake(heard_try)
                        if not w_try:
                            self.vp_cmd = None
                            print("ignored (not owner voice & no wake word 艾拉)", flush=True)
                            return
                        self.vp_cmd = True
                        self.vp_owner_at = self.now()
                    else:
                        self.vp_cmd = True
                # Fast local check for bare wake calls ("艾拉" alone): skip ~0.8s cloud round-trip so "我在。" plays instantly
                if holds_wake and dur <= 1.55 and (end - self.woke_at) <= 0.35:
                    local_txt = self._text(samples)
                    lw, la = split_wake(local_txt, trusted=True)
                    lrem = WAKE_REMNANT.sub("", la if lw else local_txt).strip(" ,.!?，。！？")
                    if not lrem or (not lw and len(compact(local_txt)) <= 3):
                        text = "艾拉"
                    else:
                        text = self._text_cmd(samples[: int(self.max_segment * models.SR)])
                else:
                    text = self._text_cmd(samples[: int(self.max_segment * models.SR)])
                woke_in, after = split_wake(text, trusted=holds_wake)
                # "Hey Jarvis." alone leaves nothing after the wake word: that is not a command
                cmd = WAKE_REMNANT.sub("", after if woke_in else text).strip(" ,.!?，。！？")
                if holds_wake and not woke_in and re.match(r"^[A-Za-z\s'.-]{2,}", cmd) and re.search(r"[\u4e00-\u9fff]", cmd):
                    # Chinese after an English wake word ("嘿E JARIS 把台灯打开"): transcribe only what
                    # came after the detector fired, so the garbled wake is not part of the request
                    rest = samples[int(max(0.0, self.woke_at - start) * models.SR):]
                    again = self._text_cmd(rest) if len(rest) > 0.4 * models.SR else ""
                    if re.search(r"[\u4e00-\u9fff]", again):
                        cmd = WAKE_REMNANT.sub("", split_wake(again, trusted=True)[1] or again).strip(" ,.!?，。！？")
                if holds_wake and not woke_in and dur < 1.8 and cmd.isascii() and len(cmd.split()) <= 3:
                    cmd = ""        # just the wake phrase, misheard ("Hey Joeis", "Friend Travis")
                if holds_wake:
                    self.woke_at = None
                if not cmd:
                    if self.pending_ack or (woke_in and not holds_wake):
                        self.pending_ack = False
                        self._event("ack", {})
                    return
                if not holds_wake and not self.barged and self._is_echo(cmd):
                    print("ignored (own echo):", cmd, flush=True)
                    return
                if FILLER.fullmatch(cmd):
                    self.barged = False
                    return
                if STOP_WORDS.fullmatch(cmd) or re.fullmatch(r"(请|先)?(暂停|停一停|别说|停一下|等一下|打住)(吧|了)?",cmd):
                    self._cancel_pending()
                    # added locally: "停" quiets Jarvis but does not end the conversation. It stays, listening, until
                    # a long silence or "退下". A bare "嗯" does not restart the silence clock.
                    self._event("stop", {"text": cmd})
                    self.state, self.follow, self.barged, self.pending_ack = "awake", True, False, False
                    self.woke_at = self.cut_from = None
                    self.wait_until = t + self.follow_window
                    return
                self._command(cmd, audio=None if holds_wake else samples)
                return
            # only the segment that actually contains the wake phrase counts
            if self.woke_at is not None and start <= self.woke_at + 0.3 and end >= self.woke_at - 0.2:
                # start shortly before the wake phrase so earlier TV/chatter in the same stretch is cut off
                off = int(max(0.0, self.woke_at - 1.8 - start) * models.SR)
                samples, start = samples[off:], start + off / models.SR
                if self._vp(samples, "wake+command") is False:
                    self._not_you("wake+command")
                    self._event("rejected", {"heard": "(not your voice)"})
                    self._reset()
                    return
                text = self._text_cmd(samples[: int(self.max_segment * models.SR)])
                woke, cmd = split_wake(text, trusted=self.kw_strong)
                if not woke and self.kw_strong:
                    # KWS heard the full "嗨贾维斯"; trust it and transcribe only what came after
                    rest = samples[int(max(0.0, self.woke_at - start) * models.SR):]
                    cmd = self._text_cmd(rest) if len(rest) > 0.3 * models.SR else ""
                    woke = True
                if not woke:
                    print("heard (wake rejected):", text, flush=True)
                    if os.environ.get("JARVIS_DEBUG_HEARD", "1") == "1":
                        self.emit("heard", {"text": text})
                    self._event("rejected", {"heard": "(discarded)", "dbg": (round(start,2), round(end,2), self.woke_at, text) if __import__("os").environ.get("JV_DEBUG") else None})
                    self._reset()
                    return
                self._deliver(cmd, t)

        if self.state in ("speaking", "thinking") and not self.follow and dur >= 0.35 and start >= self.busy_since:
            # short words like "停" can finish before the live check fires; catch them here
            if float(np.sqrt(np.mean(samples ** 2))) > max(0.012, 1.5 * self.echo_ratio * self.ref_rms):
                # A finished sound may be room noise or "嗯". Do not silence
                # the reply until there is speech worth interrupting for.
                check = self._text(samples, mixed=True).strip(" ,.!?，。！？")
                if not check or FILLER.fullmatch(check):
                    return
                if self.voice is not None and self.voice.ready() and not STOP_WORDS.fullmatch(check):
                    try:
                        match = self.voice.verify(samples, "barge-in")
                    except Exception:
                        return
                    if match is False or (match is None and t - self.vp_owner_at > self.follow_window):
                        return
                self._barge(t, "voice")
                self.cut_from = None
                self._on_segment(samples, start, t)
        # other segments while thinking/speaking are echo or noise: ignore

    def _is_echo(self, cmd):
        """The open mic after a reply can pick up the end of Jarvis's own sentence (late echo)."""
        if not self.said:
            return False
        w = re.findall(r"[a-z']+", cmd.lower())
        said = set(re.findall(r"[a-z']+", self.said.lower()))
        return bool(w) and sum(x in said for x in w) >= 0.7 * len(w)

    def _deliver(self, cmd, t):
        if cmd:
            self._command(cmd)
        else:
            self.follow = True
            self.barged = False
            self.wait_until = t + self.follow_window
            self._event("ack", {})

    def _command(self, cmd, final=False, audio=None):
        cmd = cmd.strip(" ，,。.")
        if not cmd:
            return
        guest = self._guest()
        if self.held and guest != self.held_guest:
            # Do not mix two different speakers into one actionable request.
            if guest:
                return
            self._cancel_pending()
        if self.held:
            combined = self.held + "，" + cmd
            # Give a short fragment the context of the next phrase. Only
            # accept a local re-decode preserving both the prefix and suffix.
            if self.held_audio is not None and audio is not None and len(audio) < 7*models.SR:
                try:
                    both = np.concatenate([self.held_audio, np.zeros(1200,np.float32), audio])
                    joined = self._text(both, mixed=True).strip(" ，,。.")
                    if joined.startswith(self.held[:2]) and joined.endswith(cmd) and abs(len(joined)-len(combined)) <= 2:
                        combined = joined
                except Exception:
                    pass
            cmd = combined
        self.held_audio = None
        if audio is not None and len(audio) < 2*models.SR and re.fullmatch(r"(我想|帮我|我希望).{0,2}",cmd):
            self.held_audio = audio.copy()
        self.pending_ack = False
        self.woke_at = self.cut_from = None
        self.held, self.held_guest = cmd, guest
        delay = 0.0
        if not final and models.LANG == "zh":
            # Silero has already waited 450 ms. Allow a breath even if the
            # sentence didn't end with an obvious conjunction.
            from . import config as _c
            delay = 0.32 if (UNFINISHED.search(cmd) or (len(cmd) >= 4 and UNFINISHED2.search(cmd)) or re.fullmatch(r"(我想|我希望|帮我|我打算|我需要|我觉得).{0,2}", cmd)) else float(_c.get("hold", 0.0))
            if re.fullmatch(r"(下一?页|上一?页|下一?张|上一?张|翻页|结束演示|退出演示)", cmd):      # added locally: pages turn at once
                delay = 0
            if re.fullmatch(r"(确认|确定|取消|不用了|退下|再见|没事了|拜拜|休息吧)", cmd):
                delay = 0
        if delay:
            self.held_until = self.now() + delay
            self.state, self.follow, self.barged = "awake", True, False
            self.wait_until = self.now() + self.follow_window
        else:
            self._flush_held()
