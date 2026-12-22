"""Daily aggregates for DeepSeek chat, instant search and document calls."""
import json
import threading
import time
import re
from .paths import DATA

_lock = threading.Lock()

def path():
    return DATA/'usage'/(time.strftime('%Y-%m-%d')+'.json')

def record(base, usage, lane):
    if not re.match(r'^https://api\.deepseek\.com(?:/|$)',base or ''):return
    try:
        with _lock:
            p=path()
            p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            data=json.loads(p.read_text()) if p.exists() else {}
            row=data.setdefault(lane,dict(calls=0,missing=0,input=0,output=0,hit=0))
            row['calls']+=1
            if not usage:row['missing']+=1
            for key,src in (('input','prompt_tokens'),('output','completion_tokens'),('hit','prompt_cache_hit_tokens')):
                row[key]+=int((usage or {}).get(src) or 0)
            tmp=p.with_suffix('.tmp')
            tmp.write_text(json.dumps(data))
            tmp.replace(p)
    except Exception:
        pass

def spoken():
    try:
        p=path()
        data=json.loads(p.read_text()) if p.exists() else {}
        if not data:return '今天还没有记录到对话、搜索回答或写稿的 API 用量。'
        total=lambda k:sum(row[k] for row in data.values())
        groups='，'.join(label+str(data[k]['calls'])+'次' for k,label in
                       [('chat','对话'),('web','搜索回答'),('writer','写稿')] if k in data)
        extra=f"。有{total('missing')}次没返回用量" if total('missing') else ''
        return (f"今天已记录{groups}。输入{total('input')}个词元，其中缓存命中{total('hit')}个，"
                f"输出{total('output')}个{extra}。不含独立执行的任务。")
    except Exception:
        return '本地用量记录暂时读不到。'
