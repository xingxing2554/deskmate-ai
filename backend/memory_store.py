import json
from datetime import datetime
from pathlib import Path

MEMORY_FILE = (Path(__file__).resolve().parent.parent / "assets" / "memory.json").resolve()
MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)


def load_memories() -> list[dict]:
    if not MEMORY_FILE.exists():
        return []
    try:
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_memory_fact(fact: str) -> dict:
    fact = fact.strip()
    if not fact:
        return {"ok": False, "msg": "记忆内容为空"}
    items = load_memories()
    if any(m.get("fact") == fact for m in items):
        return {"ok": True, "msg": f"已经记住过：{fact}"}
    items.append({"fact": fact, "time": datetime.now().strftime("%Y-%m-%d %H:%M")})
    # 最多保留最近 40 条核心长期记忆
    items = items[-40:]
    MEMORY_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f">>> [长期记忆] 新增记忆: {fact}")
    return {"ok": True, "msg": f"已永久记住：{fact}"}


def format_memories_for_prompt() -> str:
    items = load_memories()
    if not items:
        return ""
    lines = "\n".join(f"- {m['fact']}" for m in items)
    return f"\n【关于用户的长期记忆（跨会话有效，请自然运用）】\n{lines}\n"


MEMORY_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "save_user_memory",
            "description": "当用户透露自己的名字/称呼、专业、兴趣爱好、作息习惯、正在做的项目，或明确要求“记住某件事”时调用，将其永久保存到本地长期记忆中。",
            "parameters": {
                "type": "object",
                "properties": {
                    "fact": {
                        "type": "string",
                        "description": "提炼后的简短事实，例如：'用户叫星毅，是软件工程专业学生' 或 '用户喜欢打游戏和做AI视频'",
                    }
                },
                "required": ["fact"],
            },
        },
    }
]