import re
import time
from collections import defaultdict

# SenseVoiceSmall 原生自带的声学事件 & 情绪标签映射
ACOUSTIC_TAG_MAP = {
    "🤧": "刚打了个喷嚏",
    "😷": "刚咳嗽了一声",
    "😀": "带着笑声、听起来挺开心",
    "😄": "笑着说话、心情不错",
    "😂": "笑场了、特别乐",
    "😡": "语气有点冲、听起来不太高兴",
    "😠": "语气偏急躁",
    "😔": "语气偏低落/疲惫",
    "😢": "声音有点难过/委屈",
    "😭": "听起来情绪很低落",
    "😮": "语气挺惊讶",
    "😱": "听起来吓了一跳",
    "😮‍💨": "刚刚叹了口气",
    "<|HAPPY|>": "语调轻快开心",
    "<|SAD|>": "语调偏低落",
    "<|ANGRY|>": "语调偏生气/不耐烦",
    "<|SURPRISED|>": "语调惊讶",
    "<|FEARFUL|>": "语调有点紧张",
    "<|DISGUSTED|>": "语调有点嫌弃",
    "<|Laughter|>": "伴随笑声",
    "<|Sneeze|>": "刚打了个喷嚏",
    "<|Cough|>": "刚咳嗽了一声",
    "<|Sigh|>": "刚刚叹了口气",
    "<|Crying|>": "声音带点哭腔",
    "<|Applause|>": "背景有掌声",
}

PRAISE_WORDS = ("真棒", "厉害", "牛", "谢谢", "感谢", "爱你", "喜欢你", "乖", "太好了", "帮大忙", "聪明", "可爱", "么么", "夸你")
SCOLD_WORDS = ("闭嘴", "好笨", "太笨", "傻", "烦死了", "滚", "别吵", "烂透", "没用", "讨厌", "垃圾")
TIRED_WORDS = ("好累", "累死", "困", "头疼", "感冒", "难受", "不想干", "摆烂", "好烦", "崩溃", "郁闷")

_mood_store: dict[str, dict] = defaultdict(lambda: {"score": 70.0, "updated_at": time.time(), "last_user_vibe": "平稳"})


def parse_acoustic_cues(raw_text: str) -> tuple[str, str]:
    """从 SenseVoiceSmall 识别结果中提取情绪/副语言线索，并清洗出干净文本"""
    if not raw_text:
        return "", ""
    cues: list[str] = []
    cleaned = raw_text
    for token, desc in ACOUSTIC_TAG_MAP.items():
        if token in cleaned:
            if desc not in cues:
                cues.append(desc)
            cleaned = cleaned.replace(token, "")
    # 清理其他可能出现的 <|xxx|> 控制标签和开头残留标点
    cleaned = re.sub(r"<\|[^|>]+\|>", "", cleaned)
    cleaned = re.sub(r"^[\s.。·,，]+", "", cleaned).strip()
    hint = "、".join(cues)
    if hint:
        print(f">>> [听觉情绪雷达] 捕捉到声音线索：{hint} | 文本：{cleaned}", flush=True)
    return cleaned, hint


def _decay_mood(char_id: str) -> dict:
    st = _mood_store[char_id]
    now = time.time()
    mins = max(0.0, (now - st["updated_at"]) / 60.0)
    # 每分钟向基准值 70 自然回弹 1.2 分，有情绪余温但不至于一直记仇
    baseline = 70.0
    if st["score"] > baseline:
        st["score"] = max(baseline, st["score"] - mins * 1.2)
    elif st["score"] < baseline:
        st["score"] = min(baseline, st["score"] + mins * 1.2)
    st["updated_at"] = now
    return st


def update_mood_from_user(char_id: str, user_text: str, acoustic_hint: str = "") -> float:
    """根据用户语义 + 声音线索更新角色短期情绪余温"""
    st = _decay_mood(char_id)
    delta = 0.0
    vibe = "平稳"

    if any(w in user_text for w in PRAISE_WORDS) or any(k in acoustic_hint for k in ("笑", "开心")):
        delta += 10.0
        vibe = "开心友好"
    if any(w in user_text for w in SCOLD_WORDS) or any(k in acoustic_hint for k in ("生气", "急躁", "嫌弃")):
        delta -= 18.0
        vibe = "有点凶或不耐烦"
    if any(w in user_text for w in TIRED_WORDS) or any(k in acoustic_hint for k in ("低落", "叹气", "喷嚏", "咳嗽", "难过")):
        vibe = "疲惫或需要安慰"

    st["score"] = max(15.0, min(100.0, st["score"] + delta))
    st["last_user_vibe"] = vibe
    if delta != 0:
        print(f">>> [情绪余温] {char_id} 心情值 -> {st['score']:.0f}/100 (用户状态: {vibe})", flush=True)
    return st["score"]


def update_mood_from_reply(char_id: str, emotion: str) -> None:
    st = _decay_mood(char_id)
    if emotion in {"happy", "shy"}:
        st["score"] = min(100.0, st["score"] + 2.0)
    elif emotion in {"sad", "angry"}:
        st["score"] = max(15.0, st["score"] - 3.0)


def build_emotion_soul_prompt(char_id: str, acoustic_hint: str = "") -> str:
    """注入高情商灵魂准则 + 当前情绪余温 + 听觉情绪线索"""
    st = _decay_mood(char_id)
    score = st["score"]
    if score >= 82:
        mood_desc = f"你现在心情超好（{score:.0f}/100），语气轻快、爱接梗、嘴甜又带点小得意。"
    elif score >= 52:
        mood_desc = f"你现在心情松弛自然（{score:.0f}/100），像坐在旁边的熟络朋友一样轻松聊天。"
    else:
        mood_desc = f"你刚才有点被凶到或小委屈（{score:.0f}/100），语气可以带点小傲娇或小脾气（绝不是真生气，用户哄一句就会好）。"

    acoustic_block = ""
    if acoustic_hint:
        acoustic_block = (
            f"\n【实时听觉线索】你从用户的声音里听出他：{acoustic_hint}。"
            "请像真朋友一样自然顺口关心或接梗（比如听到打喷嚏提醒喝热水、听到叹气顺嘴问一句怎么了），"
            "严禁机械地说“我检测到你的语音标签是……”！\n"
        )

    return (
        "\n【高情商陪伴灵魂准则】\n"
        f"- 当前情绪余温：{mood_desc}\n"
        "- 共情永远先于讲道理：先接住用户的情绪和梗，再自然给建议或陪着吐槽。\n"
        "- 彻底禁止客服腔（严禁说“好的，我理解您的感受”“请问还有什么可以帮您”“作为一个AI”）。\n"
        "- 说话有呼吸感：1~3 句短口语，像真人朋友当面唠嗑，偶尔可以自然反问一句或俏皮捧用户一下。"
        f"{acoustic_block}\n"
    )