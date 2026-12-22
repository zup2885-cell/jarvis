"""Short, process-local cache for search snippets. Never cache signed-in pages."""
import time,threading,copy,re
from collections import OrderedDict
_lock=threading.Lock()
_wait={}
_items=OrderedDict()

def search(q,fetch,refresh=False):
    if refresh or re.search(r'最新|本周|今天|现在|实时|股价|汇率|天气|刚刚|新闻|比分|价格|live|today|price|news|latest|weather',q,re.I):
        return fetch()
    key=' '.join(q.split())
    with _lock:
        entry=_items.get(key)
        if entry and time.monotonic()-entry[0]<90:
            return copy.deepcopy(entry[1])
        active=_wait.get(key)
        if not active:_wait[key]=threading.Event()
    if active:
        active.wait(26)
        with _lock:
            entry=_items.get(key)
            return copy.deepcopy(entry[1]) if entry and time.monotonic()-entry[0]<90 else []
    try:
        data=fetch()
        if data:
            with _lock:
                _items[key]=(time.monotonic(),copy.deepcopy(data))
                _items.move_to_end(key)
                while len(_items)>32:_items.popitem(last=False)
        return data
    finally:
        with _lock:_wait.pop(key).set()
