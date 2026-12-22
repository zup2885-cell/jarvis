"""换电脑：把 Jarvis 全部打成一个包，不带密钥。  python3 pack.py [输出文件夹]
Program, models, voice, memories, voiceprint and settings go in. Logs go too. Keys and tokens do not: they are removed from the
settings, and then every packed text, log and database file is searched for their values before the package is written."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
APP = Path(__file__).resolve().parents[4]                      # Jarvis.app
SUP = HOME / "Library" / "Application Support" / "Jarvis"
DATA = HOME / ".jarvis"
DESK = HOME / "Desktop"
WORK = DESK / "热点雷达和openfilm"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else DESK / "Jarvis搬家包"
SECRET = re.compile(r"key|secret|token|passw|credential|cookie", re.I)
SKIP_SUP = {"tts-venv"}                                       # an empty leftover; everything else goes
SKIP_DATA = re.compile(r"-wal$|-shm$|^config\.json$|\.tmp$|^\.DS_Store$|^brain-check\.json$|token|secret|credential", re.I)


def clone(a, b):
    b.parent.mkdir(parents=True, exist_ok=True)
    if subprocess.run(["cp", "-cRp", str(a), str(b)], capture_output=True).returncode:         # instant and free on the same disk
        subprocess.run(["ditto", str(a), str(b)], check=True)


def strip(v, found):
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if SECRET.search(k) and isinstance(x, str):
                if len(x) >= 8:
                    found.append(x)
            else:
                out[k] = strip(x, found)
        return out
    return [strip(x, found) for x in v] if isinstance(v, list) else v


def leaks(root, secrets):
    """Files that hold one of the secret values, or something shaped like a key in the user's own data."""
    bad, vals = [], [s.encode() for s in secrets]
    for p in root.rglob("*"):
        if p.is_symlink() or not p.is_file() or p.stat().st_size > 60_000_000:
            continue
        b = p.read_bytes()
        if any(v in b for v in vals) or ((p.relative_to(root).parts[0] in ("data", "desktop", "documents") or "backups" in p.parts) and re.search(rb"\b(?:sk|ark)-[A-Za-z0-9-]{24,}", b)):
            bad.append(p)
    return bad


def main():
    if not APP.name.endswith(".app") or not DATA.exists():
        sys.exit("没找到 Jarvis。")
    need = 12 << 30
    OUT.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(OUT).free < need:
        sys.exit("硬盘空间不够，要留出 12 GB。")
    tmp = OUT / ".work"
    shutil.rmtree(tmp, ignore_errors=True)
    root = tmp / "jarvis-move"
    root.mkdir(parents=True)
    print("1/4 复制程序和模型……", flush=True)
    clone(APP, root / "Jarvis.app")
    shutil.rmtree(root / "Jarvis.app/Contents/Resources/hud/_deck", ignore_errors=True)
    for p in SUP.iterdir():
        if p.name not in SKIP_SUP and p.name != ".DS_Store":
            clone(p, root / "support" / p.name)
    print("2/4 复制记忆、声纹和设置……", flush=True)
    for p in DATA.iterdir():
        if not SKIP_DATA.search(p.name):
            clone(p, root / "data" / p.name)
    for p in list((root / "data").rglob("*")):
        if p.is_file() and SKIP_DATA.search(p.name):
            p.unlink()
    for p in DATA.rglob("*.sqlite3"):                          # a database in use is copied through sqlite itself
        dst = root / "data" / p.relative_to(DATA)
        dst.unlink(missing_ok=True)
        a, b = sqlite3.connect(f"file:{p}?mode=ro", uri=True), sqlite3.connect(dst)
        a.backup(b); b.close(); a.close()
    secrets = []
    try:
        cfg = strip(json.loads((DATA / "config.json").read_text(encoding="utf-8")), secrets)
    except Exception:
        cfg = {}
    cfg["llm"] = {**(cfg.get("llm") or {}), "off": True}       # no key over there: stays off until one is typed in
    cfg.pop("volc_asr", None)
    (root / "data/config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    for p in [DESK / "Jarvis 演示", DESK / "Jarvis 作品", DESK / "Jarvis 攻略", DESK / "Jarvis 办公", WORK / "Jarvis写的", WORK / "Jarvis灵感记录.md", *WORK.glob("*豆包*.command"), *WORK.glob("连接*.command"), *WORK.glob("jarvis-*"), WORK / "Jarvis搬家打包.command"]:
        if p.exists():
            clone(p, root / "desktop" / p.relative_to(DESK))
    notes = HOME / "Documents" / "Obsidian Vault" / "Jarvis"
    if notes.exists():
        clone(notes, root / "documents" / "Obsidian Vault" / "Jarvis")
    (root / "from.txt").write_text(str(HOME), encoding="utf-8")
    print("3/4 检查有没有密钥……", flush=True)
    bad = leaks(root, secrets)
    if bad:
        for p in bad:
            print("   有密钥，不带：", p.relative_to(root))
            p.unlink()
    print("4/4 打包，大约要几分钟……", flush=True)
    part = OUT / "Jarvis.tar.part"
    subprocess.run(["tar", "--no-xattrs", "-cf", str(part), "-C", str(tmp), "jarvis-move"], check=True, env={**os.environ, "COPYFILE_DISABLE": "1"})
    part.replace(OUT / "Jarvis.tar")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copy(Path(__file__).with_name("install.sh"), OUT / "安装.command")
    os.chmod(OUT / "安装.command", 0o755)
    shutil.copy(Path(__file__).with_name("说明.txt"), OUT / "先看这个.txt")
    print(f"好了：{OUT}（{(OUT / 'Jarvis.tar').stat().st_size / 1e9:.1f} GB，{time.strftime('%m-%d %H:%M')}）")


main()
