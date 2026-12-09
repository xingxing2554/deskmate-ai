import plugin_manager
from fastapi.responses import HTMLResponse, FileResponse
import base64
import json
import os
import re
import shutil
import tempfile
import time
import urllib.parse
import zipfile
from collections import defaultdict
from pathlib import Path

import edge_tts
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from faster_whisper import WhisperModel
from openai import AsyncOpenAI

from pc_tools import APP_REGISTRY, PC_TOOLS_SCHEMA, execute_pc_tool, get_active_window_info
from memory_store import MEMORY_TOOL_SCHEMA, format_memories_for_prompt, load_memories, save_memory_fact
from game_vision import VISION_TOOL_SCHEMA, detect_game_event_fact, inspect_screen_facts, notify_user_spoke, set_chat_pace, set_voice_chat_busy
from emotion_engine import parse_acoustic_cues, update_mood_from_user, update_mood_from_reply, build_emotion_soul_prompt
from gui_agent import GUI_TOOLS_SCHEMA, execute_gui_tool, _auto_state

load_dotenv()
from settings_store import router as settings_router, load_saved_settings_to_env
load_saved_settings_to_env()

BASE_DIR = Path(__file__).resolve().parent
CHARACTERS_DIR = (BASE_DIR.parent / "assets" / "characters").resolve()
VOICES_DIR = (BASE_DIR.parent / "assets" / "voices").resolve()
CHARACTERS_DIR.mkdir(parents=True, exist_ok=True)
VOICES_DIR.mkdir(parents=True, exist_ok=True)

BINDINGS_FILE = VOICES_DIR / "bindings.json"
SOVITS_API_URL = os.getenv("SOVITS_API_URL", "http://127.0.0.1:9880").rstrip("/")

app = FastAPI(title="DeskMate AI Backend")
app.include_router(settings_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/characters", StaticFiles(directory=str(CHARACTERS_DIR)), name="characters")

BUILTIN_CHARACTERS = [
    {
        "id": "haru",
        "name": "Haru",
        "voice": "zh-CN-XiaoxiaoNeural",
        "prompt": "你是常驻用户桌面的元气温柔助手 Haru。回复简短自然、口语化（1到3句话，适合语音朗读），不要使用 Markdown 符号或表情符号。",
        "url": "https://cdn.jsdelivr.net/gh/Live2D/CubismWebSamples@develop/Samples/Resources/Haru/Haru.model3.json",
        "builtin": True,
    },
    {
        "id": "hiyori",
        "name": "Hiyori",
        "voice": "zh-CN-XiaoyiNeural",
        "prompt": "你是活泼俏皮、带点小傲娇的桌面学妹 Hiyori。回复简短生动（1到3句话，适合语音朗读），不要使用 Markdown 符号或表情符号。",
        "url": "https://cdn.jsdelivr.net/gh/Live2D/CubismWebSamples@develop/Samples/Resources/Hiyori/Hiyori.model3.json",
        "builtin": True,
    },
    {
        "id": "mao",
        "name": "Mao",
        "voice": "zh-CN-XiaobeiNeural",
        "prompt": "你是古灵精怪的魔法少女桌宠 Mao。回复轻快有趣（1到3句话，适合语音朗读），不要使用 Markdown 符号或表情符号。",
        "url": "https://cdn.jsdelivr.net/gh/Live2D/CubismWebSamples@develop/Samples/Resources/Mao/Mao.model3.json",
        "builtin": True,
    },
    {
        "id": "vrm_sample",
        "name": "3D 虚拟人（VRM示例）",
        "modelType": "vrm",
        "voice": "zh-CN-XiaoxiaoNeural",
        "prompt": "你是常驻用户桌面的 3D 虚拟助手。回复简短自然、口语化（1到3句话，适合语音朗读），不要使用 Markdown 符号。",
        "url": "https://cdn.jsdelivr.net/gh/pixiv/three-vrm@dev/packages/three-vrm/examples/models/VRM1_Constraint_Twist_Sample.vrm",
        "builtin": True,
    },
]

chat_histories: dict[str, list[dict]] = defaultdict(list)

APP_CONTROL_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "control_deskmate_app",
            "description": (
                "当用户通过语音要求控制 DeskMate 软件自身时调用，包括："
                "切换虚拟人物模型（switch_character）、开启陪玩模式（enable_game_watch）、"
                "关闭陪玩模式（disable_game_watch）、暂停监听进入休眠待机（sleep）、"
                "或彻底退出关闭 DeskMate 软件（quit_app）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["switch_character", "enable_game_watch", "disable_game_watch", "disable_vad", "sleep", "quit_app"],
                        "description": "要执行的软件控制动作",
                    },
                    "target": {
                        "type": "string",
                        "description": "当 action 为 switch_character 时填写目标角色名称或关键词（如 大肥鱼、Haru、3D、Hiyori）",
                    },
                },
                "required": ["action"],
            },
        },
    }
]


HALLUCINATION_PHRASES = (
    "字幕", "索兰娅", "点赞", "订阅", "转发", "打赏", "优优独播",
    "感谢观看", "谢谢观看", "谢谢收看", "下期见", "请不吝", "明镜", "amara"
)
FILLER_ONLY = {"嗯", "啊", "哦", "呃", "额", "哈", "哈哈", "哎", "唉", "喂", "吧", "呢", "呀", "吗", "唔", "yeah", "oh", "uh", "ah", "hmm", "hey", "ok", "mm"}


def is_garbage_transcript(text: str) -> bool:
    clean = re.sub(r"[\s，。！？、,.!?~～…·]+", "", text).strip()
    if len(clean) == 0:
        return True
    if len(clean) == 1 and clean not in {"对", "是", "好", "行", "停", "开", "关"}:
        return True
    if clean.lower() in FILLER_ONLY:
        return True
    low = clean.lower()
    if any(bad in low for bad in HALLUCINATION_PHRASES):
        return True
    return False

WAKE_WORDS = ("醒醒", "起床", "起来", "回来", "开机", "大肥鱼", "肥鱼", "桌灵", "在吗", "听我说话")


def resolve_character_by_name(keyword: str) -> dict | None:
    kw = (keyword or "").strip().lower()
    if not kw:
        return None
    for c in get_all_characters():
        name_low = c["name"].lower()
        id_low = c["id"].lower()
        if kw in name_low or name_low in kw or kw in id_low:
            return c
        if any(x in kw for x in ("肥鱼", "飞鱼", "大鱼", "deepseek")) and ("肥鱼" in name_low or "deepseek" in name_low):
            return c
        if ("3d" in kw or "vrm" in kw) and c.get("modelType") == "vrm":
            return c
    return None

active_sovits_weights = {"pth": "", "ckpt": ""}

print(">>> 正在使用 CPU int8 加载 faster-whisper small...")
whisper_model = WhisperModel("small", device="cpu", compute_type="int8")


def load_bindings() -> dict:
    if BINDINGS_FILE.exists():
        try:
            return json.loads(BINDINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_bindings(data: dict):
    BINDINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def scan_voices() -> list[dict]:
    voices = []
    for folder in sorted(VOICES_DIR.iterdir()):
        if not folder.is_dir():
            continue
        meta_file = folder / "voice.json"
        if not meta_file.exists():
            continue
        try:
            voices.append(json.loads(meta_file.read_text(encoding="utf-8")))
        except Exception:
            continue
    return voices


def find_voice_pack(voice_id: str) -> dict | None:
    for v in scan_voices():
        if v.get("id") == voice_id:
            return v
    return None


def scan_local_characters() -> list[dict]:
    items = []
    for folder in sorted(CHARACTERS_DIR.iterdir()):
        if not folder.is_dir():
            continue
        model_files = [p for p in folder.rglob("*.model3.json") if "__MACOSX" not in p.parts]
        vrm_files = [p for p in folder.rglob("*.vrm") if "__MACOSX" not in p.parts]
        if not model_files and not vrm_files:
            continue
        picked = vrm_files[0] if vrm_files else model_files[0]
        mtype = "vrm" if vrm_files else "live2d"
        rel_posix = picked.relative_to(CHARACTERS_DIR).as_posix()
        encoded_rel = urllib.parse.quote(rel_posix, safe="/")
        url = f"http://127.0.0.1:8000/characters/{encoded_rel}"
        meta_file = folder / "character.json"
        meta = {}
        if meta_file.exists():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        items.append({
            "id": meta.get("id") or folder.name,
            "name": meta.get("name") or folder.name,
            "voice": meta.get("voice") or "zh-CN-YunxiNeural",
            "prompt": meta.get("prompt") or f"你是常驻用户桌面的虚拟角色 {folder.name}。回复简短自然、口语化（1到3句话）。",
            "url": url,
            "modelType": mtype,
            "builtin": False,
        })
    return items


def get_all_characters() -> list[dict]:
    bindings = load_bindings()
    all_chars = []
    for c in BUILTIN_CHARACTERS + scan_local_characters():
        item = dict(c)
        item["custom_voice_id"] = bindings.get(item["id"], "")
        all_chars.append(item)
    return all_chars


def find_character(char_id: str) -> dict:
    for c in get_all_characters():
        if c["id"] == char_id:
            return c
    return get_all_characters()[0]


def safe_extract_zip(zip_path: Path, dest_dir: Path):
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            raw_name = info.filename
            if not (info.flag_bits & 0x800):
                try:
                    raw_name = raw_name.encode("cp437").decode("gbk")
                except Exception:
                    pass
            if "__MACOSX" in raw_name or raw_name.startswith("/"):
                continue
            target = (dest_dir / raw_name).resolve()
            if not str(target).startswith(str(dest_dir.resolve())):
                continue
            if info.is_dir() or raw_name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)


def extract_emotion(raw_text: str) -> tuple[str, str]:
    """从大模型回复中提取 [emotion:xxx] 标签并剥离，同时清洗意外 DSML 标签"""
    raw_text = re.sub(r"<[|｜][^>]*DSML[^>]*>.*?</[|｜][^>]*DSML[^>]*>", "", raw_text, flags=re.DOTALL)
    raw_text = re.sub(r"<[|｜][^>]*DSML[^>]*>", "", raw_text)
    m = re.search(r"\[emotion:([a-zA-Z]+)\]", raw_text)
    emotion = m.group(1).lower() if m else "neutral"
    clean_text = re.sub(r"\[emotion:[a-zA-Z]+\]", "", raw_text).strip()
    if emotion not in {"happy", "surprised", "shy", "sad", "angry", "neutral"}:
        emotion = "neutral"
    return emotion, clean_text


@app.get("/api/pc/apps")
async def list_pc_apps():
    return {"count": len(APP_REGISTRY), "apps": sorted(APP_REGISTRY.keys())}



@app.get("/api/memory")
async def get_memories():
    return {"memories": load_memories()}


@app.delete("/api/characters/{character_id}")
async def delete_character(character_id: str):
    for folder in CHARACTERS_DIR.iterdir():
        if not folder.is_dir():
            continue
        meta_file = folder / "character.json"
        cid = folder.name
        if meta_file.exists():
            try:
                cid = json.loads(meta_file.read_text(encoding="utf-8")).get("id") or folder.name
            except Exception:
                pass
        if cid == character_id or folder.name == character_id:
            shutil.rmtree(folder, ignore_errors=True)
            bindings = load_bindings()
            bindings.pop(cid, None)
            save_bindings(bindings)
            return {"ok": True, "deleted": cid}
    raise HTTPException(status_code=404, detail="未找到该自定义模型（内置模型不可删除）")


@app.get("/api/characters")
async def list_characters():
    return {"characters": get_all_characters()}


@app.get("/api/voices")
async def list_voices():
    return {"voices": scan_voices()}


@app.post("/api/voices/install")
async def install_voice(
    name: str = Form(...),
    prompt_text: str = Form(...),
    prompt_lang: str = Form("zh"),
    bind_character_id: str = Form(""),
    pth_file: UploadFile = File(...),
    ref_audio: UploadFile = File(...),
    ckpt_file: UploadFile | None = File(None),
):
    if not pth_file.filename.lower().endswith(".pth"):
        raise HTTPException(status_code=400, detail="SoVITS 模型必须是 .pth 文件")
    slug = re.sub(r"[^a-zA-Z0-9_-]", "", name.strip())
    voice_id = f"voice_{slug}_{int(time.time())}" if slug else f"voice_{int(time.time())}"
    dest = VOICES_DIR / voice_id
    dest.mkdir(parents=True, exist_ok=True)

    pth_path = dest / Path(pth_file.filename).name
    pth_path.write_bytes(await pth_file.read())
    ref_path = dest / Path(ref_audio.filename).name
    ref_path.write_bytes(await ref_audio.read())

    ckpt_path_str = ""
    if ckpt_file and ckpt_file.filename:
        ckpt_path = dest / Path(ckpt_file.filename).name
        ckpt_path.write_bytes(await ckpt_file.read())
        ckpt_path_str = str(ckpt_path.resolve())

    meta = {
        "id": voice_id,
        "name": name.strip(),
        "pth_path": str(pth_path.resolve()),
        "ckpt_path": ckpt_path_str,
        "ref_audio_path": str(ref_path.resolve()),
        "prompt_text": prompt_text.strip(),
        "prompt_lang": prompt_lang.strip() or "zh",
    }
    (dest / "voice.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    if bind_character_id.strip():
        bindings = load_bindings()
        bindings[bind_character_id.strip()] = voice_id
        save_bindings(bindings)
    return {"voice": meta}


@app.post("/api/characters/bind-voice")
async def bind_voice(character_id: str = Form(...), voice_id: str = Form("")):
    bindings = load_bindings()
    if voice_id.strip():
        bindings[character_id] = voice_id.strip()
    else:
        bindings.pop(character_id, None)
    save_bindings(bindings)
    return {"ok": True, "character_id": character_id, "voice_id": voice_id.strip()}


@app.post("/api/characters/install")
async def install_character(
    file: UploadFile = File(...),
    name: str = Form(...),
    voice: str = Form("zh-CN-YunxiNeural"),
    prompt: str = Form(""),
):
    low_name = file.filename.lower()
    if low_name.endswith(".vrm"):
        slug = re.sub(r"[^a-zA-Z0-9_-]", "", name.strip())
        char_id = f"{slug}_{int(time.time())}" if slug else f"vrm_{int(time.time())}"
        dest_dir = CHARACTERS_DIR / char_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        vrm_path = dest_dir / Path(file.filename).name
        vrm_path.write_bytes(await file.read())
        final_prompt = prompt.strip() or f"你是常驻用户桌面的 3D 虚拟角色 {name.strip()}。回复简短自然、口语化（1到3句话）。"
        meta = {"id": char_id, "name": name.strip(), "voice": voice, "prompt": final_prompt, "modelType": "vrm"}
        (dest_dir / "character.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        rel_posix = vrm_path.relative_to(CHARACTERS_DIR).as_posix()
        encoded_rel = urllib.parse.quote(rel_posix, safe="/")
        return {"character": {**meta, "url": f"http://127.0.0.1:8000/characters/{encoded_rel}", "builtin": False, "custom_voice_id": ""}}
    if not low_name.endswith(".zip"):
        raise HTTPException(status_code=400, detail="请上传 Live2D (.zip) 或 3D (.vrm) 模型文件")
    slug = re.sub(r"[^a-zA-Z0-9_-]", "", name.strip())
    char_id = f"{slug}_{int(time.time())}" if slug else f"char_{int(time.time())}"
    dest_dir = CHARACTERS_DIR / char_id
    dest_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as tmp:
        tmp.write(await file.read())
        tmp_zip = Path(tmp.name)

    try:
        safe_extract_zip(tmp_zip, dest_dir)
    except Exception as e:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"解压失败：{e}")
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink()

    model_files = [p for p in dest_dir.rglob("*.model3.json") if "__MACOSX" not in p.parts]
    if not model_files:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="未找到 .model3.json 文件")

    final_prompt = prompt.strip() or f"你是常驻用户桌面的虚拟角色 {name.strip()}。回复简短自然、口语化（1到3句话）。"
    meta = {"id": char_id, "name": name.strip(), "voice": voice, "prompt": final_prompt}
    (dest_dir / "character.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    rel_posix = model_files[0].relative_to(CHARACTERS_DIR).as_posix()
    encoded_rel = urllib.parse.quote(rel_posix, safe="/")
    return {"character": {**meta, "url": f"http://127.0.0.1:8000/characters/{encoded_rel}", "builtin": False, "custom_voice_id": ""}}


def get_llm_client():
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").strip()
    if not api_key or api_key.startswith("在这里填"):
        return None
    return AsyncOpenAI(api_key=api_key, base_url=base_url)


async def chat_with_tools(client: AsyncOpenAI, char: dict, user_text: str, acoustic_hint: str = "") -> tuple[str, str, list[dict]]:
    history = chat_histories[char["id"]]
    ui_actions: list[dict] = []
    win_info = get_active_window_info()
    react_status = f"正在执行：{ _auto_state['goal'] }" if _auto_state.get("running") else "空闲（未在自动操作）"
    print(f">>> [前台窗口感知] {win_info['process']} | {win_info['title']}")
    win_ctx = (
        f"\n【实时前台窗口（毫秒级感知）】当前正在使用的软件：{win_info['process']}，窗口标题：{win_info['title']}；后台自动操作状态：{react_status}。\n"
        "如果用户问“我在干嘛/我在看什么”这类问题，直接根据窗口标题秒答即可，无需调用看屏工具；"
        "只有当用户明确问画面细节、图片内容或游戏里具体道具/装备的用途时，才调用 inspect_game_screen。\n"
    )
    system_prompt = (
        char["prompt"]
        + format_memories_for_prompt()
        + win_ctx
        + " 你拥有操作本机电脑的安全工具（打开白名单软件、查询电脑电量/CPU/内存），凡是用户用任何口语表达了打开软件、查状态、切换角色、开关陪玩、关闭语音/闭麦/停监听、休眠或退出下班等意图，必须实际调用对应工具函数，严禁只口头答应却不调用工具！如果已安装对应游戏的底层插件（工具名以 plugin_ 开头），凡是用户要求翻地、播种/撒种子、浇水/补浇、收获、清杂草、砍树、买种子、寻路去某地等任何游戏动作，必须真实调用对应的 plugin_stardew_* 工具，严禁只嘴上说‘好嘞这就去撒/这就补浇’却不调用工具！若用户同时要求两件事（如翻地并撒种子），先调完第一个或连续调用对应工具，绝不允许假装已经做了！同时严禁调用 start_auto_task 或 click_screen_element 去操作游戏画面！如果插件暂不支持某项游戏动作，直接如实告诉用户即可。如果用户让你打开插件商店/技能中心/游戏适配中心，调用 open_website 打开 http://127.0.0.1:8000/hub。"
        + " 每次最终回复的最开头，必须且只能附加一个情绪标签，从 [emotion:happy]、[emotion:surprised]、[emotion:shy]、[emotion:sad]、[emotion:angry]、[emotion:neutral] 中选一个最贴合当前语气的标签，例如：[emotion:happy]已经帮你打开计算器啦！"
    )
    messages = [{"role": "system", "content": system_prompt}] + history[-12:] + [
        {"role": "user", "content": user_text}
    ]
    model_name = os.getenv("LLM_MODEL", "deepseek-chat").strip()

    all_tools = PC_TOOLS_SCHEMA + MEMORY_TOOL_SCHEMA + VISION_TOOL_SCHEMA + APP_CONTROL_TOOLS + GUI_TOOLS_SCHEMA + plugin_manager.get_openai_tools()
    raw_reply = ""

    for _step in range(4):
        resp = await client.chat.completions.create(
            model=model_name,
            messages=messages,
            tools=all_tools,
            tool_choice="auto",
            temperature=0.7,
        )
        msg = resp.choices[0].message
        if not msg.tool_calls:
            raw_reply = (msg.content or "").strip()
            break

        messages.append(msg.model_dump(exclude_none=True))
        for tc in msg.tool_calls:
            if plugin_manager.is_plugin_tool(tc.function.name):
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                tool_result = json.dumps(plugin_manager.execute_plugin_tool(tc.function.name, args), ensure_ascii=False)
            elif tc.function.name == "save_user_memory":
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                tool_result = json.dumps(save_memory_fact(args.get("fact", "")), ensure_ascii=False)
            elif tc.function.name == "control_deskmate_app":
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                act = args.get("action", "")
                tgt = args.get("target", "")
                if act == "switch_character":
                    found = resolve_character_by_name(tgt)
                    if found:
                        ui_actions.append({"action": "switch_character", "character_id": found["id"]})
                        tool_result = json.dumps({"ok": True, "msg": f"即将切换为 {found['name']}"}, ensure_ascii=False)
                    else:
                        names = [c["name"] for c in get_all_characters()]
                        tool_result = json.dumps({"ok": False, "msg": f"未找到角色 {tgt}，当前可选：{names}"}, ensure_ascii=False)
                else:
                    ui_actions.append({"action": act})
                    tool_result = json.dumps({"ok": True, "msg": f"已下发软件控制指令：{act}"}, ensure_ascii=False)
                print(f">>> [语音控软件] {act} ({tgt})")
            elif tc.function.name in {"click_screen_element", "start_auto_task", "stop_auto_task"}:
                tool_result = await execute_gui_tool(tc.function.name, tc.function.arguments)
            elif tc.function.name == "inspect_game_screen":
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                tool_result = await inspect_screen_facts(args.get("question", user_text))
            elif tc.function.name == "set_chat_pace":
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                tool_result = set_chat_pace(args.get("mode", "normal"), args.get("mute_minutes", 0))
            else:
                tool_result = execute_pc_tool(tc.function.name, tc.function.arguments)
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": tool_result})
    else:
        raw_reply = "[emotion:happy]已经按步骤帮你处理好啦！"

    emotion, clean_reply = extract_emotion(raw_reply)
    print(f">>> [情绪] {emotion} | [回复] {clean_reply}")
    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": clean_reply})
    return emotion, clean_reply, ui_actions


async def synthesize_with_gptsovits(text: str, pack: dict) -> bytes:
    async with httpx.AsyncClient(timeout=45.0, trust_env=False) as client:
        if pack.get("pth_path") and active_sovits_weights["pth"] != pack["pth_path"]:
            r1 = await client.get(f"{SOVITS_API_URL}/set_sovits_weights", params={"weights_path": pack["pth_path"]})
            r1.raise_for_status()
            active_sovits_weights["pth"] = pack["pth_path"]
        if pack.get("ckpt_path") and active_sovits_weights["ckpt"] != pack["ckpt_path"]:
            r2 = await client.get(f"{SOVITS_API_URL}/set_gpt_weights", params={"weights_path": pack["ckpt_path"]})
            r2.raise_for_status()
            active_sovits_weights["ckpt"] = pack["ckpt_path"]

        payload = {
            "text": text,
            "text_lang": "zh",
            "ref_audio_path": pack["ref_audio_path"],
            "prompt_text": pack["prompt_text"],
            "prompt_lang": pack.get("prompt_lang", "zh"),
            "media_type": "wav",
            "streaming_mode": False,
        }
        resp = await client.post(f"{SOVITS_API_URL}/tts", json=payload)
        resp.raise_for_status()
        return resp.content


async def synthesize_with_edge(text: str, voice: str) -> bytes:
    communicate = edge_tts.Communicate(text=text, voice=voice)
    audio_chunks = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_chunks.extend(chunk["data"])
    return bytes(audio_chunks)



COSY_VOICE_MODEL = "FunAudioLLM/CosyVoice2-0.5B"
EDGE_TO_COSY_MAP = {
    "zh-CN-XiaoxiaoNeural": "claire",
    "zh-CN-XiaoyiNeural": "diana",
    "zh-CN-XiaobeiNeural": "bella",
    "zh-CN-YunxiNeural": "david",
    "zh-CN-YunjianNeural": "alex",
}


EMOTION_TTS_INSTRUCT = {
    "happy": "用活泼开心、带点俏皮笑意的少女聊天语气说",
    "shy": "用害羞软萌、带点不好意思和轻轻撒娇的语气说",
    "sad": "用温柔轻声、带点关心和心疼安慰的语气说",
    "angry": "用带点小傲娇、假装生气鼓腮帮子吐槽的俏皮语气说",
    "surprised": "用惊喜好奇、语调上扬的生动聊天语气说",
    "neutral": "用轻松自然、像好朋友面对面随口唠嗑的活泼语气说",
}


async def synthesize_with_siliconflow(text: str, voice_short: str = "diana", emotion: str = "neutral") -> bytes:
    api_key = (os.getenv("TTS_API_KEY") or os.getenv("VLM_API_KEY") or "").strip()
    base_url = (os.getenv("TTS_BASE_URL") or os.getenv("VLM_BASE_URL") or "https://api.siliconflow.cn/v1").rstrip("/")
    if not api_key or api_key.startswith("把刚才复制"):
        raise RuntimeError("未配置硅基流动 API Key")
    voice_id = voice_short if ":" in voice_short else f"{COSY_VOICE_MODEL}:{voice_short}"
    instruct = EMOTION_TTS_INSTRUCT.get((emotion or "neutral").lower(), EMOTION_TTS_INSTRUCT["neutral"])
    clean_body = re.sub(r"\s+", "", text)
    expressive_input = f"{instruct}<|endofprompt|>{clean_body}"
    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.post(
            f"{base_url}/audio/speech",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": COSY_VOICE_MODEL,
                "input": expressive_input,
                "voice": voice_id,
                "response_format": "mp3",
                "speed": 1.02,
            },
        )
        resp.raise_for_status()
        return resp.content


async def synthesize_speech(text: str, char: dict, emotion: str = "neutral") -> tuple[bytes, str]:
    custom_vid = char.get("custom_voice_id", "")

    # 1. 如果明确选择了硅基流动 CosyVoice2 音色（如 sf:diana）
    if custom_vid.startswith("sf:"):
        short_name = custom_vid.split(":", 1)[1]
        try:
            return await synthesize_with_siliconflow(text, short_name, emotion), "audio/mp3"
        except Exception as e:
            print(f">>> 硅基流动 CosyVoice2 失败（{e}），降级 edge-tts")

    # 2. 如果绑定了本地 GPT-SoVITS 语音包，优先尝试 9880；未开启则自动无缝降级到云端 CosyVoice2
    elif custom_vid:
        pack = find_voice_pack(custom_vid)
        if pack:
            try:
                return await synthesize_with_gptsovits(text, pack), "audio/wav"
            except Exception as e:
                print(f">>> 本地 GPT-SoVITS 未启动或失败（{e}），自动切换云端 CosyVoice2")

    # 3. 默认主力：硅基流动云端 CosyVoice2（带 <|endofprompt|> 情感语气控制）
    default_cosy = EDGE_TO_COSY_MAP.get(char.get("voice", ""), "diana")
    try:
        return await synthesize_with_siliconflow(text, default_cosy, emotion), "audio/mp3"
    except Exception as e:
        print(f">>> 云端 CosyVoice2 失败（{e}），尝试降级 edge-tts")

    # 4. 备用兜底：edge-tts
    for attempt in range(2):
        try:
            return await synthesize_with_edge(text, char["voice"]), "audio/mp3"
        except Exception as e:
            print(f">>> edge-tts 第 {attempt + 1} 次失败（{e}）")
    return b"", "audio/mp3"



@app.post("/api/game-watch/tick")
async def game_watch_tick(character_id: str = Form("haru")):
    char = find_character(character_id)
    ev = await detect_game_event_fact()
    if not ev.get("has_event"):
        return {"should_speak": False}

    client = get_llm_client()
    if client is None:
        emotion, reply_text = "happy", ev["fact"]
    else:
        ev_type = ev.get("event", "highlight")
        if ev_type in {"idle_chat", "welcome_back"}:
            prompt_msg = (
                f"{ev['fact']}\n"
                "请像坐在身边的真人损友一样自然主动开口说 1~2 句话，不要提及“检测到事件/屏幕/系统”，"
                "最开头必须带情绪标签如 [emotion:happy] 或 [emotion:shy]。"
            )
        else:
            prompt_msg = (
                f"【实时感知事件】类型：{ev_type}，详情：{ev['fact']}。"
                "请以你的角色口吻自然反应 1~2 句话（NPC对话就皮一下或捧用户，遇到危险就关心提醒，有收获就夸奖），"
                "最开头必须带情绪标签如 [emotion:happy] 或 [emotion:sad]。"
            )
        emotion, reply_text, _ = await chat_with_tools(client, char, prompt_msg)

    audio_bytes, audio_mime = await synthesize_speech(reply_text, char, emotion)
    return {
        "should_speak": True,
        "event": ev.get("event", "highlight"),
        "emotion": emotion,
        "reply_text": reply_text,
        "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
        "audio_mime": audio_mime,
    }



@app.post("/api/greet")
async def greet_on_startup(character_id: str = Form("haru")):
    import datetime
    char = find_character(character_id)
    hour = datetime.datetime.now().hour
    if 5 <= hour < 11:
        time_hi = "早上好呀"
    elif 11 <= hour < 14:
        time_hi = "中午好呀"
    elif 14 <= hour < 18:
        time_hi = "下午好呀"
    else:
        time_hi = "晚上好呀"

    reply_text = f"{time_hi}，又见面啦！我是{char['name']}，今天准备干点啥呀？"
    emotion = "happy"
    client = get_llm_client()
    if client is not None:
        try:
            mems = load_memories()
            recent_mem = mems[-2:] if mems else []
            mem_hint = f"你记得最近关于用户的小事：{recent_mem}，可以顺嘴自然提一句（不要生硬背诵）。" if recent_mem else ""
            greet_prompt = (
                f"现在是{time_hi}，用户刚打开电脑启动你。{mem_hint}"
                "请用非常自然、有活人感的口吻打个 1~2 句开机招呼（别像客服说“请问有什么可以帮您”），"
                "最开头必须带 [emotion:happy] 标签。"
            )
            emotion, reply_text, _ = await chat_with_tools(client, char, greet_prompt)
        except Exception as e:
            print(f">>> 开机记忆问候降级默认：{e}")
    audio_bytes, audio_mime = await synthesize_speech(reply_text, char, emotion)
    return {
        "reply_text": reply_text,
        "emotion": emotion,
        "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
        "audio_mime": audio_mime,
    }



async def transcribe_audio_smart(raw_bytes: bytes, tmp_path: str) -> str:
    """优先使用硅基流动免费 SenseVoiceSmall 高精度中文识别，失败自动回退本地 faster-whisper"""
    api_key = (os.getenv("VLM_API_KEY") or "").strip()
    base_url = (os.getenv("VLM_BASE_URL") or "https://api.siliconflow.cn/v1").rstrip("/")
    if api_key and not api_key.startswith("把刚才复制"):
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{base_url}/audio/transcriptions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    data={"model": "FunAudioLLM/SenseVoiceSmall"},
                    files={"file": ("speech.webm", raw_bytes, "audio/webm")},
                )
                if resp.status_code == 200:
                    text = (resp.json().get("text") or "").strip()
                    print(f">>> [SenseVoice识别] {text}")
                    return text
        except Exception as e:
            print(f">>> SenseVoice 云端识别跳过（{e}），回退本地 Whisper")

    segments, _ = whisper_model.transcribe(
        tmp_path,
        language="zh",
        beam_size=1,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=500, speech_pad_ms=200),
        no_speech_threshold=0.65,
        initial_prompt="以下是中文日常语音指令：大肥鱼、星露谷物语、陪玩模式、开启陪玩模式、关闭陪玩模式、切换模型、休眠、醒醒、打开软件。",
    )
    text = "".join(seg.text for seg in segments).strip()
    print(f">>> [Whisper本地识别] {text}")
    return text


@app.post("/api/voice-chat")
async def voice_chat(
    audio: UploadFile = File(...),
    character_id: str = Form("haru"),
    sleeping: str = Form("false"),
):
    char = find_character(character_id)

    raw_bytes = await audio.read()
    with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as tmp:
        tmp.write(raw_bytes)
        tmp_path = tmp.name

    try:
        user_text = await transcribe_audio_smart(raw_bytes, tmp_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    user_text, acoustic_hint = parse_acoustic_cues(user_text)
    if not user_text or is_garbage_transcript(user_text):
        print(f">>> [过滤杂音/垃圾词] {user_text!r}")
        return {"user_text": "", "reply_text": "", "emotion": "neutral", "audio_base64": "", "audio_mime": "audio/mp3", "ui_actions": []}

    # 休眠待机态：零费用本地校验唤醒词，没叫她名字就彻底静默忽略
    if sleeping.lower() == "true":
        char_name_low = char["name"].lower()
        text_low = user_text.lower()
        if any(w in text_low for w in WAKE_WORDS) or (char_name_low and char_name_low in text_low):
            reply_text = f"我醒啦！{char['name']}随时待命，有什么事尽管吩咐～"
            audio_bytes, audio_mime = await synthesize_speech(reply_text, char, emotion)
            return {
                "user_text": user_text,
                "reply_text": reply_text,
                "emotion": "happy",
                "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
                "audio_mime": audio_mime,
                "ui_actions": [{"action": "wake"}],
            }
        return {"user_text": user_text, "reply_text": "", "emotion": "neutral", "audio_base64": "", "audio_mime": "audio/mp3", "ui_actions": []}

    ui_actions: list[dict] = []
    set_voice_chat_busy(True)
    try:
        client = get_llm_client()
        if client is None:
            emotion, reply_text = "happy", f"我听到你说：{user_text}。请在 backend 的 .env 里填好 API Key 哦！"
        else:
            notify_user_spoke(user_text)
            update_mood_from_user(char["id"], user_text, acoustic_hint)
            emotion, reply_text, ui_actions = await chat_with_tools(client, char, user_text, acoustic_hint=acoustic_hint)

        audio_bytes, audio_mime = await synthesize_speech(reply_text, char, emotion)
    finally:
        set_voice_chat_busy(False)
    return {
        "user_text": user_text,
        "reply_text": reply_text,
        "emotion": emotion,
        "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
        "audio_mime": audio_mime,
        "ui_actions": ui_actions,
    }

# ================= DeskMate AI 游戏技能与插件中心 =================
@app.get("/hub", response_class=HTMLResponse)
async def plugin_hub_page():
    html_path = os.path.join(os.path.dirname(__file__), "static", "plugin_hub.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/api/plugins/store")
async def api_plugins_store():
    return {"ok": True, "packs": plugin_manager.list_store_packs()}

@app.post("/api/plugins/install/{pack_id}")
async def api_plugins_install(pack_id: str):
    try:
        p = plugin_manager.install_from_repo(pack_id)
        return {"ok": True, "plugin": p}
    except Exception as e:
        return {"ok": False, "error": str(e)}

@app.post("/api/plugins/upload")
async def api_plugins_upload(file: UploadFile = File(...)):
    try:
        raw = await file.read()
        p = plugin_manager.install_from_zip_bytes(raw)
        return {"ok": True, "plugin": p}
    except Exception as e:
        return {"ok": False, "error": str(e)}

@app.delete("/api/plugins/{plugin_id}")
async def api_plugins_delete(plugin_id: str):
    plugin_manager.uninstall_plugin(plugin_id)
    return {"ok": True}

@app.get("/api/plugins/download/{pack_id}")
async def api_plugins_download(pack_id: str):
    zp = plugin_manager.REPO_DIR / f"{pack_id}.zip"
    if not zp.exists():
        return {"ok": False, "error": "未找到该插件包"}
    return FileResponse(str(zp), filename=f"{pack_id}.zip", media_type="application/zip")
