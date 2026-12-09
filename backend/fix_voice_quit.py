from pathlib import Path

p = Path("main.py")
code = p.read_text(encoding="utf-8")

code = code.replace(
    '"enum": ["switch_character", "enable_game_watch", "disable_game_watch", "sleep", "quit_app"],',
    '"enum": ["switch_character", "enable_game_watch", "disable_game_watch", "disable_vad", "sleep", "quit_app"],'
)
code = code.replace(
    '"暂停监听进入休眠待机（sleep）、"\n                "或彻底退出关闭 DeskMate 软件（quit_app）。"',
    '"彻底关闭语音模式/关闭自动听（disable_vad）、暂停聊天进入休眠待机（sleep）、"\n                "或彻底退出/关闭 DeskMate 软件与桌面模型（quit_app）。"'
)

p.write_text(code, encoding="utf-8")
print(">>> 后端 disable_vad 与 quit_app 意图升级完成！")