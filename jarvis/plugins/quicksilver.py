"""Fast, read-only answers. No commands from free-form text."""
from datetime import datetime,timedelta
from decimal import Decimal
import re,shutil,subprocess
from pathlib import Path
from .. import config

def direct(text):
    s=re.sub(r'^(?:请)?(?:帮我|告诉我|问一下|请问|麻烦你)?','',text.strip()).strip(' ，。？?!！')
    a=re.sub(r'\s+','',s)
    t=datetime.now()
    if re.fullmatch(r'(现在|本地|这会儿)?(几点|几点钟|几点了|什么时间|时间是多少|几点几分|几点啦|几点钟了)',a):
        return f'现在是{t.hour}点'+(f'{t.minute}分。' if t.minute else '整。')
    day=re.fullmatch(r'(今天|明天|后天|昨天)?(?:是)?(星期几|礼拜几|周几|几月几号|几号|几月几日|什么日期|日期|几号星期几)',a)
    if day:
        label=day[1] or '今天'
        d=t+timedelta(days={'明天':1,'后天':2,'昨天':-1}.get(label,0))
        return f"{label}是{d.month}月{d.day}号，星期{'一二三四五六日'[d.weekday()]}。"
    if a in ('在吗','能听见吗','听得到吗','听得到我说话吗','在不在','能听到吗','能听到我说话吗','你在吗'):
        return '我在。'
    if a in ('电脑还剩多少空间','磁盘还剩多少空间','硬盘还剩多少空间','电脑剩余空间'):
        return f'磁盘还剩约{shutil.disk_usage(Path.home()).free/1e9:.0f}吉字节。'
    if re.fullmatch(r'(?:电脑|笔记本)?(?:电量|电池电量|还剩多少电)(?:还有多少|剩多少|是多少|多少)?',a):
        p=subprocess.run(['/usr/bin/pmset','-g','batt'],capture_output=True,text=True,timeout=2)
        m=re.search(r'(\d+)%',p.stdout)
        if m:return '电量还有百分之'+m[1]+'。'
    n=r'(-?\d{1,10}(?:\.\d{1,5})?)'
    if re.search(r'加|减|乘|除以',a):
        def number(m):
            val=m[0].replace("两","二")
            d="零一二三四五六七八九"
            if "十" not in val:return "".join(str(d.index(c)) for c in val)
            x,y=val.split("十",1)
            if len(x)>1 or len(y)>1 or "十" in y:return val
            return str((d.index(x) if x else 1)*10+(d.index(y) if y else 0))
        a=re.sub(r'[零一二三四五六七八九十两]+',number,a)
    calc=re.fullmatch(r'(?:算一下|算一算|算算|计算一下|计算)?'+n+r'(加上?|减去?|乘以?|除以|[+×*÷/\-])'+n+r'(?:等于多少|是多少|多少|等于|=)?',a)
    if calc:
        x,op,y=Decimal(calc[1]),calc[2][0],Decimal(calc[3])
        if op in '加+':z=x+y
        elif op in '减-':z=x-y
        elif op in '乘×*':z=x*y
        elif not y:return '除数不能是零。'
        else:z=x/y
        q=round(z,6)
        return ('约等于' if q!=z else '等于')+format(q.normalize(),'f')+'。'
    return None

def file_request(text):
    clean=text.strip(' ，。？！!?')
    m=re.fullmatch(r'(?:请)?(?:帮我|给我)?(?:在)?(桌面|下载|文稿|本机|电脑|本地)?(?:里|上|中)?(?:找一下|找找|搜一下|搜索|查找|找)(?:我)?(桌面|下载|文稿|本机|电脑|本地)?(?:里|上|中)?(?:的)?(?:叫做|叫|名为|文件名包含)?[\s：:]*([^，。！？；]{1,55}?)(?:的)?(文件夹|文件|文档|视频|照片|图片|音频|表格|PDF|pdf)?',clean)
    if not m:return
    where=m[1] or m[2]
    word=m[3].strip(' ““”"')
    kind=m[4] or ''
    if not (where or kind or re.search(r'\.(?:pdf|docx|xlsx|pptx|mov|mp4|wav|png|jpg)$',word,re.I)):return
    if not word or re.search(r'(?:然后|顺便|删掉|删除|搬到|复制|发送|发给|打开|上传|并且|并把|全网|网上|网站|在线|最新|教程|怎么下载|下载链接)',word):return
    if not where and kind in ('视频','照片','图片','音频') and not re.search(r'文件|本地|电脑',clean):return
    return word,{'桌面':'Desktop','下载':'Downloads','文稿':'Documents'}.get(where,''),kind

def web_request(text):
    s=text.strip(' ，。？！!?')
    m=re.fullmatch(r'(?:请)?(?:帮我|给我|麻烦你)?(?:重新)?(?:上网|联网|在网上|网上|全网|用必应|用Bing)(?:搜索一下|查一下|搜一下|搜一搜|查一查|查查|搜搜|查找|搜索|查|搜)\s*[：:， ]*(.{2,120})',s,re.I)
    if not m or re.search(r'然后|发送|发给|上传|下载到|打开|帮我下单|本机|我电脑|密码|验证码|密钥|/Users/|https?://',m[1],re.I):return
    return m[1].strip()

def respond(text,guest=False):
    if not guest:
        ans=direct(text)
        if ans:return ans
        f=file_request(text)
        if f and config.plugin_on("mac") and config.plugin_on("file_index"):
            from . import mac,file_index
            if mac._fresh_web():return '刚读过网页，暂时不能查本机文件。请稍后再试。'
            query,folder,kind=f
            result=file_index.lookup(query,folder,kind)
            hits=result['files']
            if not hits:return '在常用目录和系统索引里没找到匹配的文件。'
            best=Path(hits[0])
            more='，还找到其他匹配项' if len(hits)>1 else ''
            return f'找到了{best.name[:65]}，在{best.parent.name[:38]}里{more}。'
    return None
