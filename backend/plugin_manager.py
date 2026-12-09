import os
import json
import shutil
import zipfile
import httpx
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
PLUGINS_DIR = BASE_DIR / "assets" / "plugins"
REPO_DIR = BASE_DIR / "assets" / "plugin_repo"
STATE_FILE = PLUGINS_DIR / "_enabled.json"

PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
REPO_DIR.mkdir(parents=True, exist_ok=True)

BUILTIN_PACKS = [
    {
        "id": "stardew-smapi-bridge",
        "name": "《星露谷物语》SMAPI 底层桥接包",
        "game": "Stardew Valley",
        "process": "Stardew Valley.exe",
        "adapter_type": "SMAPI HTTP Bridge (C#)",
        "version": "1.0.0",
        "port": 8765,
        "status_badge": "标杆实战包",
        "summary": "通过游戏原生 A* 寻路与工具切换，实现 0.1 秒精准清杂草、砍树枝、敲石头、自动浇水与状态读取。",
        "voice_examples": ["帮我把门口杂草清一下", "去帮我给作物浇个水", "看看我还有多少体力", "停下来别干活了"],
        "tools": [
            {
                "name": "plugin_stardew_state",
                "description": "读取《星露谷物语》底层实时状态（角色坐标、体力、金钱、附近杂草/树枝/石头/干涸作物数量）。",
                "method": "GET",
                "endpoint": "/state",
                "parameters": {"type": "object", "properties": {}}
            },
            {
                "name": "plugin_stardew_clear",
                "description": "在《星露谷物语》中调用游戏原生寻路自动清理附近杂草(weeds)、树枝(twigs)、石头(stones)、捡野果(forage)或砍伐成熟大树(trees)。",
                "method": "POST",
                "endpoint": "/action/clear",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "target": {"type": "string", "enum": ["all", "weeds", "twigs", "stones", "forage", "trees"], "description": "清理目标类型"},
                        "count": {"type": "integer", "description": "清理数量，默认 5"}
                    }
                }
            },
            {
                "name": "plugin_stardew_water",
                "description": "在《星露谷物语》中自动寻找附近未浇水的农作物并切换水壶寻路浇水。",
                "method": "POST",
                "endpoint": "/action/water",
                "parameters": {
                    "type": "object",
                    "properties": {"count": {"type": "integer", "description": "浇水格数，默认 10"}}
                }
            },
            {
                "name": "plugin_stardew_stop",
                "description": "立刻急停《星露谷物语》当前自动寻路和采集任务，交还控制权给玩家。",
                "method": "POST",
                "endpoint": "/action/stop",
                "parameters": {"type": "object", "properties": {}}
            }
        ],
        "guide_md": """# 《星露谷物语》SMAPI 桥接包使用指南

## 1. 适配原理
在游戏内加载轻量级 SMAPI 插件 `DeskMateBridge`，开启本地端口 `http://127.0.0.1:8765`，大肥鱼通过统一协议毫秒级读取游戏状态并调用原生 `PathFindController` 自动寻路干活。

## 2. 安装步骤
1. 安装 [SMAPI](https://smapi.io/) 并在 Steam 启动项中按提示配置。
2. 将压缩包内 `bridge/` 目录（或编译好的 `DeskMateBridge` 文件夹）放入星露谷游戏目录的 `Mods/` 文件夹。
3. 启动游戏进入存档，确认黑框出现 `http://127.0.0.1:8765/` 提示即可。

## 3. 推荐语音指令
- “帮我把周围杂草清了”
- “帮我给地里的菜浇下水”
- “我现在还有多少体力？”
- “停一下，我自己来”
"""
    },
    {
        "id": "minecraft-mineflayer-bridge",
        "name": "《我的世界》Mineflayer 协议适配包",
        "game": "Minecraft",
        "process": "javaw.exe",
        "adapter_type": "Mineflayer Bot (Node.js)",
        "version": "0.9.0",
        "port": 8766,
        "status_badge": "生态扩展模板",
        "summary": "基于 Mineflayer + Pathfinder 协议接入局域网/自建服，支持语音指挥跟随、砍树、挖矿与护卫。",
        "voice_examples": ["过来跟着我", "帮我砍 10 块原木", "停在原地别动"],
        "tools": [
            {
                "name": "plugin_mc_state",
                "description": "读取《我的世界》伴侣 Bot 的坐标、血量、饥饿值与背包摘要。",
                "method": "GET",
                "endpoint": "/state",
                "parameters": {"type": "object", "properties": {}}
            },
            {
                "name": "plugin_mc_task",
                "description": "向《我的世界》伴侣 Bot 下发寻路或采集任务（follow / chop_wood / stop）。",
                "method": "POST",
                "endpoint": "/action/task",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "task": {"type": "string", "enum": ["follow", "chop_wood", "stop"]},
                        "count": {"type": "integer"}
                    },
                    "required": ["task"]
                }
            }
        ],
        "guide_md": """# 《我的世界》Mineflayer 协议适配包

## 1. 适配原理
使用开源协议库 `mineflayer` + `mineflayer-pathfinder` 在本地开启 `http://127.0.0.1:8766`，按 DeskMate 标准 JSON 协议暴露 `/state` 与 `/action/task`。

## 2. 接入方法
1. 在局域网开启世界或自建离线服。
2. 解压本包，在 `bridge/` 下运行 `npm install && node bot.js`。
3. 在 DeskMate 商店启用本插件，即可语音指挥 Bot 跟随或砍树。
"""
    },
    {
        "id": "terraria-tmod-bridge",
        "name": "《泰拉瑞亚》tModLoader 适配模板包",
        "game": "Terraria",
        "process": "Terraria.exe",
        "adapter_type": "tModLoader HTTP Bridge",
        "version": "0.8.0",
        "port": 8767,
        "status_badge": "社区开发模板",
        "summary": "面向《泰拉瑞亚》单人/自建服的标准 HTTP 协议插件模板，支持血量/Boss 状态感知与快捷整理背包。",
        "voice_examples": ["看看我现在血量和防御", "帮我一键整理背包"],
        "tools": [
            {
                "name": "plugin_terraria_state",
                "description": "读取《泰拉瑞亚》角色生命值、魔力值、当前生态群落与 Boss 存活状态。",
                "method": "GET",
                "endpoint": "/state",
                "parameters": {"type": "object", "properties": {}}
            }
        ],
        "guide_md": """# 《泰拉瑞亚》tModLoader 适配模板包

## 1. 适配原理
遵循 DeskMate Open Game Adapter Protocol v1，只需在 tModLoader Mod 中监听 `127.0.0.1:8767` 并返回标准 JSON，即可免改主程序直接接入语音控制与陪玩。
"""
    }
]


def _seed_repo():
    for pack in BUILTIN_PACKS:
        zip_path = REPO_DIR / f"{pack['id']}.zip"
        if zip_path.exists():
            continue
        manifest = {k: v for k, v in pack.items() if k != "guide_md"}
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.writestr("guide.md", pack["guide_md"])
            zf.writestr(
                "bridge/PROTOCOL_README.txt",
                f"DeskMate Game Adapter Protocol v1\nGame: {pack['game']}\nPort: http://127.0.0.1:{pack['port']}\n"
                "Endpoints:\n  GET  /state\n  POST /action/...\n"
            )


def _load_enabled_map() -> Dict[str, bool]:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_enabled_map(data: Dict[str, bool]):
    STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def list_installed() -> List[Dict[str, Any]]:
    enabled_map = _load_enabled_map()
    result = []
    for d in sorted(PLUGINS_DIR.iterdir()):
        if not d.is_dir():
            continue
        mf = d / "manifest.json"
        if not mf.exists():
            continue
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
            pid = data.get("id", d.name)
            guide = (d / "guide.md").read_text(encoding="utf-8") if (d / "guide.md").exists() else ""
            data["id"] = pid
            data["enabled"] = enabled_map.get(pid, True)
            data["installed"] = True
            data["guide_md"] = guide
            result.append(data)
        except Exception:
            continue
    return result


def list_store_packs() -> List[Dict[str, Any]]:
    _seed_repo()
    installed_map = {p["id"]: p for p in list_installed()}
    packs = []
    seen = set()
    for zp in sorted(REPO_DIR.glob("*.zip")):
        try:
            with zipfile.ZipFile(zp, "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                guide = zf.read("guide.md").decode("utf-8") if "guide.md" in zf.namelist() else ""
            pid = manifest["id"]
            seen.add(pid)
            inst = installed_map.get(pid)
            manifest["guide_md"] = guide
            manifest["zip_size_kb"] = round(zp.stat().st_size / 1024, 1)
            manifest["installed"] = inst is not None
            manifest["enabled"] = inst["enabled"] if inst else False
            packs.append(manifest)
        except Exception:
            continue
    # 补充用户自定义导入的本地插件
    for pid, inst in installed_map.items():
        if pid not in seen:
            inst.setdefault("status_badge", "自定义导入")
            inst.setdefault("zip_size_kb", 0)
            packs.append(inst)
    return packs


def install_from_zip_bytes(raw_bytes: bytes) -> Dict[str, Any]:
    tmp = PLUGINS_DIR / "_upload_tmp.zip"
    tmp.write_bytes(raw_bytes)
    try:
        return install_from_zip_path(tmp)
    finally:
        if tmp.exists():
            tmp.unlink()


def install_from_zip_path(zip_path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(zip_path, "r") as zf:
        if "manifest.json" not in zf.namelist():
            raise ValueError("无效插件包：压缩包根目录缺少 manifest.json")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        pid = manifest.get("id")
        if not pid:
            raise ValueError("manifest.json 缺少 id 字段")
        target_dir = PLUGINS_DIR / pid
        if target_dir.exists():
            shutil.rmtree(target_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        zf.extractall(target_dir)
    enabled_map = _load_enabled_map()
    enabled_map[pid] = True
    _save_enabled_map(enabled_map)
    print(f">>> [插件中心] 已热装游戏适配包: {manifest.get('name', pid)} (端口 {manifest.get('port')})", flush=True)
    return manifest


def install_from_repo(pack_id: str) -> Dict[str, Any]:
    _seed_repo()
    zp = REPO_DIR / f"{pack_id}.zip"
    if not zp.exists():
        raise FileNotFoundError(f"商店中未找到插件包: {pack_id}")
    return install_from_zip_path(zp)


def toggle_plugin(plugin_id: str, enabled: bool) -> bool:
    enabled_map = _load_enabled_map()
    enabled_map[plugin_id] = bool(enabled)
    _save_enabled_map(enabled_map)
    return True


def uninstall_plugin(plugin_id: str) -> bool:
    target = PLUGINS_DIR / plugin_id
    if target.exists():
        shutil.rmtree(target)
    enabled_map = _load_enabled_map()
    enabled_map.pop(plugin_id, None)
    _save_enabled_map(enabled_map)
    print(f">>> [插件中心] 已卸载游戏适配包: {plugin_id}", flush=True)
    return True


def get_openai_tools() -> List[Dict[str, Any]]:
    tools = []
    for p in list_installed():
        if not p.get("enabled", True):
            continue
        for t in p.get("tools", []):
            tools.append({
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": f"[{p.get('game', p['id'])}底层插件] {t['description']}",
                    "parameters": t.get("parameters", {"type": "object", "properties": {}})
                }
            })
    return tools


def _find_tool_route(func_name: str) -> Optional[Dict[str, Any]]:
    for p in list_installed():
        if not p.get("enabled", True):
            continue
        for t in p.get("tools", []):
            if t["name"] == func_name:
                return {"plugin": p, "tool": t}
    return None


def is_plugin_tool(func_name: str) -> bool:
    return _find_tool_route(func_name) is not None


def execute_plugin_tool(func_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    route = _find_tool_route(func_name)
    if not route:
        return {"ok": False, "error": f"插件工具未启用: {func_name}"}
    p = route["plugin"]
    t = route["tool"]
    port = p.get("port", 8765)
    url = f"http://127.0.0.1:{port}{t['endpoint']}"
    method = t.get("method", "POST").upper()
    print(f">>> [游戏底层插件] {func_name}({args}) -> {method} {url}", flush=True)
    try:
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            resp = client.get(url, params=args) if method == "GET" else client.post(url, json=args or {})
            return resp.json()
    except Exception as e:
        return {
            "ok": False,
            "error": f"未连接到《{p.get('game')}》底层桥接端口 {port}，请先按插件中心文档启动对应游戏桥接插件。",
            "detail": str(e)
        }


_seed_repo()