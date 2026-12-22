#!/bin/bash
# 在新电脑上安装 Jarvis。不覆盖已有的：原来的会改名留着。
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
H="${JARVIS_TEST_HOME:-$HOME}"; DEST="${JARVIS_TEST_APP:-/Applications/Jarvis.app}"
STAMP="$(date +%m%d-%H%M%S)"
[ "$(uname -m)" = "arm64" ] || { echo "这台不是苹果芯片的 Mac，装不了。"; exit 1; }
[ -f "$HERE/Jarvis.tar" ] || { echo "没找到 Jarvis.tar，要和这个文件放在一起。"; exit 1; }
[ "$(df -g "$H" | awk 'NR==2{print $4}')" -ge 12 ] || { echo "硬盘空间不够，要留出 12 GB。"; exit 1; }
if [ -z "$JARVIS_TEST_HOME" ] && pgrep -f "Jarvis.app/Contents/Resources/app/window.py" >/dev/null; then echo "Jarvis 正开着。先退出它，再来一次。"; exit 1; fi
T="$(mktemp -d "$H/.jarvis-move-XXXX")"; trap 'rm -rf "$T"' EXIT
echo "1/3 解开文件，大约几分钟……"; tar -xf "$HERE/Jarvis.tar" -C "$T"; P="$T/jarvis-move"
OLD="$(cat "$P/from.txt")"; SUP="$H/Library/Application Support/Jarvis"
keep() { if [ -e "$1" ]; then mv "$1" "$1.旧-$STAMP"; echo "   原来的留着：$1.旧-$STAMP"; fi; }
echo "2/3 放到位……"
mkdir -p "$(dirname "$SUP")" "$H/Desktop"
keep "$DEST"; keep "$SUP"; keep "$H/.jarvis"
mv "$P/Jarvis.app" "$DEST"; mv "$P/support" "$SUP"; mv "$P/data" "$H/.jarvis"; chmod 600 "$H/.jarvis/config.json"
[ -d "$P/desktop" ] && ditto "$P/desktop" "$H/Desktop"
if [ -d "$P/documents" ]; then mkdir -p "$H/Documents"; cp -Rn "$P/documents/" "$H/Documents/" || true; fi      # notes already there are not overwritten
echo "3/3 接好运行环境……"
PY="$DEST/Contents/Resources/python/bin"
ln -sfn "$PY/python3" "$SUP/venv/bin/python3"
if [ -d "$SUP/ora-voice/venv" ]; then
  ln -sfn "$PY/python3" "$SUP/ora-voice/venv/bin/python"
  printf 'home = %s\nimplementation = CPython\nversion_info = 3.12\ninclude-system-site-packages = false\n' "$PY" > "$SUP/ora-voice/venv/pyvenv.cfg"
fi
if [ "$OLD" != "$H" ]; then
  { grep -rlI --include='*.pth' --include='direct_url.json' --include='pyvenv.cfg' "$OLD" "$SUP/venv" 2>/dev/null; grep -lI "$OLD" "$SUP/venv/bin/"* 2>/dev/null; } | while read -r f; do
    [ -L "$f" ] || OLD="$OLD" NEW="$H" /usr/bin/perl -pi -e 's/\Q$ENV{OLD}\E/$ENV{NEW}/g' "$f"; done || true
fi
xattr -dr com.apple.quarantine "$DEST" "$SUP" 2>/dev/null || true
JARVIS_HOME="$H/.jarvis" JARVIS_APP_DIR="$SUP" "$SUP/venv/bin/python" -c "
import sys; sys.path.insert(0, '$DEST/Contents/Resources')
from jarvis import config, models, anima
from jarvis.plugins import work, stage, larkapp
print('   检查通过')"
if [ -x "$SUP/ora-voice/venv/bin/python" ]; then
  "$SUP/ora-voice/venv/bin/python" -I -c "import mlx.core, mlx_audio" 2>/dev/null && echo "   声音正常" || echo "   现在的声音在这台电脑上用不了，会用备用声音。先把 macOS 更新到最新再试。"
fi
echo; echo "装好了。"
if [ -z "$JARVIS_TEST_HOME" ]; then
  echo "现在打开 Jarvis。弹出的权限（麦克风、录屏、辅助功能）请点允许。"; open "$DEST"
fi
