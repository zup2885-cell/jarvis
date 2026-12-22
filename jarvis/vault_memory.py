"""Jarvis's Markdown memory, private by default to one explicit Obsidian subfolder."""
import json,os,threading,datetime,time,re,unicodedata,sqlite3,hashlib,tempfile
from pathlib import Path
from collections import Counter
import numpy as np
from .paths import DATA, APP, MEMORY
ROOT=Path(os.environ.get("JARVIS_VAULT",Path.home()/"Documents"/"Obsidian Vault"/"Jarvis"))
MODEL=Path(os.environ.get("JARVIS_EMBEDDING_DIR",APP/"models"/"bge-small-zh-v1.5"))
PREF=ROOT/'个人偏好.md'
FACTS=ROOT/'长期记忆.md'
INDEX=DATA/'anima'/'vault-index.sqlite3'
SECRET=re.compile(r'(?i)(?:sk-[a-z0-9_-]{14,}|api.?key|密码|验证码|私钥|身份证|授权码|密钥|access.?token|bearer\s+|https?://[^ ]+\?[^ ]+|(?<!\d)1[3-9]\d{9}(?!\d))')
_lock=threading.RLock()
_signal=threading.Event()
_daily=threading.Event()
_worker=None
_snapshot=()
_session=None
_vocab={}
_idx_lock=threading.Lock()
def usable():
    return ROOT.is_dir() and not ROOT.is_symlink() and (ROOT/'.jarvis-v1').is_file()

def safe(path):
    return not path.is_symlink() and path.resolve().is_relative_to(ROOT.resolve()) and path.resolve()==path.absolute()

def update(path,text,old=None):
    if not usable() or not safe(path):return False
    with _lock:
        path.parent.mkdir(parents=True,exist_ok=True)
        if old is None:
            try:
                with path.open('x',encoding='utf-8') as f:
                    os.fchmod(f.fileno(),0o600)
                    f.write(text)
            except FileExistsError:return False
        else:
            if text==old:return True
            fd,tmp=tempfile.mkstemp(prefix='.jarvis-',dir=path.parent)
            try:
                with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(text)
                if not safe(path) or not path.exists() or path.read_text(encoding='utf-8')!=old:return False
                os.replace(tmp,path)
            finally:
                Path(tmp).unlink(missing_ok=True)
        _signal.set()
        return True

def read(path):
    if not usable() or not safe(path) or not path.is_file() or path.stat().st_size>512000:return ''
    return path.read_text(encoding='utf-8')

def add(path,fact,style=False):
    if not fact or SECRET.search(fact) or not usable():return False
    clean=re.sub(r'\s+',' ',fact).strip()
    if not clean or len(clean)>1500:return False
    for _ in range(3):
        with _lock:
            old=read(path) if path.exists() else None
            if old is not None and clean.casefold() in old.casefold():return True
            text=(old if old is not None else '# '+path.stem+'\n\n')
            text+=('' if text.endswith('\n') else '\n')+'- ['+time.strftime('%Y-%m-%d')+'] '+clean+'\n'
            if update(path,text,old):return True
    return False

def lines(path):
    return [re.sub(r'^[-*] +','',line.strip()) for line in read(path).splitlines()
            if line.strip() and not line.lstrip().startswith(('#','>','<!--','%%','---')) and not SECRET.search(line)]

def tokens(text):
    # Chinese BERT basic segmentation and greedy WordPiece for embedded Latin text.
    ids=[_vocab['[CLS]']]
    for word in re.findall(r'[一-鿿㐀-䶿]|[a-z0-9]+|[^\s]',unicodedata.normalize('NFKC',text).lower()):
        if word in _vocab:ids.append(_vocab[word])
        else:
            group=[]
            for _ in range(60):
                piece=next((k for k in range(min(len(word),50),0,-1) if ('##' if group else '')+word[:k] in _vocab),0)
                if not piece:
                    group=[_vocab['[UNK]']];break
                group.append(_vocab[('##' if group else '')+word[:piece]])
                word=word[piece:]
                if not word:break
            ids.extend(group)
        if len(ids)>254:break
    return np.asarray([ids[:255]+[_vocab['[SEP]']]],dtype=np.int64)

def model():
    global _session,_vocab
    if _session is None:
        import onnxruntime as ort
        opt=ort.SessionOptions()
        opt.intra_op_num_threads=2
        opt.inter_op_num_threads=1
        opt.add_session_config_entry('session.intra_op.allow_spinning','0')
        opt.add_session_config_entry('session.inter_op.allow_spinning','0')
        _vocab=json.loads((MODEL/'tokenizer.json').read_text())['model']['vocab']
        _session=ort.InferenceSession(str(MODEL/'model_quantized.onnx'),sess_options=opt,providers=['CPUExecutionProvider'])
    return _session

def vec(text):
    ort=model()
    ids=tokens(text)
    v=ort.run(None,dict(input_ids=ids,token_type_ids=np.zeros_like(ids),attention_mask=np.ones_like(ids)))[0][0,0]
    return v/(np.linalg.norm(v)+1e-12)

def files():
    if not usable():return
    for d,sub,names in os.walk(ROOT,followlinks=False):
        sub[:]=[n for n in sub if not n.startswith('.') and n!='仅本地' and not (Path(d)/n).is_symlink()]
        for n in sorted(names):
            p=Path(d)/n
            if n.startswith('.') or p.suffix.lower()!='.md' or p in (PREF,ROOT/'首页.md') or not safe(p):continue
            try:
                st=p.stat()
                if st.st_size<512000:yield p,(st.st_mtime_ns,st.st_size,st.st_ino)
            except OSError:pass

def chunks(body):
    body=re.sub(r'(?s)\A---\r?\n.*?\n---\s*|<!--.*?-->|%%.*?%%|'+chr(96)*3+'.*?'+chr(96)*3,'',body)
    for line in body.splitlines():
        line=re.sub(r'^[-*#> ]+','',line).strip()
        if len(line)<2 or SECRET.search(line) or line.startswith(('[[','![[','>','手写区','自动更新')):continue
        for i in range(0,len(line),180):
            if len(line[i:i+180])>=4:yield line[i:i+180]

def refresh():
    global _snapshot
    with _idx_lock:
        if not usable():
            _snapshot=()
            return
        paths=dict(files())
        keep={p:(stamp,blocks) for p,stamp,blocks in _snapshot if paths.get(p)==stamp}
        if len(keep)==len(paths)==len(_snapshot) and _session is not None:return
        INDEX.parent.mkdir(exist_ok=True,parents=True)
        db=sqlite3.connect(INDEX,timeout=1)
        try:
            INDEX.chmod(0o600)
            db.execute("CREATE TABLE IF NOT EXISTS vectors(id TEXT PRIMARY KEY, v BLOB)")
            items=[]; keys=set()
            model()
            for p,stamp in paths.items():
                blocks=[]
                if p in keep:blocks=keep[p][1]
                else:
                    for chunk in chunks(read(p)):
                        text=p.stem+' '+chunk
                        key=hashlib.sha256(('bge1'+text).encode()).hexdigest()
                        row=db.execute("SELECT v FROM vectors WHERE id=?",(key,)).fetchone()
                        if row is None:
                            v=vec(text)
                            db.execute("INSERT INTO vectors VALUES (?,?)",(key,v.astype('<f4').tobytes()))
                        else:v=np.frombuffer(row[0],dtype='<f4')
                        blocks.append((chunk,v,key))
                keys.update(b[2] for b in blocks)
                items.append((p,stamp,blocks))
            db.executemany('DELETE FROM vectors WHERE id=?',[(a,) for a, in db.execute('SELECT id FROM vectors') if a not in keys])
            db.commit()
            _snapshot=tuple(items)
        finally:db.close()

def terms(q):
    q=re.sub(r'我的|什么|怎么|一下|之前|现在|帮我|记得|那个|请问|项目|笔记|上次|我们',' ',q.lower())
    return set(re.findall(r'[a-z0-9]{2,}',q)+re.findall(r'(?=([一-鿿]{2}))',q))

def find(query,n=3,explicit=False):
    if not usable() or not query or SECRET.search(query):return []
    try:
        if explicit:refresh()
        q=terms(query)
        if (not q and not explicit) or _session is None:return []
        v=vec('为这个句子生成表示以用于检索相关文章：'+query[:180])
        ranking=[]
        for path,stamp,blocks in _snapshot:
            if not safe(path):continue
            try:st=path.stat()
            except OSError:continue
            if (st.st_mtime_ns,st.st_size,st.st_ino)!=stamp:
                _signal.set()
                continue
            for line,vector,key in blocks:
                hits=q & terms(path.stem+' '+line)
                sim=float(v@vector)
                if sim >= (.56 if explicit else .68) or (hits and (sim>=.45 or explicit)):
                    rank=sim+.28*len(hits)/max(1,len(q))+.05*min(len(hits),3)
                    if path.parent.name=='每日总结' and not re.search('总结|复盘|昨天|今天|前天|月|日',query):rank-=.18
                    ranking.append((rank,str(path.relative_to(ROOT).with_suffix('')),line))
        ranking.sort(reverse=True)
        return [{'note':a,'text':b} for _,a,b in ranking[:n]]
    except Exception as e:
        print('[vault] lookup',type(e).__name__,flush=True)
        return []

def direct(text):
    text=text.strip(' ，。！？!?')
    explicit=bool(re.match(r'^(?:请|帮我)?(?:查一下|查查|查|搜索|搜一下|搜)(?:黑曜石|Obsidian|本地)?笔记|^(?:请|帮我)?(?:记住|记下|记到|写入)(?:项目|工作资料|个人偏好|偏好|长期记忆)|^(?:忘记|删除)长期记忆',text,re.I))
    if not usable():return "本地笔记库暂时不可用。" if explicit else None
    if re.match('^(?:忘记|删除)长期记忆',text):
        term=re.sub('^(?:忘记|删除)长期记忆[，, ：:]*','',text)
        with _lock:
            raw=read(FACTS)
            match=[s for s in raw.splitlines() if s.startswith('- ') and s[2:].split('] ',1)[-1].strip()==term]
            if len(match)!=1:return '请说出唯一一条完整的长期记忆。'
            keep=''.join(l for l in raw.splitlines(True) if l.rstrip() != match[0])
            return '已删除这一条。' if update(FACTS,keep,raw) else '笔记有变化，请重试。'

    if text in ('查看我的偏好','我的个人偏好','查一下我的说话偏好','查看我的说话偏好'):
        return '。'.join(lines(PREF)[-5:])[:340] or '目前没有记录个人偏好。'
    m=re.fullmatch(r'(?:请|帮我)?(?:查一下|查查|查|搜索|搜一下|搜)(?:黑曜石|Obsidian|本地)?笔记[，, ：:]*([^\n]{1,160})',text,re.I)
    if m:
        hits=find(m[1],2,True)
        if not hits:return '在 Jarvis 笔记里没查到相关内容。'
        return '。'.join(f"《{Path(h['note']).name}》里记着，{h['text']}" for h in hits)[:350]
    m=re.fullmatch(r'(?:请|帮我)?(?:记住|记下|记到|写入)(项目|工作资料|个人偏好|偏好|长期记忆)[，, ：:]*(.{2,650})',text)
    if m:
        path={'项目':ROOT/'项目'/'项目记录.md','工作资料':ROOT/'工作资料'/'工作笔记.md','长期记忆':FACTS}.get(m[1],PREF)
        return f'记到《{path.stem}》了。' if add(path,m[2]) else '这条笔记没有写入，请检查内容或笔记目录。'
    if explicit:return '可以说查笔记，后面加上主题。'
    if text in ('今天的记忆总结','昨天的记忆总结','查看今日总结','查看昨日总结'):
        day=datetime.date.today()-datetime.timedelta(days=int('昨' in text))
        daily(str(day))
        return '。'.join(lines(ROOT/'每日总结'/(str(day)+'.md')))[:440] or '当天还没有记录。'

    # Recall questions get an on-device answer when a matching note is available.
    if re.search(r'上次|还记得|以前说过|之前说过|我的项目|项目笔记|项目记录|工作笔记|记忆里|工作资料|黑曜石',text) and not re.search('发送|下单|执行|帮我打开|上传|上网|联网|删除',text):
        hits=find(text,2,explicit=False)
        if hits:return '。'.join(h['text'] for h in hits)[:350]
        if re.search('笔记|黑曜石|记忆里',text):return '在本地笔记里没找到。'

def daily(day):
    if not usable() or not re.fullmatch(r'\d{4}-\d\d-\d\d',day):return
    from . import memory
    turns=memory._rows(memory.CONV,[day])
    work=memory._rows(memory.WORK,[day])
    if not turns and not work:return
    questions=[str(t.get('en','')) for t in turns if t.get('who')=='you']
    labels={'视频与剪辑':'视频|剪辑|动效|字幕|配音|分镜','工作安排':'安排|日程|提醒|会议','Jarvis 与语音':'贾维斯|Jarvis|唤醒|声纹|语音|插件','文档与资料':'文档|文件|笔记|材料|文章','消息沟通':'飞书|消息|联系人|回复','检索与研究':'搜索|搜一下|查询|查一下|上网'}
    topics=[k for k,v in labels.items() if any(re.search(v,t,re.I) for t in questions)]
    counts=Counter()
    for w in work:
        k=w.get('tool','')
        cat=next((v for pre,v in [('feishu','飞书'),('brain','后台任务'),('web_search','网页搜索'),('read_web','网页阅读'),('find_file','文件查找'),('manage_schedule','日程'),('set_reminder','提醒'),('voiceprint','声纹管理'),('write_doc','文档写作')] if k.startswith(pre)), '其他工具')
        counts[cat]+=1
    summary=[f'记录了 {len(questions)} 次提问或请求，调用工具 {len(work)} 次。']
    if topics:summary.append('谈到的主题包括'+'、'.join(topics)+'。')
    if counts:summary.append('工具使用情况为'+'、'.join(f'{k} {v} 次' for k,v in counts.most_common(6))+'。')
    try:
        review=json.loads((MEMORY/'reviews'/(day+'.json')).read_text()).get('summary_zh','')
        if review and not SECRET.search(review):summary.append(review.strip()[:300])
    except Exception:pass
    begin,end='<!-- jarvis:start -->','<!-- jarvis:end -->'
    block=begin+'\n'+'\n'.join('- '+l for l in summary)+'\n'+end
    path=ROOT/'每日总结'/(day+'.md')
    old=read(path) if path.exists() else None
    if old is None:
        text=f'# {day} · 每日总结\n\n## 自动更新\n\n'+block+'\n\n## 手写区\n\n'
    elif old.count(begin)==old.count(end)==1 and old.index(begin)<old.index(end):
        text=old.split(begin)[0]+block+old.split(end)[1]
    else:return
    update(path,text,old)

def _watch():
    last=0
    while True:
        try:
            if _daily.is_set() or time.monotonic()-last>120:
                _daily.clear()
                for offset in (0,1):daily(str(datetime.date.today()-datetime.timedelta(days=offset)))
                last=time.monotonic()
            refresh()
            if not getattr(_watch,'ready',False):
                print('[vault] ready',len(_snapshot),'notes',sum(len(r[2]) for r in _snapshot),'vectors',flush=True)
                _watch.ready=True
        except Exception as e:print('[vault] refresh',type(e).__name__,flush=True)
        _signal.wait(2)
        _signal.clear()

def start():
    global _worker
    if usable() and (_worker is None or not _worker.is_alive()):
        _daily.set()
        _worker=threading.Thread(target=_watch,daemon=True,name='Jarvis Obsidian')
        _worker.start()
