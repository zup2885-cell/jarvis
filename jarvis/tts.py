"""Local Chinese/English speech with a sci-fi treatment, streamed sentence by sentence
so playback starts fast and can be cut off mid-sentence."""
import re
import numpy as np
from scipy.signal import lfilter
from . import models

VOICE = 15          # user's pick (closest built-in female voice); was 68, a deep Kokoro male voice; see the listening page for alternatives
SR_OUT = 24000


def sentences(text):
    parts = re.split(r"(?<=[。！？!?；;\n])|(?<=[.](?=\s))|(?<=[，])(?=.{12,})", text)
    return [p.strip() for p in parts if p and p.strip()]


def scifi(x, sr=SR_OUT, amount=1.0):
    """Port of the old Jarvis FFmpeg chain (aecho 20/45/70 ms + bass/treble + band-limit),
    done in numpy so it works on streamed chunks."""
    if amount <= 0:
        return x
    y = x.copy()
    for ms, g in ((20, 0.45), (45, 0.32), (70, 0.12)):
        d = int(sr * ms / 1000)
        y[d:] += amount * g * 0.55 * x[:-d]
    # gentle low shelf (+~4 dB around 110 Hz) and a 90 Hz high-pass, both one-pole
    a_lp = np.exp(-2 * np.pi * 110 / sr)
    y = y + 0.6 * amount * lfilter([1 - a_lp], [1, -a_lp], y)
    a_hp = np.exp(-2 * np.pi * 90 / sr)
    hp = lfilter([a_hp, -a_hp], [1, -a_hp], y)
    peak = np.abs(hp).max() + 1e-6
    return (hp / peak * 0.9).astype(np.float32)


# The old Jarvis release's exact FFmpeg treatment (src/core/voice/jarvis_tts.py)
METALLIC_FILTER = ("aecho=0.8:0.85:20|45|70:0.45|0.32|0.12,"
                   "chorus=0.4:0.6:45:0.2:0.18:1.2,"
                   "bass=g=4:f=110,treble=g=2.5,highpass=f=90,lowpass=f=8500")


def metallic(x, sr):
    """Run the original FFmpeg chain when ffmpeg is installed; numpy approximation otherwise."""
    import shutil, subprocess
    ff = shutil.which("ffmpeg")
    if not ff:
        try:
            import imageio_ffmpeg                  # pip-installed ffmpeg, no Homebrew needed
            ff = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            ff = None
    if not ff:
        return scifi(x, sr)
    p = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                        "-af", METALLIC_FILTER, "-f", "f32le", "-ac", "1", "pipe:1"],
                       input=np.asarray(x, np.float32).tobytes(), capture_output=True, check=True)
    y = np.frombuffer(p.stdout, np.float32)
    peak = float(np.abs(y).max()) if y.size else 0.0
    return (y * (0.97 / 1.5 / peak) if peak > 1e-6 else y).astype(np.float32)


class PiperSpeaker:
    """The community Piper "jarvis-high" voice (English) with the old metallic treatment."""
    def __init__(self, model_path=None, length_scale=1.05, fx=True):
        from piper import PiperVoice, SynthesisConfig
        path = str(model_path or models.JARVIS_VOICE)
        self.voice = PiperVoice.load(path, config_path=path + ".json")
        self.cfg = SynthesisConfig(length_scale=length_scale)
        self.sr = self.voice.config.sample_rate
        self.fx = fx

    def synth(self, text):
        from scipy.signal import resample_poly
        from math import gcd
        g = gcd(SR_OUT, self.sr)
        for s in sentences(text):
            # the English Piper voice reads Chinese characters as "Chinese letter"; drop them
            s = re.sub(r"[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]+", " ", s).strip()
            if not re.search(r"[A-Za-z0-9]", s):
                continue
            chunks = [c.audio_float_array for c in self.voice.synthesize(s, syn_config=self.cfg)]
            if not chunks:
                continue
            x = np.concatenate(chunks).astype(np.float32)
            if self.fx:
                x = metallic(x, self.sr)
            yield resample_poly(x, SR_OUT // g, self.sr // g).astype(np.float32)


def make_speaker():
    if models.LANG == "en":
        return PiperSpeaker()
    from .paths import APP
    root = APP / "ora-voice"
    base = None
    if (root / "ora_worker.py").exists() and not (root / "disabled").exists():
        try:
            base = OraSpeaker(root)
        except Exception as exc:
            print("[Ora] startup fallback", type(exc).__name__, flush=True)
    if base is None:
        base = Speaker()
    return DialectSpeaker(base)


class DialectSpeaker:
    """Routes dialect speech (e.g. Guizhou dialect via Volcengine Seed-TTS 2.0 streaming PCM)
    while preserving the original local Ora voice for standard Mandarin."""
    _PROMPTS = {
        "guizhou": "请用自然地道的贵州贵阳话口音、轻快亲切的语气来说这句话。",
    }

    def __init__(self, base):
        import threading
        self.base = base
        self._ack_cache = {}
        self._lock = threading.Lock()
        # Pre-warm Guizhou ack in background so wake response is instant (0 ms)
        threading.Thread(target=self._warm_ack, daemon=True, name="Jarvis dialect ack").start()

    @property
    def speed(self):
        return getattr(self.base, "speed", 1.0)

    @speed.setter
    def speed(self, v):
        try:
            self.base.speed = v
        except Exception:
            pass

    def _volc_key(self):
        from . import config
        v = config.section("volc_asr")
        return str(v.get("api_key") or "").strip()

    def _warm_ack(self):
        from . import config
        d = str(config.get("dialect") or "").strip().lower()
        if d == "guizhou" and not bool(config.get("dialect_cloud", False)) and hasattr(self.base, "root"):
            p = self.base.root / "ack_guizhou.wav"
            if p.exists():
                try:
                    import soundfile as sf
                    arr, sr = sf.read(p, dtype="float32")
                    if sr == SR_OUT:
                        self._ack_cache[d] = arr
                        return
                except Exception:
                    pass
        if d in self._PROMPTS and bool(config.get("dialect_cloud", False)) and self._volc_key():
            try:
                chunks = list(self._volc_stream("我在嘛。", d))
                if chunks:
                    self._ack_cache[d] = np.concatenate(chunks)
            except Exception:
                pass

    def _volc_stream(self, text, dialect):
        import base64, json, urllib.request
        from . import config
        key = self._volc_key()
        if not key:
            raise RuntimeError("no volc api_key")
        spk = str(config.get("dialect_speaker") or "zh_female_vv_uranus_bigtts")
        prompt = self._PROMPTS.get(dialect) or self._PROMPTS["guizhou"]
        body = {
            "user": {"uid": "jarvis"},
            "req_params": {
                "text": text,
                "speaker": spk,
                "audio_params": {"format": "pcm", "sample_rate": SR_OUT},
                "additions": json.dumps({"context_texts": [prompt]}, ensure_ascii=False),
            },
        }
        req = urllib.request.Request(
            "https://openspeech.bytedance.com/api/v3/tts/unidirectional",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-api-key": key,
                "X-Api-Resource-Id": "seed-tts-2.0",
            },
        )
        resp = urllib.request.urlopen(req, timeout=12)
        try:
            rem = b""
            for raw_line in resp:
                line = raw_line.strip()
                if not line or not line.startswith(b"{"):
                    continue
                obj = json.loads(line.decode("utf-8", "ignore"))
                code = obj.get("code", 0)
                if code not in (0, 20000000):
                    raise RuntimeError(f"volc tts {code}: {obj.get('message', '')}")
                b64 = obj.get("data")
                if b64:
                    pcm = rem + base64.b64decode(b64)
                    n = len(pcm) - (len(pcm) % 2)
                    rem = pcm[n:]
                    if n:
                        yield (np.frombuffer(pcm[:n], dtype="<i2").astype(np.float32) / 32768.0)
        finally:
            try:
                resp.close()
            except Exception:
                pass

    def synth(self, text):
        from . import config
        d = str(config.get("dialect") or "").strip().lower()
        use_cloud = bool(config.get("dialect_cloud", False))
        # Default for Guizhou dialect: 0-cost local offline Ora voice cloning (reference_guizhou.wav + ack_guizhou.wav)!
        if d == "guizhou" and not use_cloud and hasattr(self.base, "root"):
            root = self.base.root
            gz_ack_path = root / "ack_guizhou.wav"
            if d not in self._ack_cache and gz_ack_path.exists():
                try:
                    import soundfile as sf
                    arr, sr = sf.read(gz_ack_path, dtype="float32")
                    if sr == SR_OUT:
                        self._ack_cache[d] = arr
                except Exception:
                    pass
            for s in OraSpeaker.phrases(text):
                if s in ("我在嘛。", "我在。") and d in self._ack_cache:
                    yield self._ack_cache[d]
                    continue
                yield from self.base.synth("[GZ]" + s)
            return
        if d not in self._PROMPTS or not self._volc_key():
            yield from self.base.synth(text)
            return
        for s in OraSpeaker.phrases(text):
            if s in ("我在嘛。", "我在。") and d in self._ack_cache:
                yield self._ack_cache[d]
                continue
            started = False
            try:
                for chunk in self._volc_stream(s, d):
                    started = True
                    yield chunk
                if not started:
                    raise ValueError("empty volc tts")
            except GeneratorExit:
                raise
            except Exception as exc:
                print(f"[DialectTTS] fallback to local Ora: {type(exc).__name__}: {exc}", flush=True)
                if not started:
                    yield from self.base.synth(s)


class Speaker:
    def __init__(self, voice=VOICE, speed=1.0, fx=1.0, engine=None):
        self.tts = engine or models.tts()
        self.voice, self.speed, self.fx = voice, speed, fx

    def synth(self, text):
        """Yield float32 chunks at 24 kHz, one per sentence."""
        for s in sentences(text):
            a = self.tts.generate(s, sid=self.voice, speed=self.speed)
            if a.sample_rate > 0 and len(a.samples):
                yield scifi(np.asarray(a.samples, np.float32), a.sample_rate, self.fx)


# Ora: a private, offline worker in its own MLX environment. No changes to
# microphone input, voiceprint or wake logic. Restore stock with ora-voice/disabled.
class OraSpeaker:
    def __init__(self, root):
        import threading, atexit, soundfile as sf
        self.root = root
        self.lock = threading.Lock()
        self.proc = self.socket = None
        self.request = 0
        self.fallback = None
        self.ack, rate = sf.read(root / "ack.wav", dtype="float32")
        if rate != SR_OUT or self.ack.ndim != 1:
            raise ValueError("Invalid Ora acknowledgement")
        self.start()
        atexit.register(self.close)

    def start(self):
        import os, socket, subprocess
        self.close()
        host, child = socket.socketpair()
        host.settimeout(18)
        env = {k:v for k,v in os.environ.items() if k in {"HOME","PATH","TMPDIR","LANG","LC_ALL","USER"}}
        try:
            with child:
                self.proc = subprocess.Popen(
                    [str(self.root / "venv/bin/python"), "-I", "-u",
                     str(self.root / "ora_worker.py"), str(child.fileno())],
                    cwd=str(self.root), env=env, pass_fds=(child.fileno(),), stdin=subprocess.DEVNULL)
            self.socket = host
        except Exception:
            host.close()
            raise

    def close(self):
        import subprocess
        if self.socket is not None:
            self.socket.close()
            self.socket = None
        if self.proc is not None:
            if self.proc.poll() is None:
                try:
                    self.proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.proc.terminate()
                    try:
                        self.proc.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        self.proc.kill()
                        self.proc.wait()
            self.proc = None

    def receive(self, length):
        data = bytearray()
        while len(data) < length:
            block = self.socket.recv(length - len(data))
            if not block:
                raise EOFError
            data.extend(block)
        return data

    def stream(self, sentence):
        import struct
        if self.proc is None or self.proc.poll() is not None:
            self.start()
        self.request += 1
        self.socket.sendall(f"{self.request} {sentence}\n".encode("utf-8"))
        while True:
            tag, length = struct.unpack("!II", self.receive(8))
            if length > SR_OUT * 4 * 10 or length % 4:
                raise IOError("Invalid Ora frame")
            data = self.receive(length)
            if tag != self.request:
                continue
            if not length:
                break
            yield np.frombuffer(data, dtype="<f4")

    @staticmethod
    def phrases(text):
        for part in re.split(r"(?<=[。！？!?；;])|[\r\n]+", text):
            part = part.strip()
            while len(part) > 96:
                at = max(part.rfind(ch, 35, 96) for ch in "，,、： ")
                at = at+1 if at >= 0 else 96
                yield part[:at]
                part = part[at:].strip()
            if re.search(r"\w", part):
                yield part

    def synth(self, text):
        for s in self.phrases(text):
            if s == "我在。":
                yield self.ack
                continue
            with self.lock:
                started = False
                try:
                    for chunk in self.stream(s):
                        started = True
                        yield chunk
                    if not started:
                        raise ValueError("No speech")
                except GeneratorExit:
                    # The user spoke over this sentence. Discard its remaining frames.
                    if self.socket is not None:
                        try:
                            self.socket.sendall(b"\n")
                        except OSError:
                            self.close()
                    raise
                except Exception as exc:
                    self.close()
                    print("[Ora] local fallback", type(exc).__name__, flush=True)
                    if not started:
                        if self.fallback is None:
                            self.fallback = Speaker(fx=0)
                        yield from self.fallback.synth(s)
