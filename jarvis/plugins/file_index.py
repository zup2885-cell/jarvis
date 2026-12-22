"""Filename-only, bounded, in-memory fallback for unindexed folders."""
import os, time, threading, subprocess, unicodedata
from pathlib import Path
from collections import deque
from . import mac
_lock=threading.Lock()
_rows=()
_stamp=0
_roots=('Desktop','Documents','Downloads','Movies','Pictures','Music')
_exclude={'Library','node_modules','__pycache__','venv','site-packages','Pods','build','vendor','dist','target','Caches','DerivedData'}
_types={'视频':'mp4 mov mkv avi webm m4v','照片':'jpg jpeg heic png webp','图片':'jpg jpeg heic png webp gif svg','文档':'doc docx pdf md pages rtf txt','音频':'wav mp3 aac m4a ogg flac','表格':'xlsx xls csv numbers','pdf':'pdf'}

def norm(s):
    return ''.join(unicodedata.normalize('NFKC',s).casefold().split())

def refresh():
    global _rows,_stamp
    if not _lock.acquire(False):return
    try:
        if _rows and time.monotonic()-_stamp<30:return
        start=time.monotonic()
        todo=deque((str(mac.HOME/n),0) for n in _roots if not (mac.HOME/n).is_symlink())
        out=[]
        while todo and len(out)<60000 and time.monotonic()-start<1.4:
            folder,depth=todo.popleft()
            try:
                with os.scandir(folder) as it:
                    for f in it:
                        if f.name.startswith('.') or f.name in _exclude or f.is_symlink():continue
                        isdir=f.is_dir(follow_symlinks=False)
                        out.append((norm(f.name),f.path))
                        if isdir and depth<8 and not f.name.endswith(('.app','.photoslibrary','.bundle','.framework','.pkg')):todo.append((f.path,depth+1))
                        if len(out)>=60000:break
            except OSError:pass
        _rows=tuple(out)
        _stamp=time.monotonic()
    finally:_lock.release()

def warm():
    threading.Thread(target=refresh,daemon=True,name='jarvis-file-index').start()

def lookup(query,folder='',kind=''):
    base=mac._path(folder) if folder else mac.HOME
    key=norm(query)
    if not key or len(key)>150 or '/' in key or key.startswith('.'):return dict(ok=False,count=0,files=[])
    suffixes=_types.get(kind.lower(),'').split()
    hits=set()
    def add(path):
        try:
            q=mac._path(path)
            if not q.is_relative_to(base) or any(a in _exclude for a in q.parts):return
            if suffixes and q.suffix[1:].casefold() not in suffixes:return
            if kind=='文件夹' and not q.is_dir():return
            if kind=='文件' and not q.is_file():return
            hits.add(q)
        except (ValueError,OSError,RuntimeError):pass
    stale=time.monotonic()-_stamp>30
    if not _rows:refresh()
    elif stale:warm()
    for name,path in _rows:
        if key in name and (not folder or path.startswith(str(base)+os.sep)):add(path)
        if len(hits)>=150:break
    if not hits or not kind and not any(key==norm(p.name) for p in hits):
        try:
            r=subprocess.run(['/usr/bin/mdfind','-0','-onlyin',str(base),'-name',query],capture_output=True,timeout=1.5)
            for path in r.stdout.split(b'\0')[:250]:
                if path:add(os.fsdecode(path))
        except (OSError,subprocess.TimeoutExpired):pass
    def rank(p):
        name=norm(p.name)
        try:mtime=p.stat().st_mtime
        except OSError:mtime=0
        return (name!=key, norm(p.stem)!=key,not name.startswith(key),-mtime,len(str(p)))
    files=[str(p) for p in sorted(hits,key=rank)[:12]]
    return dict(ok=True,count=len(files),files=files)
