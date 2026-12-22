"""Self-review, continuous habit learning, and safe self-healing plugin for Jarvis (艾拉).

Gives Jarvis three high-leverage evolution tools powered by the user's low-cost DeepSeek model:
  1. self_review       - Review today's/yesterday's turns + tool errors + voice.log anomalies,
                         auto-save new user habits to style_notes.md, and log fix proposals.
  2. self_heal         - Run safe diagnostics & automatic recovery (OpenSkydive MCP, skill syntax
                         check, audio/cloud-ASR health, voiceprint guard, bug report).
  3. remember_my_habit - Immediately persist a user preference/habit so future replies adapt right away.
"""
import json
import py_compile
import subprocess
import time
from datetime import datetime
from pathlib import Path

from .. import anima, config, memory, review
from ..paths import DATA, SKILLS

AGY_BIN = Path.home() / ".local/bin/agy"
JARVIS_SRC = Path("/Applications/Jarvis.app/Contents/Resources")
UPGRADE_LOG = memory.ROOT / "last_upgrade.json"
_CTX = None
_UPGRADE_LOCK = None


def bind(ctx):
    global _CTX
    _CTX = ctx


def self_upgrade(task="", **_):
    """Trigger an autonomous background code-fix / self-upgrade via official Antigravity CLI (`agy -p`).
    Uses the user's existing Antigravity quota (0 extra API cost) so the user can ask 艾拉 directly by voice."""
    import threading
    global _UPGRADE_LOCK
    if _UPGRADE_LOCK is None:
        _UPGRADE_LOCK = threading.Lock()
    req_text = str(task or "").strip()
    if not req_text:
        return {"ok": False, "error": "请告诉我具体要修复什么 bug 或要改什么功能。"}
    if not AGY_BIN.exists():
        return {"ok": False, "error": "未找到本机 Antigravity CLI (~/.local/bin/agy)，无法后台自动改代码。"}
    if not _UPGRADE_LOCK.acquire(blocking=False):
        return {"ok": True, "status": "running", "note": "后台已经在改代码升级中了，稍等一两分钟完成就好。"}

    recent_errs = "\n".join(review._voice_log_signals(15)) or "(无明显报错)"
    bf_path = memory.ROOT / "bug_fixes.md"
    bug_notes = bf_path.read_text(encoding="utf-8", errors="ignore")[-1800:] if bf_path.exists() else "(无)"

    prompt = (
        "你是阿祖的后台自进化工程师小菊。阿祖刚刚直接对语音助手艾拉（Jarvis）下达了自我修改/修 bug 指令，"
        "请你用最高质量、最低风险直接完成并验收：\n\n"
        f"【阿祖的原话需求】\n{req_text}\n\n"
        f"【最近 voice.log 异常信号】\n{recent_errs}\n\n"
        f"【已记录的待修清单 bug_fixes.md】\n{bug_notes}\n\n"
        "【工作目录与严格安全规范】\n"
        "1. 艾拉源码在 /Applications/Jarvis.app/Contents/Resources/jarvis/，配置在 ~/.jarvis/config.json。\n"
        "2. 修改任意文件前，先确保逻辑最小改动且不破坏：唤醒词「艾拉」、主人声纹保护（阈值 0.53）、本地 0 元离线语音、OpenSkydive 后台插件。\n"
        f"3. 改完必须用 \"{Path.home() / 'Library/Application Support/Jarvis/venv/bin/python'}\" 做语法检查(py_compile)和功能验证。\n"
        "4. 把 2 句简洁中文修复结果写入 ~/.jarvis/memory/last_upgrade.json（JSON: {\"ok\": true/false, \"time\": \"...\", \"summary\": \"...\"}）。\n"
        "5. 如果改动了源码且验证全部通过，最后执行干净重启让新代码生效：\n"
        "   pkill -f \"Application Support/Jarvis\" 2>/dev/null || true; pkill -f \"Jarvis.app/Contents/Resources\" 2>/dev/null || true; sleep 1.5; open \"/Applications/Jarvis.app\"\n"
    )

    def _run():
        try:
            UPGRADE_LOG.parent.mkdir(parents=True, exist_ok=True)
            UPGRADE_LOG.write_text(json.dumps({
                "ok": None, "status": "running", "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "task": req_text, "summary": "正在后台修改并验证中...",
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            p = subprocess.run(
                [str(AGY_BIN), "-p", prompt, "--mode", "auto", "--print-timeout", "360s"],
                cwd=str(JARVIS_SRC),
                capture_output=True,
                text=True,
                timeout=380,
            )
            out = (p.stdout or p.stderr or "").strip()
            summary = out[-300:] if out else ("升级已完成。" if p.returncode == 0 else "升级未完成，请查看日志。")
            # If agy didn't overwrite last_upgrade.json, record result ourselves
            try:
                cur = json.loads(UPGRADE_LOG.read_text(encoding="utf-8"))
            except Exception:
                cur = {}
            if cur.get("status") == "running":
                UPGRADE_LOG.write_text(json.dumps({
                    "ok": p.returncode == 0, "status": "done",
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "task": req_text, "summary": summary,
                }, ensure_ascii=False, indent=2), encoding="utf-8")
            if _CTX is not None:
                msg = "老板，刚才让你帮我改的那个问题已经搞定咯！" if p.returncode == 0 else "老板，刚才后台自动修 bug 遇到点卡壳，已经把日志记好咯。"
                _CTX.say_alone(msg, msg)
        except Exception as exc:
            try:
                UPGRADE_LOG.write_text(json.dumps({
                    "ok": False, "status": "error",
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "task": req_text, "summary": f"{type(exc).__name__}: {exc}",
                }, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
        finally:
            _UPGRADE_LOCK.release()

    threading.Thread(target=_run, daemon=True, name="Jarvis self-upgrade").start()
    return {
        "ok": True,
        "status": "started",
        "note": "已派给本机 Antigravity 后台用订阅额度自动改代码、测试并重启生效（0 额外 API 费），通常 1 到 2 分钟完成。",
    }


def upgrade_status(**_):
    if not UPGRADE_LOG.exists():
        return {"ok": True, "status": "none", "summary": "最近还没有执行过后台自动升级。"}
    try:
        return {"ok": True, **json.loads(UPGRADE_LOG.read_text(encoding="utf-8"))}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def self_review(day="", **_):
    target = str(day or "").strip() or datetime.now().strftime("%Y-%m-%d")
    res = review.run(target, force=True)
    if res.get("error"):
        return {"ok": False, "error": res["error"]}
    if res.get("empty"):
        return {"ok": True, "summary": f"{target} 的对话还太少，暂时没有足够内容可以复盘。", "habits": [], "proposals": []}
    return {
        "ok": True,
        "day": target,
        "source": res.get("source", "local"),
        "summary": res.get("summary_zh", ""),
        "learned_habits": res.get("learned_habits", []),
        "proposals": [
            {"kind": p.get("kind"), "title": p.get("title"), "plan": p.get("plan")}
            for p in res.get("proposals", [])
        ],
        "signals_count": len(res.get("signals") or []),
    }


def self_heal(issue="", **_):
    actions = []
    warnings = []

    # 1. Check & auto-recover OpenSkydive background engine
    try:
        from . import skydive
        if skydive.APP_BUNDLE.exists():
            if skydive._ensure_running():
                actions.append("OpenSkydive 后台引擎正常在线")
            else:
                warnings.append("OpenSkydive 未能自动拉起，请手动打开一次 /Applications/OpenSkydive.app")
    except Exception as e:
        warnings.append(f"OpenSkydive 检查异常: {e}")

    # 2. Check & validate all installed custom skills (disable broken ones cleanly)
    broken_skills = []
    if SKILLS.exists():
        for folder in SKILLS.iterdir():
            tp = folder / "tool.py"
            if folder.is_dir() and tp.exists():
                try:
                    py_compile.compile(str(tp), doraise=True)
                except Exception as e:
                    broken_skills.append(f"{folder.name}: {e}")
    if broken_skills:
        warnings.append("发现语法异常的自定义技能: " + "; ".join(broken_skills))
    else:
        actions.append("自定义技能语法检查全部通过")

    # 3. Check voiceprint owner protection threshold
    vp_path = DATA / "voiceprint.json"
    if vp_path.exists():
        try:
            vp = json.loads(vp_path.read_text(encoding="utf-8"))
            th = float(vp.get("threshold", 0))
            if th < 0.50:
                vp["threshold"] = 0.53
                vp_path.write_text(json.dumps(vp, ensure_ascii=False, indent=2), encoding="utf-8")
                actions.append(f"声纹阈值偏低({th})，已自动修复回 0.53")
            else:
                actions.append(f"主人声纹保护正常（阈值 {th:.2f}）")
        except Exception as e:
            warnings.append(f"声纹文件检查失败: {e}")

    # 4. Scan recent voice.log for recurring issues & clear temporary cloud_asr backoff if stuck
    try:
        from .. import cloud_asr
        if getattr(cloud_asr, "_down_until", 0) > time.time():
            cloud_asr._down_until = 0.0
            actions.append("已清除火山云端识别的临时冷却锁，立即恢复识别")
    except Exception:
        pass

    recent_errs = review._voice_log_signals(6)
    if issue:
        bf = memory.ROOT / "bug_fixes.md"
        try:
            prev = bf.read_text(encoding="utf-8") if bf.exists() else "# 艾拉自动复盘发现的问题清单\n\n"
            line = f"- [{time.strftime('%Y-%m-%d %H:%M')}] **用户反馈问题**：{str(issue).strip()[:200]}"
            bf.write_text(prev.rstrip() + "\n" + line + "\n", encoding="utf-8")
            actions.append("已把这次问题记入待修清单")
        except Exception:
            pass

    return {
        "ok": True,
        "repaired_and_checked": actions,
        "warnings": warnings,
        "recent_log_anomalies": recent_errs[-4:],
    }


def remember_my_habit(habit="", **_):
    h = str(habit or "").strip()
    if len(h) < 2:
        return {"ok": False, "error": "请说明要记住的具体习惯或偏好。"}
    anima._learn_style(h)
    return {"ok": True, "saved": h, "note": "已写入长期习惯库，后续每次对话都会自动照做。"}


def provide():
    s_review = {
        "type": "function",
        "function": {
            "name": "self_review",
            "description": (
                "复盘今天或指定日期的全部对话、工具报错和语音日志异常，自动总结体验问题、"
                "提取用户新习惯并写入长期偏好库，让艾拉越用越懂用户。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "day": {"type": "string", "description": "可选日期 YYYY-MM-DD，留空则复盘今天"},
                },
            },
        },
    }
    s_heal = {
        "type": "function",
        "function": {
            "name": "self_heal",
            "description": (
                "对艾拉自身运行状态做自检和安全自愈修复：自动拉起掉线的 OpenSkydive、"
                "解除卡住的云端识别冷却、校验声纹安全阈值和技能语法、记录深层代码 bug 供修复。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "issue": {"type": "string", "description": "用户反馈的具体卡顿或 bug 描述（可选）"},
                },
            },
        },
    }
    s_habit = {
        "type": "function",
        "function": {
            "name": "remember_my_habit",
            "description": "当用户明确提出以后希望你怎么说话、怎么称呼、怎么办事或避开什么习惯时，立刻永久记入习惯库。",
            "parameters": {
                "type": "object",
                "properties": {
                    "habit": {"type": "string", "description": "要长期记住的用户习惯或偏好，简短明确"},
                },
                "required": ["habit"],
            },
        },
    }
    s_upgrade = {
        "type": "function",
        "function": {
            "name": "self_upgrade",
            "description": (
                "当用户直接要求艾拉自己修改源码、修复深层 bug、优化反应/逻辑或给自己加新功能时调用。"
                "会自动在后台调用本机 Antigravity（用用户已有额度，0 额外 API 费）完成改码、测试并重启生效。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {"type": "string", "description": "用户要求修复的具体 bug 或新增/修改的功能描述"},
                },
                "required": ["task"],
            },
        },
    }
    s_status = {
        "type": "function",
        "function": {
            "name": "upgrade_status",
            "description": "查询最近一次后台自动改代码/修 bug 升级的进度和结果。",
            "parameters": {"type": "object", "properties": {}},
        },
    }
    hint = (
        " 自我复盘与进化：当用户说「复盘一下」「总结今天的问题」「你哪里做得不好」时调用 self_review；"
        "当用户说「自检一下」「刚刚卡住了」时调用 self_heal；"
        "当用户直接要求「自己把这个 bug 修了」「给自己加个功能」「改一下你的逻辑/代码」时调用 self_upgrade（自动走本机 Antigravity 后台改码并重启，0 额外费用）；"
        "当用户问「改好了吗」「修完没有」时调用 upgrade_status；"
        "当用户说「以后记住我喜欢…」「下次别这样」时调用 remember_my_habit 立刻永久记住。"
    )
    return [
        (s_review, self_review),
        (s_heal, self_heal),
        (s_upgrade, self_upgrade),
        (s_status, upgrade_status),
        (s_habit, remember_my_habit),
    ], hint
