import base64
import ctypes
import datetime
import io
import json
import os
import re
import time

import httpx
import mss
from openai import AsyncOpenAI
from PIL import Image

_state = {
    "last_gray": None,
    "last_speak_at": time.time() - 40.0,
    "last_plugin_speak_at": 0.0,
    "next_idle_check_at": time.time() + 25.0,
    "last_user_spoke_at": time.time(),
    "unanswered_count": 0,
    "pace_mode": "normal",          # quiet | normal | lively
    "mute_until": 0.0,
    "last_idle_topic": "",
    "focus_proc": "",
    "focus_title": "",
    "focus_since": time.time(),
    "recent_switch_hint": "",       # 刚结束长时间软件切换时的破冰线索
    "was_afk": False,               # 是否处于离开座位状态
    "afk_started_at": 0.0,
    "low_battery_warned": False,    # 笔记本低电量提醒防重复
    "last_stardew_loc": "",
    "last_npc_sig": "",
    "low_stamina_warned": False,
    "late_night_warned_key": "",
    "voice_chat_busy": False,
}

COOLDOWN_SECONDS = 12.0
PLUGIN_COOLDOWN_SECONDS = 5.0
MAP_CHAT_COOLDOWN = 14.0
AFK_THRESHOLD_SECONDS = 300.0       # 5 分钟不动键鼠视为离开座位
MIN_DIFF_RATIO = 0.022

STARDEW_LOC_CN = {
    "Farm": "农场", "FarmHouse": "家里", "BusStop": "巴士站",
    "Town": "鹈鹕镇广场", "SeedShop": "皮埃尔杂货店", "Saloon": "星之果实餐吧",
    "Beach": "海滩", "Mountain": "深山", "Mine": "矿井入口",
    "Forest": "煤矿森林", "Blacksmith": "铁匠铺", "JojaMart": "Joja超市",
    "Woods": "秘密森林", "Hospital": "诊所", "ScienceHouse": "罗宾木匠铺",
    "AnimalShop": "玛妮牧场", "CommunityCenter": "社区中心",
}

# 会议/通话软件：前台命中时绝对免打扰，防止社死
MEETING_PROCESSES = {
    "wemeetapp.exe", "zoom.exe", "teams.exe", "ms-teams.exe",
    "voovmeeting.exe", "obs64.exe",
}
MEETING_TITLE_KEYWORDS = ("腾讯会议", "zoom meeting", "语音通话", "视频通话", "正在会议中")

IGNORE_VISION_PROCESSES = {
    "gemini.exe", "code.exe", "cursor.exe", "pycharm64.exe", "idea64.exe",
    "devenv.exe", "windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe",
    "conhost.exe", "explorer.exe", "electron.exe", "wechat.exe", "weixin.exe",
    "qq.exe", "tim.exe", "dingtalk.exe", "feishu.exe", "notepad.exe",
    "notepad++.exe", "taskmgr.exe", "searchhost.exe", "shellexperiencehost.exe",
    "applicationframehost.exe", "winword.exe", "wps.exe", "powerpnt.exe", "excel.exe",
}

BROWSER_PROCESSES = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "arc.exe"}
BROWSER_ALLOW_KEYWORDS = (
    "bilibili", "哔哩哔哩", "斗鱼", "虎牙", "twitch", "youtube",
    "云游戏", "4399", "poki", "steam", "星露谷", "原神", "minecraft",
)


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


def get_idle_seconds() -> float:
    """Windows 原生 API：获取键鼠闲置秒数（不读取具体按键，零隐私风险）"""
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick = ctypes.windll.kernel32.GetTickCount()
            elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
            return elapsed_ms / 1000.0
    except Exception:
        pass
    return 0.0


def get_battery_status() -> tuple[bool, int]:
    """返回 (是否未插电, 电量百分比)；台式机或未知返回 (False, 100)"""
    try:
        st = _SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            pct = int(st.BatteryLifePercent) & 0xFF
            on_battery = (int(st.ACLineStatus) == 0)
            if pct <= 100:
                return on_battery, pct
    except Exception:
        pass
    return False, 100


def _is_in_meeting(proc: str, title: str) -> bool:
    p = (proc or "").lower()
    t = (title or "").lower()
    if p in MEETING_PROCESSES:
        return True
    return any(k in t for k in MEETING_TITLE_KEYWORDS)


def notify_user_spoke(user_text: str = "") -> None:
    """用户开口说话时调用：清零已读不回计数，恢复自然互动节奏"""
    now = time.time()
    _state["unanswered_count"] = 0
    _state["last_user_spoke_at"] = now
    _state["last_speak_at"] = now
    if now >= _state["mute_until"] and _state["next_idle_check_at"] > now + 120.0:
        _state["next_idle_check_at"] = now + 90.0


def set_chat_pace(mode: str = "normal", mute_minutes: float = 0.0) -> str:
    """大模型语音调频工具"""
    now = time.time()
    mode = (mode or "normal").strip().lower()
    if mode not in {"quiet", "normal", "lively"}:
        mode = "normal"
    _state["pace_mode"] = mode

    mins = 0.0
    try:
        mins = max(0.0, float(mute_minutes or 0.0))
    except Exception:
        mins = 0.0

    if mins > 0:
        _state["mute_until"] = now + mins * 60.0
        _state["next_idle_check_at"] = _state["mute_until"]
    else:
        _state["mute_until"] = 0.0
        gap = 45.0 if mode == "lively" else (90.0 if mode == "normal" else 300.0)
        _state["next_idle_check_at"] = now + gap

    print(f">>> [社交节奏已切换] mode={mode}, mute_minutes={mins}", flush=True)
    return json.dumps(
        {"ok": True, "mode": mode, "mute_minutes": mins, "msg": f"已切换为 {mode} 模式" + (f"，免打扰 {int(mins)} 分钟" if mins > 0 else "")},
        ensure_ascii=False,
    )


def get_foreground_window_info() -> tuple[str, str]:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "", ""

        length = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value.strip()

        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = ""
        if pid.value:
            h_proc = kernel32.OpenProcess(0x1000, False, pid.value)
            if h_proc:
                try:
                    exe_buf = ctypes.create_unicode_buffer(512)
                    size = ctypes.c_ulong(512)
                    if kernel32.QueryFullProcessImageNameW(h_proc, 0, exe_buf, ctypes.byref(size)):
                        proc_name = os.path.basename(exe_buf.value)
                finally:
                    kernel32.CloseHandle(h_proc)
        return proc_name, title
    except Exception:
        return "", ""


def _update_focus_tracker(proc: str, title: str, now: float) -> int:
    """追踪专注时长 + 捕捉“刚结束长时间任务切换窗口”的破冰瞬间"""
    p = (proc or "").lower()
    if p != _state["focus_proc"]:
        prev_mins = int((now - _state["focus_since"]) // 60)
        prev_name = _state["focus_title"][:24] or _state["focus_proc"]
        if prev_name and prev_mins >= 15 and p:
            _state["recent_switch_hint"] = f"刚结束了持续 {prev_mins} 分钟的【{prev_name}】，切换到【{title[:24] or proc}】"
            # 切窗口破冰：提前 10 秒触发一次节奏评估
            if now >= _state["mute_until"]:
                _state["next_idle_check_at"] = min(_state["next_idle_check_at"], now + 10.0)
        _state["focus_proc"] = p
        _state["focus_title"] = title
        _state["focus_since"] = now
    else:
        if title:
            _state["focus_title"] = title
    return max(0, int((now - _state["focus_since"]) // 60))


def _is_watchable_vision_window(proc_name: str, title: str) -> bool:
    p = (proc_name or "").lower()
    t = (title or "").lower()
    if not p and not t:
        return False
    if p in IGNORE_VISION_PROCESSES:
        return False
    if "deskmate" in t or "gemini" in t:
        return False
    if p in BROWSER_PROCESSES:
        return any(k in t for k in BROWSER_ALLOW_KEYWORDS)
    return True


def _parse_stardew_time(val) -> int:
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        digits = re.sub(r"\D", "", val)
        if digits:
            try:
                return int(digits)
            except Exception:
                return 0
    return 0


def _time_period_cn() -> str:
    h = datetime.datetime.now().hour
    if 5 <= h < 9:
        return "清晨"
    if 9 <= h < 12:
        return "上午"
    if 12 <= h < 14:
        return "中午饭点"
    if 14 <= h < 18:
        return "下午"
    if 18 <= h < 22:
        return "晚上"
    return "深夜"


def get_vlm_client(prefer_fast: bool = False) -> tuple[AsyncOpenAI | None, str]:
    api_key = os.getenv("VLM_API_KEY", "").strip()
    base_url = os.getenv("VLM_BASE_URL", "https://api.siliconflow.cn/v1").strip()
    default_model = os.getenv("VLM_MODEL", "Qwen/Qwen3-VL-8B-Instruct").strip()
    model = (os.getenv("GAME_VISION_MODEL", "").strip() or default_model) if prefer_fast else default_model
    if not api_key or api_key.startswith("把刚才复制"):
        return None, model
    return AsyncOpenAI(api_key=api_key, base_url=base_url), model


def _get_pacing_llm_client() -> tuple[AsyncOpenAI | None, str]:
    api_key = (os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
    base_url = (os.getenv("LLM_BASE_URL") or os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").strip()
    model = (os.getenv("LLM_MODEL") or os.getenv("DEEPSEEK_MODEL") or "deepseek-chat").strip()
    if not api_key:
        return None, model
    return AsyncOpenAI(api_key=api_key, base_url=base_url), model


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def set_voice_chat_busy(busy: bool) -> None:
    _state["voice_chat_busy"] = bool(busy)


def _get_foreground_window_rect() -> dict | None:
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return None
        r = _RECT()
        if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        w, h = r.right - r.left, r.bottom - r.top
        if w >= 320 and h >= 220:
            return {"left": max(0, r.left), "top": max(0, r.top), "width": w, "height": h}
    except Exception:
        pass
    return None


def capture_screen(max_width: int = 1280, quality: int = 82, active_window_only: bool = True) -> tuple[str, bytes]:
    with mss.mss() as sct:
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        region = monitor
        if active_window_only:
            wr = _get_foreground_window_rect()
            if wr:
                left = max(monitor["left"], wr["left"])
                top = max(monitor["top"], wr["top"])
                right = min(monitor["left"] + monitor["width"], wr["left"] + wr["width"])
                bottom = min(monitor["top"] + monitor["height"], wr["top"] + wr["height"])
                if right - left >= 320 and bottom - top >= 220:
                    region = {"left": left, "top": top, "width": right - left, "height": bottom - top}
        raw = sct.grab(region)
        img = Image.frombytes("RGB", raw.size, raw.rgb)

    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, int(img.height * ratio)), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    gray_bytes = img.convert("L").resize((64, 36)).tobytes()
    return b64, gray_bytes


def calc_frame_diff(prev: bytes | None, curr: bytes) -> float:
    if prev is None or len(prev) != len(curr):
        return 1.0
    total = sum(abs(a - b) for a, b in zip(prev, curr))
    return total / (len(curr) * 255.0)


def _parse_json(text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {}


async def _poll_stardew_bridge(now: float) -> tuple[bool, dict | None, dict | None]:
    """通道 A：0.02s 星露谷底层直连（小脑反射 + NPC捧哏 + 切图碎碎念）"""
    try:
        async with httpx.AsyncClient(timeout=0.25) as client:
            events_list = []
            try:
                r_ev = await client.get("http://127.0.0.1:8765/events")
                if r_ev.status_code == 200:
                    d_ev = r_ev.json()
                    if isinstance(d_ev, dict) and isinstance(d_ev.get("events"), list):
                        events_list = d_ev["events"]
            except Exception:
                pass

            r_st = await client.get("http://127.0.0.1:8765/state")
            if r_st.status_code != 200:
                return False, None, None
            state_data = r_st.json() if isinstance(r_st.json(), dict) else {}

            loc = str(state_data.get("location") or state_data.get("map") or "").strip()
            loc_cn = STARDEW_LOC_CN.get(loc, loc or "星露谷")
            stamina = state_data.get("stamina")
            game_time = _parse_stardew_time(state_data.get("time"))
            day_key = f"{state_data.get('season', '')}_{state_data.get('day', '')}"

            if isinstance(stamina, (int, float)):
                if stamina >= 35:
                    _state["low_stamina_warned"] = False
                elif stamina < 20 and not _state["low_stamina_warned"]:
                    _state["low_stamina_warned"] = True
                    try:
                        await client.post("http://127.0.0.1:8765/stop")
                    except Exception:
                        pass
                    return True, {
                        "has_event": True,
                        "event": "danger",
                        "fact": f"【小脑反射】《星露谷物语》玩家体力只剩 {int(stamina)}，你已自动帮他停下手里的活，快俏皮关心一句别累晕扣钱。",
                    }, state_data

            if game_time >= 2330 and loc.lower() != "farmhouse":
                if _state["late_night_warned_key"] != day_key:
                    _state["late_night_warned_key"] = day_key
                    return True, {
                        "has_event": True,
                        "event": "danger",
                        "fact": f"【小脑反射】《星露谷物语》已经晚上 {game_time // 100}:{game_time % 100:02d} 了，玩家还在{loc_cn}没回家，快催他赶紧回家睡觉不然要晕倒扣钱！",
                    }, state_data

            npc_speaker, npc_text = "", ""
            for ev in reversed(events_list):
                if isinstance(ev, dict) and ev.get("type") == "npc_dialogue":
                    npc_speaker = str(ev.get("speaker") or "NPC").strip()
                    npc_text = str(ev.get("text") or "").strip()
                    break
            if not npc_text:
                last_dlg = state_data.get("last_npc_dialogue")
                if isinstance(last_dlg, dict):
                    npc_speaker = str(last_dlg.get("speaker") or "NPC").strip()
                    npc_text = str(last_dlg.get("text") or "").strip()
                elif isinstance(last_dlg, str) and last_dlg.strip():
                    npc_speaker = "NPC"
                    npc_text = last_dlg.strip()

            if npc_text:
                sig = f"{npc_speaker}:{npc_text[:40]}"
                if sig != _state["last_npc_sig"]:
                    _state["last_npc_sig"] = sig
                    return True, {
                        "has_event": True,
                        "event": "dialogue",
                        "fact": f"《星露谷物语》NPC【{npc_speaker}】刚对玩家说：「{npc_text[:70]}」。请顺着这句话皮一下、吐槽或奉承一下玩家（1-2句，自然口语）。",
                    }, state_data

            if events_list:
                ev = events_list[-1]
                if isinstance(ev, dict) and ev.get("type") != "npc_dialogue":
                    summary = ev.get("fact") or ev.get("message") or json.dumps(ev, ensure_ascii=False)
                    return True, {
                        "has_event": True,
                        "event": ev.get("type", "highlight"),
                        "fact": f"《星露谷物语》实时进展：{summary[:80]}（顺口邀个功或唠一句）",
                    }, state_data

            prev_loc = _state["last_stardew_loc"]
            if loc:
                _state["last_stardew_loc"] = loc
            if prev_loc and loc and loc != prev_loc and (now - _state["last_plugin_speak_at"] >= MAP_CHAT_COOLDOWN):
                prev_cn = STARDEW_LOC_CN.get(prev_loc, prev_loc)
                return True, {
                    "has_event": True,
                    "event": "highlight",
                    "fact": f"《星露谷物语》当前游戏内时间是 {game_time // 100}:{game_time % 100:02d}（严禁看错早晚），玩家刚从【{prev_cn}】走到了【{loc_cn}】，请像坐在旁边的朋友一样随口念叨一句碎碎念（15-30字，自然有趣）。",
                }, state_data

            return True, None, state_data
    except Exception:
        return False, None, None


async def _llm_decide_idle_chat(proc: str, title: str, stardew_state: dict | None, focus_mins: int, idle_sec: float, now: float) -> dict | None:
    """通道 C：面向所有普通用户的通用多维感知 + 大模型自适应社交节奏"""
    if now < _state["mute_until"]:
        return None
    if now < _state["next_idle_check_at"]:
        return None
    if now - _state["last_speak_at"] < 40.0:
        return None

    unanswered = _state["unanswered_count"]
    mode = _state["pace_mode"]
    if unanswered >= 3:
        _state["next_idle_check_at"] = now + 900.0
        print(">>> [社交节奏] 连续 3 次未回复，自动进入 15 分钟安静陪伴模式", flush=True)
        return None

    period = _time_period_cn()
    since_user = int(now - _state["last_user_spoke_at"])
    switch_hint = _state["recent_switch_hint"]
    stardew_brief = ""
    if stardew_state and ("stardew" in (proc or "").lower() or "stardew" in (title or "").lower()):
        loc = STARDEW_LOC_CN.get(str(stardew_state.get("location") or ""), "农场")
        stardew_brief = f"星露谷状态: 地点={loc}, 金币={stardew_state.get('money', '')}, 体力={stardew_state.get('stamina', '')}"

    client, model = _get_pacing_llm_client()
    should_speak = False
    wait_sec = 180
    topic = ""
    reason = "本地默认节拍"

    if client is not None:
        prompt = (
            "你是桌面虚拟伙伴“大肥鱼”的社交情商大脑，服务对象是各种普通电脑用户（写文档/做PPT/修图/剪视频/看剧/逛网页/打游戏等）。\n"
            f"- 当前时段：{period}\n"
            f"- 用户前台窗口：{proc or '桌面'} | {title[:40] or '无'}\n"
            f"- 当前窗口连续停留：{focus_mins} 分钟\n"
            f"- 键鼠闲置时间：{int(idle_sec)} 秒（越大越像在看视频或发呆，越小越像在专注打字/操作）\n"
            f"- 距用户上次跟你说话：{since_user} 秒\n"
            f"- 连续主动搭话但用户没回的次数：{unanswered} 次\n"
            f"- 当前节奏偏好：{mode}（quiet=少打扰, normal=自然适中, lively=爱唠嗑）\n"
            f"- 上次主动聊的话题：{_state['last_idle_topic'] or '无'}\n"
            f"{('- 刚刚发生的窗口切换：' + switch_hint) if switch_hint else ''}\n"
            f"{('- ' + stardew_brief) if stardew_brief else ''}\n\n"
            "判断规则：\n"
            "1. 如果用户在专注办公/写文档/修图/剪辑/写代码，且已读不回>=1次，优先 should_speak=false 并拉长间隔(240~540秒)；若刚切窗口破冰或连续专注>30分钟，可轻声关心一次。\n"
            "2. 如果用户在看长视频/追剧（键鼠很久不动且在视频站），尽量少打断。\n"
            "3. 如果用户在打游戏、逛轻松网页、或刚结束长时间任务切出来，且 unanswered=0，可以自然搭话。\n"
            "4. 严禁重复上次聊过的话题。\n"
            '只输出纯 JSON：{"should_speak": true或false, "next_wait_seconds": 60到600的整数, "topic": "如果开口，一句话说明聊什么角度(25字内)", "reason": "简短理由"}'
        )
        try:
            resp = await client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=110,
                temperature=0.4,
            )
            parsed = _parse_json(resp.choices[0].message.content or "")
            should_speak = bool(parsed.get("should_speak", False))
            wait_sec = int(parsed.get("next_wait_seconds", 180))
            topic = str(parsed.get("topic") or "").strip()
            reason = str(parsed.get("reason") or "").strip()
        except Exception as e:
            print(f">>> [社交节奏决策异常，降级本地] {e}", flush=True)
            should_speak = (unanswered == 0)
            wait_sec = 180 if unanswered == 0 else 360

    min_gap = 45 if mode == "lively" else (75 if mode == "normal" else 300)
    max_gap = 240 if mode == "lively" else (600 if mode == "normal" else 1200)
    if unanswered == 1:
        min_gap = max(min_gap, 180)
    elif unanswered == 2:
        min_gap = max(min_gap, 420)
    wait_sec = max(min_gap, min(max_gap, wait_sec))
    _state["next_idle_check_at"] = now + wait_sec

    if not should_speak:
        print(f">>> [社交节奏 | 选择静默 | 下次 {wait_sec}s] {reason}", flush=True)
        return None

    _state["unanswered_count"] += 1
    _state["last_speak_at"] = now
    _state["last_idle_topic"] = topic or f"{period}-{proc}"
    _state["recent_switch_hint"] = ""
    print(f">>> [社交节奏 | 主动搭话 | 下次 {wait_sec}s] {reason} | 角度: {topic}", flush=True)

    fact = (
        f"【自适应主动搭话】当前是{period}，用户在【{title[:35] or proc or '桌面'}】已停留 {focus_mins} 分钟。"
        f"{(switch_hint + '。') if switch_hint else ''}"
        f"{(stardew_brief + '。') if stardew_brief else ''}"
        f"建议切入点：{topic or '轻松打个招呼或关心一下'}。"
        "请像坐在身边的真人朋友一样自然说 1~2 句（别像客服、别提自己是AI）。"
    )
    return {"has_event": True, "event": "idle_chat", "fact": fact}


async def inspect_screen_facts(question: str) -> str:
    """主动看屏：高清 1280px 截图 + 注入前台窗口名"""
    client, model = get_vlm_client(prefer_fast=False)
    if client is None:
        return json.dumps({"ok": False, "msg": "未配置 VLM_API_KEY"}, ensure_ascii=False)

    proc, title = get_foreground_window_info()
    t0 = time.time()
    b64, _ = capture_screen(max_width=1280, quality=84)
    try:
        resp = await client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"当前前台窗口：进程={proc or '未知'} | 标题={title or '未知'}\n"
                                f"用户问题：{question}\n"
                                "请只输出紧凑 JSON（严禁胡编未在图中出现的文字或游戏名）："
                                '{"app_or_game":"真实软件或游戏名","scene":"当前画面内容","key_text":"能看清的关键文字/道具名/报错/对话","detail":"直接回答用户问题的具体观察"}'
                            ),
                        },
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }
            ],
            max_tokens=220,
            temperature=0.15,
        )
        facts = (resp.choices[0].message.content or "").strip()
        print(f">>> [眼睛提取事实 {time.time() - t0:.2f}s | {proc}] {facts}", flush=True)
        return json.dumps({"ok": True, "window": f"{proc} | {title}", "screen_facts": facts}, ensure_ascii=False)
    except Exception as e:
        print(f">>> [眼睛异常] {e}", flush=True)
        return json.dumps({"ok": False, "msg": f"视觉识别失败：{e}"}, ensure_ascii=False)


async def detect_game_event_fact() -> dict:
    """多维情境感知陪玩：会议避让 + 离开/回归迎宾 + 低电量共鸣 + A(游戏协议) -> B(高清视觉) -> C(自适应节奏)"""
    from gui_agent import _auto_state
    if _auto_state.get("running") or _state.get("voice_chat_busy"):
        return {"has_event": False}

    now = time.time()
    proc, title = get_foreground_window_info()

    # 0. 会议/通话软件绝对免打扰（防社死）
    if _is_in_meeting(proc, title):
        return {"has_event": False}

    # 1. 键鼠离开/回归检测（GetLastInputInfo）
    idle_sec = get_idle_seconds()
    if idle_sec >= AFK_THRESHOLD_SECONDS:
        if not _state["was_afk"]:
            _state["was_afk"] = True
            _state["afk_started_at"] = now - idle_sec
        return {"has_event": False}  # 人不在座位，绝不对着空气说话
    elif _state["was_afk"]:
        away_mins = max(5, int((now - _state["afk_started_at"]) // 60))
        _state["was_afk"] = False
        _state["unanswered_count"] = 0
        if now >= _state["mute_until"]:
            _state["last_speak_at"] = now
            _state["next_idle_check_at"] = now + 150.0
            print(f">>> [回归迎宾] 用户离开约 {away_mins} 分钟后回到电脑前", flush=True)
            return {
                "has_event": True,
                "event": "welcome_back",
                "fact": f"【回归迎宾】用户刚离开电脑大约 {away_mins} 分钟，现在刚坐回来动了鼠标。请亲切俏皮地迎一句“回来啦，刚去干嘛了？”（1-2句，自然有活人感）。",
            }

    # 2. 笔记本低电量体感共鸣（<=20% 且未插电）
    on_battery, pct = get_battery_status()
    if not on_battery or pct >= 30:
        _state["low_battery_warned"] = False
    elif on_battery and pct <= 20 and not _state["low_battery_warned"] and now >= _state["mute_until"]:
        _state["low_battery_warned"] = True
        _state["last_speak_at"] = now
        print(f">>> [体感共鸣] 电量仅剩 {pct}% 且未插电", flush=True)
        return {
            "has_event": True,
            "event": "danger",
            "fact": f"【电脑体感共鸣】用户笔记本没插电源且电量只剩 {pct}% 了！快用角色口吻提醒他插上充电器，别写一半/玩一半突然关机啦。",
        }

    focus_mins = _update_focus_tracker(proc, title, now)

    # 3. 通道 A：星露谷协议桥接
    t_bridge = time.time()
    bridge_alive, plugin_event, stardew_state = await _poll_stardew_bridge(now)
    if plugin_event and (now - _state["last_plugin_speak_at"] >= PLUGIN_COOLDOWN_SECONDS or plugin_event.get("event") == "danger"):
        _state["last_plugin_speak_at"] = now
        _state["last_speak_at"] = now
        print(f">>> [陪玩协议直连 {time.time() - t_bridge:.2f}s] {plugin_event['fact']}", flush=True)
        return plugin_event

    # 4. 通道 B：其他游戏的高清视觉陪玩
    in_stardew_with_bridge = bridge_alive and ("stardew" in proc.lower() or "stardew" in title.lower())
    if (now - _state["last_speak_at"] >= COOLDOWN_SECONDS) and _is_watchable_vision_window(proc, title):
        if not in_stardew_with_bridge or (now - _state["last_speak_at"] >= 28.0):
            client, model = get_vlm_client(prefer_fast=True)
            if client is not None:
                b64, gray = capture_screen(max_width=1280, quality=80)
                diff = calc_frame_diff(_state["last_gray"], gray)
                _state["last_gray"] = gray
                if diff >= MIN_DIFF_RATIO:
                    prompt = (
                        f"当前前台窗口：进程={proc}，标题={title}。\n"
                        "你是游戏陪玩视觉观察员。只根据真实看到的画面，判断此刻有没有值得搭话的游戏动态：\n"
                        "- dialogue：出现NPC对话框、剧情台词、商店/任务弹窗\n"
                        "- danger：血量/体力/蓝量很低、被怪物围攻、角色死亡或操作翻车\n"
                        "- reward：获得新道具/宝箱/抽卡出货/收获作物/升级/胜利结算\n"
                        "- highlight：进入新区域、遇到Boss、钓鱼/战斗/建造等有意思的进展\n"
                        "如果是普通静止桌面、写代码、聊网页，或画面平淡无变化，返回 false；严禁瞎猜游戏名。\n"
                        '只输出纯 JSON：{"has_event": true或false, "event": "dialogue|danger|reward|highlight|none", "fact": "真实游戏名+具体看到了什么（70字以内）"}'
                    )
                    t0 = time.time()
                    try:
                        resp = await client.chat.completions.create(
                            model=model,
                            messages=[
                                {
                                    "role": "user",
                                    "content": [
                                        {"type": "text", "text": prompt},
                                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                                    ],
                                }
                            ],
                            max_tokens=150,
                            temperature=0.15,
                                        )
                        raw = resp.choices[0].message.content or ""
                        parsed = _parse_json(raw)
                        print(f">>> [陪玩眼睛 {time.time() - t0:.2f}s | {proc}] {raw.strip()}", flush=True)
                        if parsed.get("has_event") and parsed.get("fact"):
                            _state["last_speak_at"] = now
                            return {
                                "has_event": True,
                                "event": parsed.get("event", "highlight"),
                                "fact": parsed.get("fact", "").strip(),
                            }
                    except Exception as e:
                        print(f">>> [陪玩眼睛异常] {e}", flush=True)

    # 5. 通道 C：通用多维感知 + 大模型自适应社交节奏
    idle_ev = await _llm_decide_idle_chat(proc, title, stardew_state, focus_mins, idle_sec, now)
    if idle_ev:
        return idle_ev

    return {"has_event": False}


VISION_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "inspect_game_screen",
            "description": "当用户让你看屏幕细节、图片内容，或问刚拿到的游戏装备/道具/奖励有什么用时调用，返回屏幕客观事实。",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "用户想看的具体内容或问题"}
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_chat_pace",
            "description": "当用户嫌你话多、让你安静一会/专心干活别打扰，或者让你多陪他唠嗑/活跃一点时调用，动态调整主动搭话频率。",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["quiet", "normal", "lively"],
                        "description": "quiet=安静少打扰，normal=正常自然，lively=活跃多聊",
                    },
                    "mute_minutes": {
                        "type": "number",
                        "description": "临时静音主动搭话的分钟数（如用户说安静半小时填30，不限时填0）",
                    },
                },
                "required": ["mode"],
            },
        },
    },
]