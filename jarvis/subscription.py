"""Jarvis background summaries only. No chat API key or fallback."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

_slot = threading.Lock()
_backoff = 0.0


def _agy_binary():
    import shutil
    for cand in (Path.home() / ".local/bin/agy", shutil.which("agy")):
        if cand and Path(cand).exists():
            return str(cand)
    return None


def _call_agy(system, text):
    exe = _agy_binary()
    if not exe:
        raise RuntimeError("agy unavailable")
    env = dict(os.environ)
    env.setdefault("HOME", str(Path.home()))
    env.setdefault("LANG", "en_US.UTF-8")
    with tempfile.TemporaryDirectory(prefix="jarvis-summary-") as d:
        r = subprocess.run(
            [exe, "--output-format", "text", "--disable-slash-commands", "--effort", "low", "-p", f"{system}\n\n{text}"],
            text=True, capture_output=True, timeout=90, cwd=d, env=env,
        )
        out = (r.stdout or "").strip()
        if r.returncode != 0 or not out:
            raise RuntimeError("agy summary failed")
        return out


def _binary():
    base = Path.home() / "Library/Application Support/Claude/claude-code"
    choices = [p for p in base.glob("*/*/claude.app/Contents/MacOS/claude")
               if os.access(p, os.X_OK) and all(n.isdigit() for n in p.relative_to(base).parts[0].split("."))]
    return str(max(choices, key=lambda p: tuple(map(int, p.relative_to(base).parts[0].split(".")))))


def _call(system, text):
    if _agy_binary():
        return _call_agy(system, text)
    exe = _binary()
    env = dict(HOME=str(Path.home()), PATH="/usr/bin:/bin:/usr/sbin:/sbin",
               USER=os.environ.get("USER", ""), LANG="en_US.UTF-8",
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_MAX_RETRIES="0",
               CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", DISABLE_AUTOUPDATER="1")
    with tempfile.TemporaryDirectory(prefix="jarvis-summary-") as d:
        def run(args, data="", timeout=10):
            r = subprocess.run([exe, *args], input=data, text=True, capture_output=True,
                               timeout=timeout, cwd=d, env=env)
            if r.returncode:
                raise RuntimeError("subscription unavailable")
            return json.loads(r.stdout)
        auth = run(["--restricted", "auth", "status", "--json"])
        if not (auth.get("loggedIn") and auth.get("authMethod") == "claude.ai"
                and auth.get("apiProvider") == "firstParty" and not auth.get("apiKeySource")
                and auth.get("subscriptionType") in ("pro","max","ultra")):
            raise RuntimeError("subscription required")
        res = run(["--restricted", "-p", "--no-session-persistence", "--strict-mcp-config",
                   "--tools", "", "--disable-slash-commands", "--no-chrome", "--max-turns", "1",
                   "--model", "sonnet", "--effort", "low", "--output-format", "json",
                   "--system-prompt", system], text, 75)
        out = (res.get("result") or "").strip()
        if res.get("is_error") or res.get("subtype") != "success" or not out:
            raise RuntimeError("no summary")
        return out


def summarize(system, text):
    global _backoff
    if not _slot.acquire(timeout=12):
        raise RuntimeError("another summary in progress")
    try:
        if time.monotonic() < _backoff:
            raise RuntimeError("subscription cooling down")
        try:
            return _call(system, text)
        except Exception:
            _backoff = time.monotonic() + 900
            raise
    finally:
        _slot.release()
