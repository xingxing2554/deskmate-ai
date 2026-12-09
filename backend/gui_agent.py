import asyncio
import base64
import ctypes
import io
import json
import os
import re
import time

import mss
import pyautogui
try:
    import pydirectinput as pdi
    pdi.FAILSAFE = True
    pdi.PAUSE = 0.05
except Exception:
    pdi = None
from PIL import Image, ImageDraw

from game_vision import get_vlm_client

# 物理急停 1：鼠标猛甩到屏幕左上角 (0,0) 立即中止一切操作
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.06

# 允许自主代理按下的安全按键白名单（防止误触 Alt+F4 / Win / Delete 等高危系统键）
SAFE_KEYS = {
    "w", "a", "s", "d", "e", "f", "c", "r", "q", "x", "z", "i", "m", "b",
    "space", "enter", "tab", "up", "down", "left", "right",
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "0",
}

_auto_state = {
    "running": False,
    "goal": "",
    "task": None,
}


def is_esc_pressed() -> bool:
    """物理急停 2：实时检测键盘 ESC 键，按下即秒停"""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)
    except Exception:
        return False


def capture_grid_screen(max_width: int = 1024) -> str:
    """截取主屏幕并叠加 0-1000 辅助坐标网格，兼容 2.5K 高分屏缩放"""
    with mss.mss() as sct:
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(monitor)
        img = Image.frombytes("RGB", raw.size, raw.rgb)

    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, int(img.height * ratio)), Image.Resampling.LANCZOS)

    w, h = img.size
    draw = ImageDraw.Draw(img)
    for step in range(100, 1000, 100):
        x = int(w * step / 1000)
        y = int(h * step / 1000)
        draw.line([(x, 0), (x, h)], fill=(0, 220, 255), width=1)
        draw.line([(0, y), (w, y)], fill=(0, 220, 255), width=1)
        draw.text((x + 2, 4), str(step), fill=(255, 230, 0))
        draw.text((4, y + 2), str(step), fill=(255, 230, 0))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=68)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _parse_json(text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {}


def _norm_to_px(x_norm: float, y_norm: float) -> tuple[int, int]:
    sw, sh = pyautogui.size()
    px = max(6, min(sw - 6, int(sw * (float(x_norm) / 1000.0))))
    py = max(6, min(sh - 6, int(sh * (float(y_norm) / 1000.0))))
    return px, py


async def _execute_primitive(decision: dict) -> str:
    """执行通用键鼠原子操作"""
    act = (decision.get("action") or "wait").lower().strip()

    drv = pdi if pdi is not None else pyautogui
    if act in ("click", "double_click", "right_click"):
        px, py = _norm_to_px(decision.get("x", 500), decision.get("y", 500))
        drv.moveTo(px, py)
        await asyncio.sleep(0.08)
        if act == "click":
            drv.click()
        elif act == "double_click":
            drv.doubleClick()
        else:
            drv.rightClick()
        return f"{act}({px},{py})"

    if act == "press_key":
        key = str(decision.get("key", "")).lower().strip()
        if key not in SAFE_KEYS:
            return f"跳过非白名单按键({key})"
        drv.press(key)
        return f"press_key({key})"

    if act == "hold_key":
        key = str(decision.get("key", "")).lower().strip()
        dur = max(0.15, min(2.0, float(decision.get("duration", 0.8))))
        if key not in SAFE_KEYS:
            return f"跳过非白名单长按({key})"
        drv.keyDown(key)
        try:
            ticks = max(1, int(dur * 10))
            for _ in range(ticks):
                if not _auto_state["running"] or is_esc_pressed():
                    break
                await asyncio.sleep(0.1)
        finally:
            drv.keyUp(key)
        return f"hold_key({key}, {dur:.1f}s)"

    if act == "scroll":
        amt = max(-600, min(600, int(decision.get("amount", -300))))
        if "x" in decision and "y" in decision:
            px, py = _norm_to_px(decision["x"], decision["y"])
            pyautogui.moveTo(px, py, duration=0.12)
        pyautogui.scroll(amt)
        return f"scroll({amt})"

    if act == "wait":
        await asyncio.sleep(1.0)
        return "wait(1s)"

    return f"noop({act})"


async def react_plan_next_step(goal: str, history: list[str]) -> dict:
    """ReAct 大脑思考：结合带网格实时画面 + 历史动作记忆，自主决定下一步通用动作"""
    client, model = get_vlm_client()
    if client is None:
        return {"action": "done", "thought": "未配置视觉模型 VLM_API_KEY"}

    b64 = capture_grid_screen()
    hist_text = "\n".join(history[-6:]) if history else "（这是第 1 步，尚未执行任何操作）"
    prompt = (
        f"你是一个通用电脑 GUI 自主操作智能体（ReAct Agent）。\n"
        f"用户交给你的总体目标：「{goal}」\n"
        f"你最近执行过的动作历史（请参考以免原地死循环）：\n{hist_text}\n\n"
        "请仔细观察这张带 0-1000 青色坐标网格的实时电脑截图（左上角0,0，右下角1000,1000），自主决定最合理的【下一步原子动作】。\n"
        "可选 action（每次只选 1 个）：\n"
        '- "click": 左键单击，需给整数 x, y (0-1000)\n'
        '- "double_click": 左键双击，需给整数 x, y\n'
        '- "right_click": 右键点击，需给整数 x, y\n'
        '- "press_key": 单击键盘按键，需给 key（如 w/a/s/d/e/f/space/enter/1-9）\n'
        '- "hold_key": 长按方向或动作键移动，需给 key 与 duration（0.2到2.0秒）\n'
        '- "scroll": 滚轮滚动，需给 amount（负数向下滚、正数向上滚，如 -300）\n'
        '- "wait": 画面正在加载或动画中，等待 1 秒\n'
        '- "done": 总体目标已经圆满完成，或确认无法继续时主动结束\n\n'
        "严格只输出一行纯 JSON，不要任何多余文字："
        '{"thought": "15字以内说明看到了什么及为什么这么做", "action": "...", "x": 500, "y": 500, "key": "", "duration": 0.6, "amount": -300}'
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
            temperature=0.2,
            extra_body={"enable_thinking": False},
        )
        raw = resp.choices[0].message.content or ""
        decision = _parse_json(raw)
        print(f">>> [ReAct思考 {time.time() - t0:.2f}s] {decision}")
        return decision
    except Exception as e:
        print(f">>> [ReAct思考异常] {e}")
        return {"action": "wait", "thought": f"视觉接口异常：{e}"}


async def click_screen_element(target_desc: str, clicks: int = 1) -> dict:
    """单次精准点击屏幕上指定元素"""
    dec = await react_plan_next_step(f"只点击一次目标「{target_desc}」", [])
    if dec.get("action") == "done" or "x" not in dec or "y" not in dec:
        return {"ok": False, "msg": f"屏幕上暂时没找到「{target_desc}」"}
    try:
        dec["action"] = "double_click" if clicks >= 2 else "click"
        summary = await _execute_primitive(dec)
        return {"ok": True, "msg": f"已完成 {summary}（{dec.get('thought', target_desc)}）"}
    except pyautogui.FailSafeException:
        return {"ok": False, "msg": "触发左上角安全急停，已中止点击"}
    except Exception as e:
        return {"ok": False, "msg": f"点击失败：{e}"}


async def _react_agent_loop(goal: str, interval_sec: float, max_steps: int = 25):
    print(f">>> [通用 ReAct 代理启动] 目标: {goal} | 上限 {max_steps} 步 | 按 ESC 或甩左上角随时急停")
    history: list[str] = []
    step = 0
    try:
        while _auto_state["running"] and step < max_steps:
            if is_esc_pressed():
                print(">>> [ReAct代理] 检测到 ESC 键，安全急停！")
                break
            step += 1
            decision = await react_plan_next_step(goal, history)
            if not _auto_state["running"] or is_esc_pressed():
                break

            act = (decision.get("action") or "wait").lower().strip()
            thought = decision.get("thought", "")
            if act == "done":
                print(f">>> [ReAct代理] 第 {step} 步自主判断任务完成：{thought}")
                break

            exec_res = await _execute_primitive(decision)
            record = f"第{step}步: {thought} -> {exec_res}"
            history.append(record)
            print(f">>> [ReAct执行] {record}")

            # 分段休眠，保证 ESC 急停在 0.2 秒内响应
            for _ in range(int(max(1.0, interval_sec) * 5)):
                if not _auto_state["running"] or is_esc_pressed():
                    _auto_state["running"] = False
                    break
                await asyncio.sleep(0.2)
    except pyautogui.FailSafeException:
        print(">>> [ReAct代理] 鼠标甩到左上角，触发物理急停！")
    except Exception as e:
        import traceback
        print(f">>> [ReAct代理异常] {e}")
        traceback.print_exc()
    finally:
        _auto_state["running"] = False
        _auto_state["goal"] = ""
        print(">>> [通用 ReAct 代理已结束]")


def start_auto_task(goal: str, interval_sec: float = 2.5) -> dict:
    if _auto_state["running"]:
        return {"ok": False, "msg": f"正在自主执行「{_auto_state['goal']}」，请先喊我停止或按 ESC。"}
    _auto_state["running"] = True
    _auto_state["goal"] = goal.strip()
    _auto_state["task"] = asyncio.create_task(_react_agent_loop(goal.strip(), max(1.2, float(interval_sec))))
    return {
        "ok": True,
        "msg": f"已启动通用视觉自主代理，开始帮你「{goal}」（随时按 ESC 键或把鼠标甩到左上角可物理急停）",
    }


def stop_auto_task() -> dict:
    was_running = _auto_state["running"]
    _auto_state["running"] = False
    if _auto_state["task"] and not _auto_state["task"].done():
        _auto_state["task"].cancel()
    _auto_state["task"] = None
    return {
        "ok": True,
        "msg": "已立刻停止自主操作！" if was_running else "当前没有正在运行的自主任务。",
    }


GUI_TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "click_screen_element",
            "description": "当用户让你单次点击或双击电脑屏幕上的某个具体按钮、图标或位置时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_desc": {"type": "string", "description": "要点击的元素描述"},
                    "clicks": {"type": "integer", "description": "1为单击，2为双击", "default": 1},
                },
                "required": ["target_desc"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_auto_task",
            "description": "启动通用 ReAct 视觉自主代理，让 AI 自己观察屏幕、规划多步键鼠操作（点击/右键/双击/按键/方向键移动/滚轮）来完成用户的游戏挂机或软件任务，直至自己判断完成。",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "需要自主完成的游戏或软件任务目标"},
                    "interval_sec": {"type": "number", "description": "每步观察间隔秒数，默认 2.5", "default": 2.5},
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop_auto_task",
            "description": "当用户让你停止挂机、停手、别操作了时调用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


async def execute_gui_tool(name: str, raw_args: str) -> str:
    try:
        args = json.loads(raw_args) if raw_args else {}
    except Exception:
        args = {}
    if name == "click_screen_element":
        res = await click_screen_element(args.get("target_desc", ""), int(args.get("clicks", 1)))
    elif name == "start_auto_task":
        res = start_auto_task(args.get("goal", ""), float(args.get("interval_sec", 2.5)))
    elif name == "stop_auto_task":
        res = stop_auto_task()
    else:
        res = {"ok": False, "msg": f"未知 GUI 工具：{name}"}
    return json.dumps(res, ensure_ascii=False)