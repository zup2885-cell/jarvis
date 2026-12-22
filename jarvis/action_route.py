"""Low-latency handling of explicit single-app requests. Never infer a message or a destructive action."""
import re
import time
from . import config, tools, memory

_APPS = {"访达":"访达","finder":"访达","飞书":"飞书","lark":"飞书","剪映专业版":"剪映专业版",
         "剪映":"剪映","计算器":"计算器","日历":"日历","备忘录":"备忘录","黑曜石":"Obsidian",
         "obsidian":"Obsidian","邮件":"邮件","照片":"照片","音乐":"音乐","微信":"微信",
         "提醒事项":"提醒事项","openfilm":"OpenFilm","预览":"预览","地图":"地图"}
_SOUNDS={"情应":"剪映","检疫":"剪映","剪影":"剪映","简映":"剪映","检映":"剪映","建映":"剪映","飞说":"飞书","飞梳":"飞书","访答":"访达"}
_last_open=(0,None)
_PREFIX = r"(?:(?:嗯|呃|好|可以|那|你|再|去|请|麻烦|帮我|给我|能不能|能帮我|可不可以|能不能帮我|把|一下)[，,]*)*"
_APP = "(?P<app>"+"|".join(_APPS)+")"
_END = r"(?:一下|吧|啊|呀|嘛|好吗|可以吗|行吗)*"
_OPEN = re.compile(_PREFIX+r"(?:打开|开启|启动|切换到|切到|调出|点开)(?:一下)?(?:桌面上?的|系统自带的)?"+_APP+
                   r"(?:客户端|应用端|应用|软件|窗口)?"+_END+"$")
_BACK = re.compile(_PREFIX+_APP+r"(?:的)?(?:客户端|应用端|应用|软件|窗口)?(?:给我|帮我)?(?:打开|点开|调出来|切出来)"+_END+"$")
_TARGET = re.compile(_PREFIX+r"(?:在|到|去)?"+_APP+r"(?:的)?(?:窗口|界面|页面)?(?:里面|里|上|中)?[，,]?"
                    r"(?:帮我|给我)?(?:点击|点开|点|按|打开|选中|切到|调到)(?:一下|下)?(?:右上角的?|左上角的?|那个)?"
                    r"(?P<label>搜索|查找|放大镜|消息|通讯录|日历|侧边栏|返回|前进|刷新|播放|暂停)(?:按钮|框|栏|键|图标|界面|那里|页面)?"+_END+"$")
_STATUS = re.compile(r"(?:刚才|刚刚|那条消息|消息|你)?(?:发了吗|发送了吗|发出去了没|发出去了没有|发出去了吗|发了没|发没发|发成功了吗|发出去没|发了没有|看到没有|看到了吗|对方收到了吗|对方看到了吗)$")
_last_send = (0,"")

def clean(text):
    return re.sub(r"\s+","",text.lower()).strip("，,。！？!?~～")

def parse(text):
    s=clean(text)
    if len(s)>60 or "?" in s or (re.search(r"[?？]",text) and not re.search("能不能|可以吗|好吗|行吗|能帮我|可不可以",s)):
        return
    if re.fullmatch(r"(?:嗯|好的?|可以|你|帮我|给我|请|再|麻烦|那|，|,)*(?:打开|切换到|切到|点开)(?:一下)?(?:情应|检疫|剪影|简映|检映|建映|飞说|飞梳|访答)(?:吧|啊|呀)?",s):
        return next((v,"") for k,v in _SOUNDS.items() if k in s)
    for pattern in (_OPEN,_BACK,_TARGET):
        m=pattern.fullmatch(s)
        if m:return _APPS[m['app']],m.groupdict().get("label","")

def sent_line(result):
    if result.get("ok") and result.get("sent"):
        if result.get("seen_in_chat"):
            return "已执行发送，聊天里能看到这条内容。"
        return "已按发送，但没能核实消息是否发出。"
    if result.get("ok") and result.get("sent") is False:
        return "只填好了草稿，还没发。"
    return result.get("line") or "没发成功。"

def remember_send(line):
    global _last_send
    _last_send=(time.monotonic(),line)

def action_kind(text):
    s=clean(text)
    if re.search(r"怎么|如何|为什么|教程|别|不要|不用|能否|有没有|了吗|假如|如果|告诉我|没法|不想|不需要",s):
        return ""
    if re.search("点一下|点击|单击|双击|按一下|点开.{0,10}(按钮|图标)|按.{1,10}等于",s):
        return "click"
    if re.search(r"打开|启动|切换到|切到|调到|点开",s):
        return "open"
    if re.search("帮我|给我|替我|提醒我|发消息|发条消息|设置|调高|调低|搜索|查一下",s):
        return "task"
    return ""

def local(text,gen):
    if _STATUS.fullmatch(clean(text)) and _last_send[1] and time.monotonic()-_last_send[0]<120:
        return _last_send[1]+"我无法确认对方是否已读。"
    global _last_open
    req=parse(text)
    last_at,last_app=_last_open
    _last_open=(0,None)
    if not req and last_app and time.monotonic()-last_at<35:
        t=re.sub(r"^(?:不是|不对|我说的是|我说|是|，|,|那个)+","",clean(text))
        t=re.sub(r"(?:的)?(?:客户端|应用端|软件|那个|啊|呀)$","",t)
        corrected=_SOUNDS.get(t) or _APPS.get(t)
        if corrected==last_app and last_app=="剪映":
            req=(corrected,"")
        elif corrected and re.search("我说|不是|不对",text):
            req=(corrected,"")
        elif last_app=="飞书" and t in ("调到消息那里","切到消息","切到消息那里","打开消息界面","点消息"):
            req=(last_app,"消息")
    if not req:return
    app,label=req
    if not config.plugin_on("mac"):return
    mac=tools.plugin("mac")
    if not mac or mac._fresh_web():return
    control=tools.plugin("anyapp") if label else None
    if label and not control:return
    if label and control._gate():return "当前窗口操作已暂停，这次没有点击。"
    if mac.ALIASES.get(app.lower(),app).lower() not in mac._apps():
        return
    if gen!=tools.CTX.gen():return ""
    tools.SAID.append((time.time(),text))
    del tools.SAID[:-80]
    name="open_app" if not label else "screen_click"
    args={"name":app} if not label else {"app":app,"text":label}
    try:
        if not label:
            result=mac.open_app(**args)
        elif app=="访达" and label in ("搜索","查找","放大镜"):
            name="finder_search"
            result=control.finder_search(gen)
        else:
            result=control.screen_click(**args)
    except Exception as exc:
        result={"ok":False,"error":type(exc).__name__}
    memory.log_work(name,args,{k:result[k] for k in ("ok","error","needs_confirmation") if k in result})
    if result.get("needs_confirmation"):return result["ask_line"]
    if result.get("line"):return result["line"]
    if result.get("ok"):
        if not label:_last_open=(time.monotonic(),app)
        return f"已点击{app}里的{label}。" if label else f"已打开{app}。"
    err=str(result.get("error",""))
    if "辅助功能" in err:return "没有辅助功能权限，没能操作窗口。"
    if "no window" in err:return f"{app}没有可操作的窗口，没能点击。"
    if not label:return f"打开{app}失败了。"
    return f"没能在{app}里点到{label}。"
