from pathlib import Path

p = Path("pc_tools.py")
code = p.read_text(encoding="utf-8")

target = '        else:\n            return {"ok": False, "msg": f"不支持的窗口动作：{action}"}'
replacement = '''        elif action == "windowed":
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
            return {"ok": False, "msg": f"不支持的窗口动作：{action}"}'''

if 'elif action == "windowed":' not in code and target in code:
    code = code.replace(target, replacement, 1)
    p.write_text(code, encoding="utf-8")
    print(">>> windowed（Alt+Enter 切窗口化）已补齐生效！")
else:
    print(">>> 已经存在或未匹配到，请检查 pc_tools.py")