# DeskMate AI（桌灵）

常驻桌面的多模态 AI 虚拟伴侣与可扩展游戏 / 桌面 Agent 平台，支持 **2D Live2D / 3D VRM 热切换**、**听觉情绪感知到情感语音合成闭环**、**大模型自适应社交节奏**，以及**热插拔单机游戏协议插件生态**。

## 核心特性
- **跨维度虚拟形象**：Electron + Vue 3 透明穿透置顶窗口，统一封装 `Live2DAdapter` / `VRMAdapter`，支持 2D/3D 热切换、视线追踪与实时音频口型同步（Lip-Sync）。
- **多模态情感闭环**：`SenseVoiceSmall` 听觉情绪识别 → `emotion_engine.py` 情绪惯性状态机与跨天记忆 → `CosyVoice2` 情感指令语音输出，支持前端抗噪持续人声打断（Barge-in）与防叠音调度。
- **零隐私环境感知与自适应节奏**：本地感知前台窗口、键鼠活跃/挂机、低电量与会议免打扰，由大模型动态决策对话时机与退避间隔。
- **三层安全 Agent 与插件中心（`/hub`）**：L1 精准窗口视觉陪玩（`Qwen3-VL`）+ L2 通用桌面交互 + L3 热插拔游戏协议插件（内置《星露谷物语》SMAPI 桥接插件 `DeskMateBridge`）。
- **开箱即用产品化**：内置可视化 API 设置中心与一键 Windows 安装包构建脚本。

## 目录结构
- `backend/`：FastAPI 后端（对话、情感引擎、看屏感知、插件管理、设置中心）
- `frontend/`：Electron + Vue 3 桌宠前端（Live2D / VRM 渲染、VAD 打断、悬浮球 UI）
- `mods/DeskMateBridge/`：《星露谷物语》SMAPI C# 本地协议桥插件
- `assets/`：角色、语音与插件仓库资源
- `build_release.ps1`：Windows 独立安装包一键构建脚本

## 快速启动（开发模式）
1. 复制 `backend/.env.example` 为 `backend/.env`，填入你的 DeepSeek 与硅基流动 API Key（或启动后右键桌宠 → **⚙️ 设置** 可视化填写）。
2. 安装后端依赖：进入 `backend/`，创建虚拟环境后运行 `pip install -r requirements.txt`。
3. 安装前端依赖并启动：进入 `frontend/`，运行 `npm install` 后执行 `npm run dev`。

## 构建 Windows 独立安装包
在项目根目录运行 `.\build_release.ps1`，构建完成后将在 `release/` 目录生成可分发的 `DeskMate AI Setup 0.1.0.exe`。