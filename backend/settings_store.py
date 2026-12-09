import json
import os
import sys
from pathlib import Path
from typing import Dict, Optional

import httpx
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api/settings", tags=["settings"])

BACKEND_DIR = Path(__file__).resolve().parent
ENV_FILE = BACKEND_DIR / ".env"

MANAGED_KEYS = [
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "VLM_API_KEY",
    "VLM_BASE_URL",
    "VLM_MODEL",
    "GAME_VISION_MODEL",
    "TTS_API_KEY",
    "TTS_BASE_URL",
]


def get_config_json_path() -> Optional[Path]:
    data_dir = os.getenv("DESKMATE_DATA_DIR", "").strip()
    if data_dir:
        p = Path(data_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p / "config.json"
    return None


def _mask_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 10:
        return k[:2] + "***"
    return f"{k[:6]}...{k[-4:]}"


def _write_env_file(updates: Dict[str, str]):
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    remaining = dict(updates)
    new_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in remaining:
                new_lines.append(f"{k}={remaining.pop(k)}")
                continue
        new_lines.append(line)
    for k, v in remaining.items():
        new_lines.append(f"{k}={v}")
    ENV_FILE.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def load_saved_settings_to_env():
    cfg_path = get_config_json_path()
    if cfg_path and cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            for k in MANAGED_KEYS:
                if data.get(k):
                    os.environ[k] = str(data[k]).strip()
        except Exception as e:
            print(f"[Settings] 读取 config.json 失败: {e}")


def _sync_runtime_modules(updates: Dict[str, str]):
    for k, v in updates.items():
        os.environ[k] = v

    # 同步刷新已加载模块中的变量与 OpenAI 客户端（免重启生效）
    for mod_name in ("main", "game_vision", "__main__"):
        mod = sys.modules.get(mod_name)
        if not mod:
            continue
        for k, v in updates.items():
            if hasattr(mod, k):
                setattr(mod, k, v)
        # 刷新可能存在的 OpenAI 客户端实例
        llm_key = os.getenv("LLM_API_KEY", "")
        llm_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")
        for attr in ("client", "llm_client", "deepseek_client"):
            cli = getattr(mod, attr, None)
            if cli is not None and hasattr(cli, "api_key"):
                try:
                    cli.api_key = llm_key
                    if hasattr(cli, "base_url") and llm_url:
                        cli.base_url = llm_url
                except Exception:
                    pass


class SettingsPayload(BaseModel):
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-chat"
    vlm_api_key: str = ""
    vlm_base_url: str = "https://api.siliconflow.cn/v1"
    vlm_model: str = "Qwen/Qwen3-VL-32B-Instruct"
    game_vision_model: str = "Qwen/Qwen3-VL-8B-Instruct"


@router.get("")
async def get_settings():
    llm_key = os.getenv("LLM_API_KEY", "").strip()
    vlm_key = os.getenv("VLM_API_KEY", "").strip() or os.getenv("TTS_API_KEY", "").strip()
    return {
        "is_configured": bool(llm_key and vlm_key),
        "llm_api_key_masked": _mask_key(llm_key),
        "llm_base_url": os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
        "llm_model": os.getenv("LLM_MODEL", "deepseek-chat"),
        "vlm_api_key_masked": _mask_key(vlm_key),
        "vlm_base_url": os.getenv("VLM_BASE_URL", "https://api.siliconflow.cn/v1"),
        "vlm_model": os.getenv("VLM_MODEL", "Qwen/Qwen3-VL-32B-Instruct"),
        "game_vision_model": os.getenv("GAME_VISION_MODEL", "Qwen/Qwen3-VL-8B-Instruct"),
    }


@router.post("")
async def save_settings(payload: SettingsPayload):
    updates: Dict[str, str] = {
        "LLM_BASE_URL": payload.llm_base_url.strip() or "https://api.deepseek.com",
        "LLM_MODEL": payload.llm_model.strip() or "deepseek-chat",
        "VLM_BASE_URL": payload.vlm_base_url.strip() or "https://api.siliconflow.cn/v1",
        "VLM_MODEL": payload.vlm_model.strip() or "Qwen/Qwen3-VL-32B-Instruct",
        "GAME_VISION_MODEL": payload.game_vision_model.strip() or "Qwen/Qwen3-VL-8B-Instruct",
        "TTS_BASE_URL": payload.vlm_base_url.strip() or "https://api.siliconflow.cn/v1",
    }
    if payload.llm_api_key.strip() and "..." not in payload.llm_api_key:
        updates["LLM_API_KEY"] = payload.llm_api_key.strip()
    if payload.vlm_api_key.strip() and "..." not in payload.vlm_api_key:
        updates["VLM_API_KEY"] = payload.vlm_api_key.strip()
        updates["TTS_API_KEY"] = payload.vlm_api_key.strip()

    cfg_path = get_config_json_path()
    if cfg_path:
        existing = {}
        if cfg_path.exists():
            try:
                existing = json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception:
                existing = {}
        existing.update(updates)
        cfg_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        _write_env_file(updates)

    _sync_runtime_modules(updates)
    return {"ok": True, "message": "配置已保存并即时生效！"}


@router.post("/test")
async def test_settings(payload: SettingsPayload):
    llm_key = payload.llm_api_key.strip()
    if not llm_key or "..." in llm_key:
        llm_key = os.getenv("LLM_API_KEY", "").strip()
    vlm_key = payload.vlm_api_key.strip()
    if not vlm_key or "..." in vlm_key:
        vlm_key = os.getenv("VLM_API_KEY", "").strip()

    llm_url = (payload.llm_base_url.strip() or "https://api.deepseek.com").rstrip("/")
    vlm_url = (payload.vlm_base_url.strip() or "https://api.siliconflow.cn/v1").rstrip("/")

    async def probe(base_url: str, api_key: str, label: str):
        if not api_key:
            return False, f"{label} 未填写 Key"
        url = f"{base_url}/models" if base_url.endswith("/v1") else f"{base_url}/v1/models"
        try:
            async with httpx.AsyncClient(timeout=8.0) as cli:
                r = await cli.get(url, headers={"Authorization": f"Bearer {api_key}"})
                if r.status_code == 200:
                    return True, f"{label} 连接正常"
                return False, f"{label} 验证失败 (HTTP {r.status_code})"
        except Exception as e:
            return False, f"{label} 网络异常: {type(e).__name__}"

    llm_ok, llm_msg = await probe(llm_url, llm_key, "DeepSeek")
    vlm_ok, vlm_msg = await probe(vlm_url, vlm_key, "硅基流动")
    return {"llm_ok": llm_ok, "llm_msg": llm_msg, "vlm_ok": vlm_ok, "vlm_msg": vlm_msg}
