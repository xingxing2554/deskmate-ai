
def _launch_detached(target: str):
    """通过 explorer.exe 脱离父进程树启动，防止关闭 DeskMate 时连坐关闭已打开的游戏或软件"""
    import subprocess
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(["explorer.exe", str(target)], creationflags=flags, close_fds=True)

import ctypes
import json
import os
import time
import urllib.parse
import webbrowser
from ctypes import wintypes
from pathlib import Path

import psutil
import pyautogui
try:
    import pydirectinput as pdi
except Exception:
    pdi = None

# 常见软件中英文口语别名映射
APP_ALIASES = {
    "vscode": ["visual studio code", "code", "vs code"],
    "微信": ["wechat", "微信"],
    "qq": ["qq", "tencent qq"],
    "网易云": ["网易云音乐", "cloudmusic"],
    "浏览器": ["microsoft edge", "google chrome", "edge", "chrome"],
    "chrome": ["google chrome", "chrome"],
    "edge": ["microsoft edge", "edge"],
    "记事本": ["notepad", "记事本"],
    "计算器": ["calc", "计算器"],
    "画图": ["mspaint", "画图"],
    "终端": ["windows terminal", "powershell", "终端"],
    "资源管理器": ["explorer", "文件资源管理器"],
    "b站": ["bilibili", "哔哩哔哩"],
    "steam": ["steam"],
    "星露谷": ["stardew valley", "星露谷物语"],
    "星露谷物语": ["stardew valley", "星露谷"],
    "我的世界": ["minecraft", "pcl", "hmcl", "我的世界"],
    "死亡细胞": ["dead cells", "死亡细胞"],
}

BUILTIN_APPS = {
    "记事本": "notepad.exe",
    "计算器": "calc.exe",
    "画图": "mspaint.exe",
    "文件资源管理器": "explorer.exe",
    "powershell": "powershell.exe",
    "microsoft edge": "msedge.exe",
}

SITE_SHORTCUTS = {
    "b站": "https://www.bilibili.com",
    "bilibili": "https://www.bilibili.com",
    "哔哩哔哩": "https://www.bilibili.com",
    "github": "https://github.com",
    "百度": "https://www.baidu.com",
    "知乎": "https://www.zhihu.com",
    "抖音": "https://www.douyin.com",
}


def scan_start_menu_apps() -> dict[str, str]:
    registry = dict(BUILTIN_APPS)
    search_dirs = []
    if os.environ.get("ProgramData"):
        search_dirs.append(Path(os.environ["ProgramData"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    if os.environ.get("APPDATA"):
        search_dirs.append(Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    # 同时扫描用户桌面与公共桌面（收录 Steam .url 游戏快捷方式）
    search_dirs.append(Path.home() / "Desktop")
    if os.environ.get("PUBLIC"):
        search_dirs.append(Path(os.environ["PUBLIC"]) / "Desktop")

    skip_words = ("uninstall", "卸载", "help", "帮助", "readme", "官网", "修复")
    for base in search_dirs:
        if not base.exists():
            continue
        for lnk in list(base.rglob("*.lnk")) + list(base.rglob("*.url")):
            stem = lnk.stem.strip()
            low = stem.lower()
            if not stem or any(w in low for w in skip_words):
                continue
            registry.setdefault(low, str(lnk.resolve()))
    return registry


APP_REGISTRY = scan_start_menu_apps()
print(f">>> [PC工具] 已自动扫描开始菜单，收录 {len(APP_REGISTRY)} 个可启动程序")


def _enum_user_windows() -> list[dict]:
    """通过 Windows 原生 API 毫秒级枚举当前所有可见的用户软件窗口（含句柄、进程、标题）"""
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    windows = []
    ignore_titles = {"DeskMate AI", "Program Manager", "Windows 输入体验", "Microsoft Text Input Application", "设置", ""}
    ignore_procs = {"electron.exe", "textinputhost.exe", "shellexperiencehost.exe", "biz_helper.exe"}
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title in ignore_titles:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = ""
        try:
            proc_name = psutil.Process(pid.value).name()
        except Exception:
            pass
        if proc_name.lower() in ignore_procs:
            return True
        windows.append({
            "hwnd": int(hwnd),
            "process": proc_name or "unknown",
            "title": title[:80],
            "minimized": bool(user32.IsIconic(hwnd)),
        })
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(callback), 0)
    except Exception:
        pass
    return windows


def get_active_window_info() -> dict:
    """获取最顶层未最小化的真实前台窗口"""
    for w in _enum_user_windows():
        if not w["minimized"]:
            return {"process": w["process"], "title": w["title"]}
    return {"process": "桌面", "title": "Windows 桌面"}


def list_open_windows() -> dict:
    wins = _enum_user_windows()
    return {
        "count": len(wins),
        "windows": [
            {"process": w["process"], "title": w["title"], "minimized": w["minimized"]}
            for w in wins[:15]
        ],
    }


def _activate_hwnd(hwnd: int):
    """安全将指定窗口置顶激活（兼容 Windows 前台锁限制）"""
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # 发送一次极短 Alt 键信号解除 Windows SetForegroundWindow 限制
    pyautogui.press("alt")
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.15)


def control_window(keyword: str, action: str) -> dict:
    """直接用 Windows API 控制指定程序窗口：切前台/最大化/最小化/全屏看视频"""
    wins = _enum_user_windows()
    if not wins:
        return {"ok": False, "msg": "当前没有检测到已打开的桌面窗口"}

    kw = (keyword or "").strip().lower()
    target = None
    if not kw or kw in ("当前", "这个", "视频", "窗口"):
        # 未指定名字时默认操作当前最顶层的非最小化窗口
        target = next((w for w in wins if not w["minimized"]), wins[0])
    else:
        cands = [kw]
        for k, aliases in APP_ALIASES.items():
            if kw == k or kw in aliases or k in kw:
                cands.extend(aliases)
        for c in cands:
            for w in wins:
                if c in w["title"].lower() or c in w["process"].lower():
                    target = w
                    break
            if target:
                break

    if not target:
        return {"ok": False, "msg": f"当前未找到已打开的「{keyword}」窗口"}

    user32 = ctypes.windll.user32
    hwnd = target["hwnd"]
    title = target["title"]

    try:
        if action == "minimize":
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            return {"ok": True, "msg": f"已最小化「{title}」"}

        _activate_hwnd(hwnd)
        if action == "focus":
            return {"ok": True, "msg": f"已将「{title}」切到最前面"}
        elif action == "maximize":
            user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
            return {"ok": True, "msg": f"已最大化窗口「{title}」"}
        elif action == "fullscreen":
            user32.ShowWindow(hwnd, 3)
            time.sleep(0.2)
            low_t = (title + " " + target["process"]).lower()
            if any(k in low_t for k in ("bilibili", "哔哩哔哩", "youtube", "视频", "iqiyi", "爱奇艺", "腾讯视频")):
                rect = wintypes.RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    # 点一下视频画面区（窗口偏左中）将焦点准确交给播放器，再按 f 全屏
                    cx = int(rect.left + (rect.right - rect.left) * 0.35)
                    cy = int(rect.top + (rect.bottom - rect.top) * 0.45)
                    pyautogui.click(cx, cy)
                    time.sleep(0.12)
                pyautogui.press("f")
            else:
                pyautogui.press("f11")
            return {"ok": True, "msg": f"已帮你将「{title}」切换为全屏模式"}
        elif action == "windowed":
            if pdi:
                pdi.keyDown("alt")
                pdi.press("enter")
                pdi.keyUp("alt")
            else:
                pyautogui.hotkey("alt", "enter")
            time.sleep(0.25)
            user32.ShowWindow(hwnd, 9)
            return {"ok": True, "msg": f"已帮你将「{title}」切换为窗口化模式"}
        else:
            return {"ok": False, "msg": f"不支持的窗口动作：{action}"}
    except Exception as e:
        return {"ok": False, "msg": f"操作窗口失败：{e}"}


def media_control(action: str) -> dict:
    """直接控制电脑视频播放/暂停与系统音量"""
    key_map = {
        "play_pause": ("playpause", "已切换播放/暂停"),
        "volume_up": ("volumeup", "已调大电脑音量"),
        "volume_down": ("volumedown", "已调小电脑音量"),
        "mute": ("volumemute", "已切换静音"),
        "next_track": ("nexttrack", "已切换到下一首/下一集"),
        "prev_track": ("prevtrack", "已切换到上一首/上一集"),
    }
    if action not in key_map:
        return {"ok": False, "msg": f"未知媒体指令：{action}"}
    key, msg = key_map[action]
    times = 5 if action in ("volume_up", "volume_down") else 1
    for _ in range(times):
        pyautogui.press(key)
    return {"ok": True, "msg": msg}


def open_website(site_or_url: str, search_query: str = "") -> dict:
    """用默认浏览器直接打开网站或站内搜索"""
    s = (site_or_url or "").strip().lower()
    q = (search_query or "").strip()
    if q:
        enc = urllib.parse.quote(q)
        if any(k in s for k in ("b站", "bilibili", "哔哩")):
            url = f"https://search.bilibili.com/all?keyword={enc}"
        else:
            url = f"https://www.baidu.com/s?wd={enc}"
    elif s.startswith("http://") or s.startswith("https://"):
        url = site_or_url.strip()
    else:
        url = SITE_SHORTCUTS.get(s, f"https://www.baidu.com/s?wd={urllib.parse.quote(site_or_url.strip())}")
    webbrowser.open(url)
    return {"ok": True, "msg": f"已在浏览器打开：{url}"}


def open_application(app_name: str) -> dict:
    query = app_name.strip().lower()
    if not query:
        return {"ok": False, "msg": "未提供软件名称"}
    candidates = [query]
    for key, aliases in APP_ALIASES.items():
        if query == key or query in aliases or key in query:
            candidates.extend(aliases)
    for cand in candidates:
        if cand in APP_REGISTRY:
            return _launch(cand, APP_REGISTRY[cand])
    for cand in candidates:
        for reg_name, target in APP_REGISTRY.items():
            if cand in reg_name or reg_name in cand:
                return _launch(reg_name, target)
    return {"ok": False, "msg": f"白名单中未找到名为「{app_name}」的软件"}


def _launch(matched_name: str, target_path: str) -> dict:
    try:
        _launch_detached(target_path)
        return {"ok": True, "app": matched_name, "msg": f"已成功启动 {matched_name}"}
    except Exception as e:
        return {"ok": False, "msg": f"启动 {matched_name} 失败：{e}"}


def get_pc_status() -> dict:
    cpu_pct = psutil.cpu_percent(interval=0.2)
    mem = psutil.virtual_memory()
    info = {
        "cpu_percent": round(cpu_pct, 1),
        "memory_used_gb": round(mem.used / (1024 ** 3), 1),
        "memory_total_gb": round(mem.total / (1024 ** 3), 1),
        "memory_percent": round(mem.percent, 1),
    }
    battery = psutil.sensors_battery()
    if battery is not None:
        info["battery_percent"] = round(battery.percent, 1)
        info["power_plugged"] = bool(battery.power_plugged)
    else:
        info["battery_percent"] = None
        info["power_plugged"] = True
    return info


def search_installed_apps(keyword: str = "") -> dict:
    kw = keyword.strip().lower()
    matched = [name for name in sorted(APP_REGISTRY.keys()) if not kw or kw in name]
    return {"count": len(matched), "apps": matched[:25]}


PC_TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "open_application",
            "description": "当用户要求打开电脑上的某个软件或程序（如微信、VS Code、浏览器、计算器、记事本、B站客户端、网易云等）时调用。",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string", "description": "要打开的软件名"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_open_windows",
            "description": "当用户问电脑现在开着哪些程序/窗口，或需要知道后台开了什么软件时调用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_window",
            "description": "直接控制电脑已打开的程序窗口：切到前台（focus）、窗口最大化（maximize）、最小化（minimize）、全屏看视频/全屏窗口（fullscreen）、或将全屏游戏切换为窗口化模式（windowed）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "目标软件或窗口关键词（如 B站、浏览器、VS Code；操作当前窗口传 '当前'）"},
                    "action": {"type": "string", "enum": ["focus", "maximize", "minimize", "fullscreen", "windowed"], "description": "窗口控制动作"},
                },
                "required": ["keyword", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "media_control",
            "description": "控制电脑上的视频或音乐播放/暂停、调大/调小音量、静音、切歌。",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play_pause", "volume_up", "volume_down", "mute", "next_track", "prev_track"],
                    }
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": "直接用浏览器打开某个网站（如 B站、GitHub、知乎、百度），或在 B站/百度直接搜索指定内容。",
            "parameters": {
                "type": "object",
                "properties": {
                    "site_or_url": {"type": "string", "description": "网站名（如 'B站'、'百度'）或完整 URL"},
                    "search_query": {"type": "string", "description": "可选：要直接搜索的关键词"},
                },
                "required": ["site_or_url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_pc_status",
            "description": "当用户询问电脑电量、CPU、内存占用时调用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_installed_apps",
            "description": "按关键词查询电脑已安装的软件白名单。",
            "parameters": {
                "type": "object",
                "properties": {"keyword": {"type": "string"}},
            },
        },
    },
]


def execute_pc_tool(name: str, raw_args: str) -> str:
    try:
        args = json.loads(raw_args) if raw_args else {}
    except Exception:
        args = {}

    if name == "open_application":
        res = open_application(args.get("app_name", ""))
    elif name == "list_open_windows":
        res = list_open_windows()
    elif name == "control_window":
        res = control_window(args.get("keyword", "当前"), args.get("action", "focus"))
    elif name == "media_control":
        res = media_control(args.get("action", "play_pause"))
    elif name == "open_website":
        res = open_website(args.get("site_or_url", ""), args.get("search_query", ""))
    elif name == "get_pc_status":
        res = get_pc_status()
    elif name == "search_installed_apps":
        res = search_installed_apps(args.get("keyword", ""))
    else:
        res = {"ok": False, "msg": f"未知工具：{name}"}

    print(f">>> [PC直控] {name}({args}) -> {res}")
    return json.dumps(res, ensure_ascii=False)