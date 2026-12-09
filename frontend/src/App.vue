<template>
  <div class="stage" @pointerdown="closeMenu">
    <div
      class="pet-hitbox"
      @pointerenter="onEnterInteractive"
      @pointerleave="onLeaveInteractive"
      @pointerdown="onPointerDown"
      @contextmenu.prevent.stop="toggleBubbleMenu"
    >
      <div v-if="vadEnabled && !activeModal" class="vad-dot" :class="{ speaking: vadSpeaking, sleeping: isSleeping }" :title="isSleeping ? '休眠待命中（喊我名字唤醒）' : '自动监听中'"></div>
      <div v-if="gameWatchEnabled && !activeModal" class="game-dot" title="实时看屏陪玩中"></div>
      <div v-if="subtitle && !activeModal" class="bubble">{{ subtitle }}</div>
      <div v-else-if="loading && !activeModal" class="status-pill">正在加载 {{ currentPreset.name }}...</div>

      <!-- 统一渲染容器：由 Live2DAdapter 或 VRMAdapter 动态挂载画布 -->
      <div ref="stageHostRef" class="stage-host"></div>

      <!-- 环绕式悬浮气泡菜单 -->
      <div class="bubble-ring" :class="{ open: showMenu && !activeModal }" @pointerdown.stop>
        <button class="orb orb-1" :class="{ 'orb-active': vadEnabled }" @click="onBubbleAction(toggleVadMode)">
          <span class="orb-icon">{{ vadEnabled ? '🎙' : '🎧' }}</span>
          <span class="orb-text">{{ vadEnabled ? '监听中' : '自动听' }}</span>
        </button>
        <button class="orb orb-2" @click="onBubbleAction(() => openModal('switch'))">
          <span class="orb-icon">🎭</span>
          <span class="orb-text">换模型</span>
        </button>
        <button class="orb orb-3" @click="onBubbleAction(() => openModal('model'))">
          <span class="orb-icon">📦</span>
          <span class="orb-text">装模型</span>
        </button>
        <button class="orb orb-4 orb-voice" @click="onBubbleAction(() => openModal('voice'))">
          <span class="orb-icon">🎵</span>
          <span class="orb-text">装语音</span>
        </button>
        <button class="orb orb-5" :class="{ 'orb-game': gameWatchEnabled }" @click="onBubbleAction(toggleGameWatch)">
          <span class="orb-icon">🎮</span>
          <span class="orb-text">{{ gameWatchEnabled ? '陪玩中' : '陪玩' }}</span>
        </button>
        <button class="orb orb-6 orb-danger" @click="closeApp">
          <span class="orb-icon">✕</span>
          <span class="orb-text">退出</span>
        </button>
        <button class="orb orb-7" @click="onBubbleAction(playRandomExpression)">
          <span class="orb-icon">✨</span>
          <span class="orb-text">换表情</span>
        </button>
        <button class="orb orb-8" @click="onBubbleAction(() => openModal('settings'))">
          <span class="orb-icon">⚙️</span>
          <span class="orb-text">设置</span>
        </button>
      </div>

      <!-- 弹窗 0：切换 2D/3D 角色模型 -->
      <div v-if="activeModal === 'switch'" class="modal-card modal-scroll" @pointerdown.stop>
        <div class="modal-title">切换角色模型（支持 2D / 3D 热切换）</div>
        <div class="role-grid">
          <div
            v-for="(c, idx) in characters"
            :key="c.id"
            class="role-item"
            :class="{ selected: idx === modelIndex }"
            @click="selectModel(idx)"
          >
            <span>{{ c.name }}</span>
            <span class="role-badges">
              <span class="type-tag" :class="c.modelType === 'vrm' ? 'tag-3d' : 'tag-2d'">
                {{ c.modelType === 'vrm' ? '3D VRM' : '2D' }}
              </span>
              <span v-if="idx === modelIndex" class="role-tag">当前</span>
              <button
                v-if="!c.builtin"
                class="del-btn"
                title="删除该自定义模型"
                @click.stop="deleteCustomModel(c, idx)"
              >删</button>
            </span>
          </div>
        </div>
        <div class="modal-actions">
          <button class="btn btn-close" @click="activeModal = ''">关闭</button>
        </div>
      </div>

      <!-- 弹窗 1：安装 Live2D (.zip) 或 3D VRM (.vrm) 模型 -->
      <div v-if="activeModal === 'model'" class="modal-card" @pointerdown.stop>
        <div class="modal-title">安装角色模型（Live2D .zip / 3D .vrm）</div>
        <input class="field" v-model="installForm.name" placeholder="角色名称（如：DeepSeek大肥鱼 / 3D学姐）" />
        <select class="field" v-model="installForm.voice">
          <option value="zh-CN-YunxiNeural">默认兜底：阳光男声（云希）</option>
          <option value="zh-CN-XiaoxiaoNeural">默认兜底：温柔女声（晓晓）</option>
          <option value="zh-CN-XiaoyiNeural">默认兜底：活泼女声（晓伊）</option>
          <option value="zh-CN-XiaobeiNeural">默认兜底：俏皮东北音（晓北）</option>
        </select>
        <textarea class="field field-area" v-model="installForm.prompt" placeholder="角色人设..."></textarea>
        <input class="file-input" type="file" accept=".zip,.vrm" @change="(e) => selectedModelFile = e.target.files?.[0] || null" />
        <div v-if="modalMsg" class="install-msg">{{ modalMsg }}</div>
        <div class="modal-actions">
          <button class="btn btn-talk" :disabled="submitting" @click="submitInstallModel">
            {{ submitting ? '安装中...' : '安装并切换' }}
          </button>
          <button class="btn btn-close" @click="activeModal = ''">取消</button>
        </div>
      </div>

      <!-- 弹窗 2：安装 / 绑定 GPT-SoVITS 语音模型 -->
      <div v-if="activeModal === 'voice'" class="modal-card modal-scroll" @pointerdown.stop>
        <div class="modal-title">为「{{ currentPreset.name }}」配置语音</div>
        <label class="mini-label">快速切换已装音色：</label>
        <select class="field" :value="currentPreset.custom_voice_id || ''" @change="onBindExistingVoice">
          <option value="">自动（默认云端 CosyVoice2）</option>
          <optgroup label="硅基流动云端 CosyVoice2（免开9880 · 推荐）">
            <option value="sf:diana">欢快女声 · Diana（适合大肥鱼）</option>
            <option value="sf:claire">温柔女声 · Claire（适合 Haru）</option>
            <option value="sf:bella">活力女声 · Bella（适合 Mao）</option>
            <option value="sf:anna">沉稳女声 · Anna</option>
            <option value="sf:david">欢快男声 · David</option>
            <option value="sf:alex">沉稳男声 · Alex</option>
            <option value="sf:charles">磁性男声 · Charles</option>
            <option value="sf:benjamin">低沉男声 · Benjamin</option>
          </optgroup>
          <optgroup v-if="voices.length" label="本地 GPT-SoVITS 专属声线（需开 9880）">
            <option v-for="v in voices" :key="v.id" :value="v.id">GPT-SoVITS：{{ v.name }}</option>
          </optgroup>
        </select>
        <div class="divider">或导入新 GPT-SoVITS v2Pro 语音包</div>
        <input class="field" v-model="voiceForm.name" placeholder="音色名称" />
        <label class="mini-label">1. SoVITS 权重（.pth，必选）</label>
        <input class="file-input" type="file" accept=".pth" @change="(e) => voiceFiles.pth = e.target.files?.[0] || null" />
        <label class="mini-label">2. GPT 权重（.ckpt，推荐）</label>
        <input class="file-input" type="file" accept=".ckpt" @change="(e) => voiceFiles.ckpt = e.target.files?.[0] || null" />
        <label class="mini-label">3. 参考音频（3-10秒 .wav/.mp3）</label>
        <input class="file-input" type="file" accept=".wav,.mp3,.flac" @change="(e) => voiceFiles.ref = e.target.files?.[0] || null" />
        <input class="field" v-model="voiceForm.promptText" placeholder="参考音频原话（必填）" />
        <div v-if="modalMsg" class="install-msg">{{ modalMsg }}</div>
        <div class="modal-actions">
          <button class="btn btn-talk" :disabled="submitting" @click="submitInstallVoice">
            {{ submitting ? '保存中...' : '安装并绑定' }}
          </button>
          <button class="btn btn-close" @click="activeModal = ''">关闭</button>
        </div>
      </div>

      <!-- 弹窗 3：API 与系统设置 -->
      <div v-if="activeModal === 'settings'" class="modal-card modal-scroll" @pointerdown.stop>
        <div class="modal-title">⚙️ API 与系统设置</div>
        <label class="mini-label">DeepSeek API Key（负责对话大脑）</label>
        <input class="field" type="password" v-model="settingsForm.llm_api_key" :placeholder="settingsStatus.llm_masked || '填 sk-...'" />
        <label class="mini-label">DeepSeek 接口地址 / 模型</label>
        <input class="field" v-model="settingsForm.llm_base_url" placeholder="https://api.deepseek.com" />
        <input class="field" v-model="settingsForm.llm_model" placeholder="deepseek-chat" />

        <div class="divider">硅基流动（负责听声 / 看屏 / 情感语音）</div>
        <label class="mini-label">硅基流动 API Key</label>
        <input class="field" type="password" v-model="settingsForm.vlm_api_key" :placeholder="settingsStatus.vlm_masked || '填 sk-...'" />
        <label class="mini-label">看屏模型（推荐 Qwen3-VL-8B-Instruct）</label>
        <input class="field" v-model="settingsForm.game_vision_model" placeholder="Qwen/Qwen3-VL-8B-Instruct" />

        <div v-if="modalMsg" class="install-msg">{{ modalMsg }}</div>
        <div class="modal-actions">
          <button class="btn" :disabled="submitting" @click="testSettings">测试连通</button>
          <button class="btn btn-talk" :disabled="submitting" @click="saveSettings">
            {{ submitting ? '保存中...' : '保存生效' }}
          </button>
          <button class="btn btn-close" @click="activeModal = ''">关闭</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { Live2DAdapter } from './renderers/Live2DAdapter'
import { VRMAdapter } from './renderers/VRMAdapter'

const API_BASE = 'http://127.0.0.1:8000'

const stageHostRef = ref(null)
const isDragging = ref(false)
const loading = ref(false)
const isThinking = ref(false)
const subtitle = ref('')
const modelIndex = ref(0)

const showMenu = ref(false)
const vadEnabled = ref(false)
const vadSpeaking = ref(false)
const isSleeping = ref(false)

const characters = ref([
  { id: 'haru', name: 'Haru', modelType: 'live2d', builtin: true, custom_voice_id: '', url: 'https://cdn.jsdelivr.net/gh/Live2D/CubismWebSamples@develop/Samples/Resources/Haru/Haru.model3.json' }
])
const voices = ref([])

const activeModal = ref('')
const submitting = ref(false)
const modalMsg = ref('')

const selectedModelFile = ref(null)
const installForm = ref({
  name: '',
  voice: 'zh-CN-XiaoxiaoNeural',
  prompt: '你是常驻用户桌面的可爱 AI 助手，回复简短自然、口语化（1到3句话）。'
})

const voiceForm = ref({ name: '', promptText: '', promptLang: 'zh' })
const voiceFiles = ref({ pth: null, ckpt: null, ref: null })
const settingsForm = ref({
  llm_api_key: '',
  llm_base_url: 'https://api.deepseek.com',
  llm_model: 'deepseek-chat',
  vlm_api_key: '',
  vlm_base_url: 'https://api.siliconflow.cn/v1',
  vlm_model: 'Qwen/Qwen3-VL-32B-Instruct',
  game_vision_model: 'Qwen/Qwen3-VL-8B-Instruct'
})
const settingsStatus = ref({ is_configured: true, llm_masked: '', vlm_masked: '' })

const currentPreset = computed(() => characters.value[modelIndex.value] || characters.value[0])

// 统一渲染适配器实例（Live2DAdapter 或 VRMAdapter）
let activeRenderer = null
let downX = 0, downY = 0, moved = false

let audioCtx = null, analyser = null, currentAudio = null
let lipDataArray = null, subtitleTimer = null
let isPlayingAudio = false
let currentAudioResolve = null
let voiceEpoch = 0
let activeVoiceAbort = null
const BARGE_IN_THRESHOLD = 0.085

function stopCurrentAudio() {
  if (currentAudio) {
    try {
      currentAudio.onended = null
      currentAudio.onerror = null
      currentAudio.pause()
      currentAudio.currentTime = 0
    } catch {}
    currentAudio = null
  }
  isPlayingAudio = false
  activeRenderer?.setLipSync(0)
  if (window.speechSynthesis) window.speechSynthesis.cancel()
  if (currentAudioResolve) {
    currentAudioResolve()
    currentAudioResolve = null
  }
}

let vadStream = null, vadAudioCtx = null, vadAnalyser = null, vadLoopId = null
let vadRecorder = null, vadChunks = []
let speechStartAt = 0, lastLoudAt = 0
const SPEECH_THRESHOLD = 0.048
const SILENCE_THRESHOLD = 0.026
const SILENCE_MS = 1150
const MIN_SPEECH_MS = 550

const setIgnore = (ignore) => window.deskmate?.setIgnoreMouse(ignore)
function onEnterInteractive() { setIgnore(false) }
function onLeaveInteractive() { if (!isDragging.value && !activeModal.value && !showMenu.value) setIgnore(true) }

function toggleBubbleMenu() { if (!activeModal.value) { showMenu.value = !showMenu.value; setIgnore(false) } }
function closeMenu() { if (showMenu.value) showMenu.value = false }
function onBubbleAction(fn) { showMenu.value = false; fn() }

function showSubtitle(text, duration = 6500) {
  subtitle.value = text
  if (subtitleTimer) clearTimeout(subtitleTimer)
  if (duration > 0) subtitleTimer = setTimeout(() => { subtitle.value = '' }, duration)
}

function openModal(kind) {
  modalMsg.value = ''
  activeModal.value = kind
  setIgnore(false)
  if (kind === 'voice') fetchVoices()
  if (kind === 'switch') fetchCharacters()
  if (kind === 'settings') fetchSettings()
}

function onPointerDown(e) {
  if (e.button !== 0 || activeModal.value) return
  if (showMenu.value) { showMenu.value = false; return }
  isDragging.value = true; moved = false; downX = e.clientX; downY = e.clientY
  setIgnore(false)
  window.deskmate?.dragStart()
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
}
function onPointerMove(e) {
  if (!isDragging.value) return
  if (Math.hypot(e.clientX - downX, e.clientY - downY) > 4) moved = true
  window.deskmate?.dragMove()
}
function onPointerUp() {
  isDragging.value = false
  window.deskmate?.dragEnd()
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  if (!moved) activeRenderer?.playRandomMotion()
}
function onGlobalMouseMove(e) {
  if (!activeRenderer || !stageHostRef.value) return
  const rect = stageHostRef.value.getBoundingClientRect()
  activeRenderer.lookAt(e.clientX - rect.left, e.clientY - rect.top)
}


const gameWatchEnabled = ref(false)
let gameWatchTimer = null
let gameWatchBusy = false

async function runGameWatchTick() {
  if (!gameWatchEnabled.value || gameWatchBusy || isThinking.value || vadSpeaking.value || isPlayingAudio) return
  const myEpoch = voiceEpoch
  gameWatchBusy = true
  try {
    const form = new FormData()
    form.append('character_id', currentPreset.value.id)
    const res = await fetch(`${API_BASE}/api/game-watch/tick`, { method: 'POST', body: form })
    if (!res.ok) return
    const data = await res.json()
    // 请求飞行期间只要用户开过口、或正在思考/播音，直接丢弃主动搭话，绝不抢话
    if (myEpoch !== voiceEpoch || isThinking.value || vadSpeaking.value || isPlayingAudio) return
    if (data.should_speak && data.reply_text) {
      activeRenderer?.applyEmotion(data.emotion)
      showSubtitle(data.reply_text, 9000)
      if (data.audio_base64) {
        await playAudioWithLipSync(data.audio_base64, data.audio_mime || 'audio/mp3', myEpoch)
      }
    }
  } catch (e) {
    console.error('陪玩轮询异常:', e)
  } finally {
    gameWatchBusy = false
  }
}

function toggleGameWatch() {
  if (gameWatchEnabled.value) {
    stopGameWatch()
    showSubtitle('已关闭游戏陪玩模式', 2000)
    return
  }
  gameWatchEnabled.value = true
  showSubtitle('游戏陪玩已开启！我会帮你盯着画面～', 3000)
  runGameWatchTick()
  gameWatchTimer = setInterval(runGameWatchTick, 2500)
}

function stopGameWatch() {
  gameWatchEnabled.value = false
  if (gameWatchTimer) { clearInterval(gameWatchTimer); gameWatchTimer = null }
}

function playRandomExpression() { activeRenderer?.playRandomExpression() }

async function loadCharacterModel(char) {
  if (!stageHostRef.value) return
  loading.value = true

  // 彻底销毁旧渲染器，释放 WebGL 上下文与显存
  if (activeRenderer) {
    activeRenderer.destroy()
    activeRenderer = null
  }
  stageHostRef.value.innerHTML = ''

  try {
    const isVrm = char.modelType === 'vrm' || (char.url || '').toLowerCase().endsWith('.vrm')
    activeRenderer = isVrm
      ? new VRMAdapter(stageHostRef.value, 320, 390)
      : new Live2DAdapter(stageHostRef.value, 320, 390)

    await activeRenderer.load(char.url)
    showSubtitle(`已切换为 ${char.name}（${isVrm ? '3D VRM' : '2D Live2D'}）`, 2600)
  } catch (err) {
    console.error('模型加载失败:', err)
    showSubtitle('模型加载失败，请检查网络或文件')
  } finally {
    loading.value = false
  }
}

async function toggleVadMode() {
  if (vadEnabled.value) { stopVadMode(); return }
  try {
    vadStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
    })
    vadAudioCtx = new AudioContext()
    const source = vadAudioCtx.createMediaStreamSource(vadStream)
    vadAnalyser = vadAudioCtx.createAnalyser()
    vadAnalyser.fftSize = 512
    source.connect(vadAnalyser)
    const buf = new Uint8Array(vadAnalyser.fftSize)
    vadEnabled.value = true; vadSpeaking.value = false
    if (!subtitle.value) showSubtitle('已开启自动听，直接开口说话就行！', 2500)

    let busyLoudMs = 0
    const monitor = () => {
      if (!vadEnabled.value) return
      vadAnalyser.getByteTimeDomainData(buf)
      let sum = 0
      for (let i = 0; i < buf.length; i++) { const v = (buf[i] - 128) / 128; sum += v * v }
      const rms = Math.sqrt(sum / buf.length)
      const now = performance.now()
      const busy = isThinking.value || isPlayingAudio
      if (!vadSpeaking.value) {
        if (busy) {
          // 思考/播音期：必须持续大声说话满 360ms 才算真人打断，彻底过滤敲键盘/咳嗽/回声
          if (rms > BARGE_IN_THRESHOLD) {
            busyLoudMs += 60
            if (busyLoudMs >= 360) {
              busyLoudMs = 0
              startVadRecording(now)
            }
          } else {
            busyLoudMs = 0
          }
        } else {
          busyLoudMs = 0
          if (rms > SPEECH_THRESHOLD) startVadRecording(now)
        }
      } else {
        if (rms > SILENCE_THRESHOLD) lastLoudAt = now
        else if (now - lastLoudAt > SILENCE_MS) stopVadRecording(now - speechStartAt >= MIN_SPEECH_MS)
      }
    }
    vadLoopId = setInterval(monitor, 60)
  } catch {
    showSubtitle('无法开启麦克风监听，请检查权限')
  }
}

function startVadRecording(now) {
  if (!vadStream || vadRecorder?.state === 'recording') return
  // 只有正在播音时才立刻停音；思考中的请求保留到新语音确认发送时再作废
  if (isPlayingAudio) stopCurrentAudio()
  vadSpeaking.value = true; speechStartAt = now; lastLoudAt = now; vadChunks = []
  vadRecorder = new MediaRecorder(vadStream, { mimeType: 'audio/webm' })
  vadRecorder.ondataavailable = (e) => { if (e.data.size > 0) vadChunks.push(e.data) }
  vadRecorder.start()
}
function stopVadRecording(shouldSend) {
  vadSpeaking.value = false
  if (!vadRecorder || vadRecorder.state !== 'recording') return
  vadRecorder.onstop = async () => {
    if (!shouldSend || vadChunks.length === 0) return
    await sendVoiceToBackend(new Blob(vadChunks, { type: 'audio/webm' }))
  }
  vadRecorder.stop()
}
function stopVadMode() {
  vadEnabled.value = false; vadSpeaking.value = false
  if (vadLoopId) clearInterval(vadLoopId)
  if (vadRecorder && vadRecorder.state === 'recording') { vadRecorder.onstop = null; vadRecorder.stop() }
  vadStream?.getTracks().forEach((t) => t.stop())
  vadAudioCtx?.close()
  vadStream = null; vadAudioCtx = null; vadAnalyser = null; vadRecorder = null
  showSubtitle('已关闭自动监听', 2000)
}


async function runUiActions(actions) {
  if (!actions?.length) return
  for (const item of actions) {
    if (item.action === 'wake') {
      isSleeping.value = false
    } else if (item.action === 'disable_vad') {
      stopVadMode()
    } else if (item.action === 'sleep') {
      isSleeping.value = true
      showSubtitle('进入休眠待机，喊我名字或“醒醒”就能叫醒我～', 3500)
    } else if (item.action === 'enable_game_watch') {
      if (!gameWatchEnabled.value) toggleGameWatch()
    } else if (item.action === 'disable_game_watch') {
      if (gameWatchEnabled.value) toggleGameWatch()
    } else if (item.action === 'switch_character' && item.character_id) {
      const idx = characters.value.findIndex((c) => c.id === item.character_id)
      if (idx >= 0) selectModel(idx)
    } else if (item.action === 'quit_app') {
      setTimeout(() => closeApp(), 2800)
    }
  }
}

async function sendVoiceToBackend(blob) {
  const myEpoch = ++voiceEpoch
  if (activeVoiceAbort) activeVoiceAbort.abort()
  const controller = new AbortController()
  activeVoiceAbort = controller
  isThinking.value = true
  showSubtitle(`${currentPreset.value.name} 正在思考...`, 0)
  try {
    const form = new FormData()
    form.append('audio', blob, 'speech.webm')
    form.append('character_id', currentPreset.value.id)
    form.append('sleeping', String(isSleeping.value))
    const res = await fetch(`${API_BASE}/api/voice-chat`, {
      method: 'POST',
      body: form,
      signal: controller.signal
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    if (myEpoch !== voiceEpoch) return
    if (!data.reply_text) { subtitle.value = ''; return }
    const pendingActions = data.ui_actions || []
    activeRenderer?.applyEmotion(data.emotion)
    showSubtitle(data.reply_text, 9000)
    await runUiActions(pendingActions)
    if (myEpoch !== voiceEpoch) return
    if (data.audio_base64) {
      await playAudioWithLipSync(data.audio_base64, data.audio_mime || 'audio/mp3', myEpoch)
    } else if (data.reply_text && window.speechSynthesis) {
      stopCurrentAudio()
      const u = new SpeechSynthesisUtterance(data.reply_text)
      u.lang = 'zh-CN'
      window.speechSynthesis.speak(u)
    }
  } catch (err) {
    if (err?.name === 'AbortError') return
    if (myEpoch === voiceEpoch) showSubtitle('连接后端失败，请确认 uvicorn 正在运行')
  } finally {
    if (myEpoch === voiceEpoch) {
      isThinking.value = false
      activeVoiceAbort = null
    }
  }
}

async function playAudioWithLipSync(base64Audio, mime, expectedEpoch = null) {
  if (expectedEpoch !== null && expectedEpoch !== voiceEpoch) return
  stopCurrentAudio()
  if (!audioCtx) audioCtx = new AudioContext()
  if (audioCtx.state === 'suspended') await audioCtx.resume()
  if (expectedEpoch !== null && expectedEpoch !== voiceEpoch) return

  const audio = new Audio(`data:${mime};base64,${base64Audio}`)
  currentAudio = audio
  isPlayingAudio = true
  const source = audioCtx.createMediaElementSource(audio)
  analyser = audioCtx.createAnalyser()
  analyser.fftSize = 256
  lipDataArray = new Uint8Array(analyser.fftSize)
  source.connect(analyser)
  analyser.connect(audioCtx.destination)

  const updateLip = () => {
    if (currentAudio !== audio || audio.paused || audio.ended) {
      activeRenderer?.setLipSync(0)
      return
    }
    analyser.getByteTimeDomainData(lipDataArray)
    let sum = 0
    for (let i = 0; i < lipDataArray.length; i++) { const v = (lipDataArray[i] - 128) / 128; sum += v * v }
    activeRenderer?.setLipSync(Math.min(1, Math.sqrt(sum / lipDataArray.length) * 5.2))
    requestAnimationFrame(updateLip)
  }

  return new Promise((resolve) => {
    currentAudioResolve = resolve
    const finish = () => {
      if (currentAudio === audio) {
        currentAudio = null
        isPlayingAudio = false
        activeRenderer?.setLipSync(0)
      }
      if (currentAudioResolve === resolve) currentAudioResolve = null
      resolve()
    }
    audio.onplay = () => { requestAnimationFrame(updateLip) }
    audio.onended = finish
    audio.onerror = finish
    audio.play().catch(finish)
  })
}

async function fetchCharacters(retries = 10) {
  for (let i = 0; i < retries; i++) {
    try {
      const res = await fetch(`${API_BASE}/api/characters`)
      if (res.ok) {
        const data = await res.json()
        if (data.characters?.length) {
          characters.value = data.characters
          const savedId = localStorage.getItem('deskmate_last_char_id')
          if (savedId) {
            const idx = data.characters.findIndex((c) => c.id === savedId)
            if (idx >= 0) modelIndex.value = idx
          }
          return
        }
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 1500))
  }
}
async function fetchVoices() {
  try {
    const res = await fetch(`${API_BASE}/api/voices`)
    if (!res.ok) return
    const data = await res.json()
    voices.value = data.voices || []
  } catch {}
}

async function fetchSettings(autoPromptIfMissing = false) {
  try {
    const res = await fetch(`${API_BASE}/api/settings`)
    if (!res.ok) return
    const data = await res.json()
    settingsStatus.value = {
      is_configured: !!data.is_configured,
      llm_masked: data.llm_api_key_masked || '',
      vlm_masked: data.vlm_api_key_masked || ''
    }
    settingsForm.value = {
      llm_api_key: '',
      llm_base_url: data.llm_base_url || 'https://api.deepseek.com',
      llm_model: data.llm_model || 'deepseek-chat',
      vlm_api_key: '',
      vlm_base_url: data.vlm_base_url || 'https://api.siliconflow.cn/v1',
      vlm_model: data.vlm_model || 'Qwen/Qwen3-VL-32B-Instruct',
      game_vision_model: data.game_vision_model || 'Qwen/Qwen3-VL-8B-Instruct'
    }
    if (autoPromptIfMissing && !data.is_configured) {
      activeModal.value = 'settings'
      modalMsg.value = '欢迎使用桌灵！先填入你的 API Key 并点「保存生效」即可开始对话～'
      setIgnore(false)
    }
  } catch {}
}

async function testSettings() {
  submitting.value = true
  modalMsg.value = '正在测试接口连通性...'
  try {
    const res = await fetch(`${API_BASE}/api/settings/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settingsForm.value)
    })
    const data = await res.json()
    modalMsg.value = `${data.llm_ok ? '✅' : '❌'} ${data.llm_msg} ｜ ${data.vlm_ok ? '✅' : '❌'} ${data.vlm_msg}`
  } catch {
    modalMsg.value = '❌ 无法连接本地后端，请确认服务已启动'
  } finally {
    submitting.value = false
  }
}

async function saveSettings() {
  submitting.value = true
  modalMsg.value = '正在保存...'
  try {
    const res = await fetch(`${API_BASE}/api/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settingsForm.value)
    })
    const data = await res.json()
    if (!res.ok) throw new Error(data.detail || '保存失败')
    await fetchSettings(false)
    modalMsg.value = '✅ ' + (data.message || '配置已保存！')
    setTimeout(() => { if (activeModal.value === 'settings') activeModal.value = '' }, 1000)
  } catch (err) {
    modalMsg.value = '❌ ' + (err.message || '保存失败')
  } finally {
    submitting.value = false
  }
}

async function submitInstallModel() {
  if (!installForm.value.name.trim() || !selectedModelFile.value) {
    modalMsg.value = '请填写名称并选择 .zip 或 .vrm 文件'; return
  }
  submitting.value = true; modalMsg.value = '正在安装模型...'
  try {
    const form = new FormData()
    form.append('file', selectedModelFile.value)
    form.append('name', installForm.value.name.trim())
    form.append('voice', installForm.value.voice)
    form.append('prompt', installForm.value.prompt.trim())
    const res = await fetch(`${API_BASE}/api/characters/install`, { method: 'POST', body: form })
    const data = await res.json()
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
    characters.value.push(data.character)
    modelIndex.value = characters.value.length - 1
    localStorage.setItem('deskmate_last_char_id', data.character.id)
    activeModal.value = ''
    await loadCharacterModel(data.character)
  } catch (err) {
    modalMsg.value = err.message || '安装失败'
  } finally {
    submitting.value = false
  }
}

async function onBindExistingVoice(e) {
  const voiceId = e.target.value
  const form = new FormData()
  form.append('character_id', currentPreset.value.id)
  form.append('voice_id', voiceId)
  await fetch(`${API_BASE}/api/characters/bind-voice`, { method: 'POST', body: form })
  currentPreset.value.custom_voice_id = voiceId
  modalMsg.value = voiceId.startsWith('sf:') ? '已切换为云端 CosyVoice2 音色（免开9880）！' : (voiceId ? '已切换为本地 GPT-SoVITS 专属音色！' : '已切回默认云端 CosyVoice2 音色')
}

async function submitInstallVoice() {
  if (!voiceForm.value.name.trim() || !voiceFiles.value.pth || !voiceFiles.value.ref || !voiceForm.value.promptText.trim()) {
    modalMsg.value = '请填好音色名、.pth、参考音频和参考原话'; return
  }
  submitting.value = true; modalMsg.value = '正在保存语音包并绑定...'
  try {
    const form = new FormData()
    form.append('name', voiceForm.value.name.trim())
    form.append('prompt_text', voiceForm.value.promptText.trim())
    form.append('prompt_lang', voiceForm.value.promptLang)
    form.append('bind_character_id', currentPreset.value.id)
    form.append('pth_file', voiceFiles.value.pth)
    form.append('ref_audio', voiceFiles.value.ref)
    if (voiceFiles.value.ckpt) form.append('ckpt_file', voiceFiles.value.ckpt)
    const res = await fetch(`${API_BASE}/api/voices/install`, { method: 'POST', body: form })
    const data = await res.json()
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
    voices.value.push(data.voice)
    currentPreset.value.custom_voice_id = data.voice.id
    activeModal.value = ''
    showSubtitle(`已为 ${currentPreset.value.name} 装上「${data.voice.name}」声线！`, 4000)
  } catch (err) {
    modalMsg.value = err.message || '保存失败'
  } finally {
    submitting.value = false
  }
}

function selectModel(idx) {
  activeModal.value = ''
  if (idx === modelIndex.value) return
  modelIndex.value = idx
  localStorage.setItem('deskmate_last_char_id', currentPreset.value.id)
  loadCharacterModel(currentPreset.value)
}
function closeApp() { stopVadMode(); stopGameWatch(); window.deskmate?.closeWindow() }


async function greetAndAutoListen() {
  try {
    const form = new FormData()
    form.append('character_id', currentPreset.value.id)
    const res = await fetch(`${API_BASE}/api/greet`, { method: 'POST', body: form })
    if (res.ok) {
      const data = await res.json()
      activeRenderer?.applyEmotion(data.emotion || 'happy')
      showSubtitle(data.reply_text, 6000)
      if (data.audio_base64) {
        await playAudioWithLipSync(data.audio_base64, data.audio_mime || 'audio/mp3')
      } else if (data.reply_text && window.speechSynthesis) {
        const u = new SpeechSynthesisUtterance(data.reply_text)
        u.lang = 'zh-CN'
        window.speechSynthesis.speak(u)
      }
    }
  } catch {}
  // 打招呼的同时自动开启免按键监听（播放期间监听循环会自动静音防回声）
  if (!vadEnabled.value) {
    await toggleVadMode()
  }
}

onMounted(async () => {
  window.addEventListener('mousemove', onGlobalMouseMove)
  await fetchCharacters()
  await fetchVoices()
  await loadCharacterModel(currentPreset.value)
  await fetchSettings(true)
  await greetAndAutoListen()
})

onBeforeUnmount(() => {
  stopVadMode()
  stopGameWatch()
  window.removeEventListener('mousemove', onGlobalMouseMove)
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  stopCurrentAudio()
  activeRenderer?.destroy()
})
</script>

<style>
html, body, #app { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: transparent; user-select: none; }
.stage { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; background: transparent; }
.pet-hitbox { position: relative; width: 320px; height: 390px; cursor: grab; display: flex; flex-direction: column; align-items: center; }
.pet-hitbox:active { cursor: grabbing; }
.stage-host { width: 320px; height: 390px; position: relative; z-index: 1; }
.pet-canvas { display: block; width: 320px; height: 390px; }

.vad-dot { position: absolute; top: 14px; right: 16px; z-index: 22; width: 10px; height: 10px; border-radius: 50%; background: #10B981; box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.25); transition: transform 0.15s; }
.vad-dot.sleeping { background: #818CF8; box-shadow: 0 0 0 4px rgba(129, 140, 248, 0.3); }
.vad-dot.speaking { background: #EF4444; box-shadow: 0 0 0 6px rgba(239, 68, 68, 0.35); transform: scale(1.25); }
.status-pill { position: absolute; top: 10px; z-index: 20; padding: 4px 12px; border-radius: 999px; font-size: 11.5px; color: #FFF; background: rgba(15, 23, 42, 0.82); }
.bubble { position: absolute; top: 6px; max-width: 280px; z-index: 25; padding: 8px 12px; border-radius: 12px; font-size: 12px; line-height: 1.45; color: #0F172A; background: rgba(255, 255, 255, 0.95); box-shadow: 0 4px 14px rgba(0, 0, 0, 0.18); text-align: center; }

.bubble-ring { position: absolute; inset: 0; z-index: 35; pointer-events: none; }
.orb {
  position: absolute; left: 132px; top: 170px; width: 56px; height: 56px; border-radius: 50%;
  border: 1px solid rgba(125, 211, 252, 0.45);
  background: radial-gradient(circle at 30% 25%, rgba(56, 189, 248, 0.42), rgba(15, 23, 42, 0.86));
  backdrop-filter: blur(10px); color: #F8FAFC;
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.42), inset 0 1px 2px rgba(255, 255, 255, 0.35);
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 1px;
  cursor: pointer; opacity: 0; transform: translate(0, 0) scale(0.15);
  transition: transform 0.42s cubic-bezier(0.34, 1.56, 0.64, 1), opacity 0.28s ease, box-shadow 0.2s;
  pointer-events: none;
}
.bubble-ring.open .orb { opacity: 1; pointer-events: auto; }
.bubble-ring.open .orb:hover { box-shadow: 0 0 18px rgba(56, 189, 248, 0.75); filter: brightness(1.15); }
.bubble-ring.open .orb-1 { transform: translate(-112px, -86px) scale(1); transition-delay: 0ms; animation: floatOrb1 3.2s ease-in-out 0.45s infinite alternate; }
.bubble-ring.open .orb-2 { transform: translate(-124px, -6px) scale(1); transition-delay: 50ms; animation: floatOrb2 3.5s ease-in-out 0.5s infinite alternate; }
.bubble-ring.open .orb-3 { transform: translate(-106px, 76px) scale(1); transition-delay: 100ms; animation: floatOrb3 3.1s ease-in-out 0.55s infinite alternate; }
.bubble-ring.open .orb-4 { transform: translate(112px, -86px) scale(1); transition-delay: 25ms; animation: floatOrb4 3.4s ease-in-out 0.48s infinite alternate; }
.bubble-ring.open .orb-5 { transform: translate(124px, -6px) scale(1); transition-delay: 75ms; animation: floatOrb5 3.0s ease-in-out 0.52s infinite alternate; }
.bubble-ring.open .orb-7 { transform: translate(0px, 136px) scale(1); transition-delay: 150ms; animation: floatOrb7 3.2s ease-in-out 0.6s infinite alternate; }
@keyframes floatOrb7 { from { transform: translate(0px, 136px); } to { transform: translate(0px, 130px); } }
.bubble-ring.open .orb-8 { transform: translate(0px, -130px) scale(1); transition-delay: 140ms; animation: floatOrb8 3.2s ease-in-out 0.56s infinite alternate; }
@keyframes floatOrb8 { from { transform: translate(0px, -130px); } to { transform: translate(0px, -136px); } }
.bubble-ring.open .orb-6 { transform: translate(106px, 76px) scale(1); transition-delay: 125ms; animation: floatOrb6 3.3s ease-in-out 0.58s infinite alternate; }
@keyframes floatOrb1 { from { transform: translate(-112px, -86px); } to { transform: translate(-112px, -93px); } }
@keyframes floatOrb2 { from { transform: translate(-124px, -6px); } to { transform: translate(-124px, -13px); } }
@keyframes floatOrb3 { from { transform: translate(-106px, 76px); } to { transform: translate(-106px, 69px); } }
@keyframes floatOrb4 { from { transform: translate(112px, -86px); } to { transform: translate(112px, -93px); } }
@keyframes floatOrb5 { from { transform: translate(124px, -6px); } to { transform: translate(124px, -13px); } }
@keyframes floatOrb6 { from { transform: translate(106px, 76px); } to { transform: translate(106px, 69px); } }

.orb-active { border-color: rgba(52, 211, 153, 0.8); background: radial-gradient(circle at 30% 25%, rgba(16, 185, 129, 0.55), rgba(6, 78, 59, 0.9)); }
.game-dot { position: absolute; top: 14px; right: 32px; z-index: 22; width: 10px; height: 10px; border-radius: 50%; background: #F59E0B; box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.3); }
.orb-game { border-color: rgba(251, 191, 36, 0.85); background: radial-gradient(circle at 30% 25%, rgba(245, 158, 11, 0.6), rgba(120, 53, 15, 0.92)); }
.orb-voice { border-color: rgba(196, 181, 253, 0.65); background: radial-gradient(circle at 30% 25%, rgba(139, 92, 246, 0.48), rgba(30, 27, 75, 0.88)); }
.orb-danger { border-color: rgba(252, 165, 165, 0.6); background: radial-gradient(circle at 30% 25%, rgba(239, 68, 68, 0.45), rgba(69, 10, 10, 0.88)); }
.orb-icon { font-size: 16px; line-height: 1.1; }
.orb-text { font-size: 10px; font-weight: 600; }

.modal-card { position: absolute; top: 10px; width: 294px; z-index: 40; padding: 11px; border-radius: 14px; background: rgba(15, 23, 42, 0.95); color: #F8FAFC; box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45); border: 1px solid rgba(148, 163, 184, 0.2); display: flex; flex-direction: column; gap: 6px; cursor: default; }
.modal-scroll { max-height: 360px; overflow-y: auto; }
.modal-scroll::-webkit-scrollbar, .role-grid::-webkit-scrollbar { width: 4px; }
.modal-scroll::-webkit-scrollbar-thumb, .role-grid::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, 0.4); border-radius: 4px; }
.modal-title { font-size: 13px; font-weight: 700; color: #38BDF8; }
.mini-label { font-size: 11px; color: #CBD5E1; margin-top: 2px; }
.divider { font-size: 11px; color: #94A3B8; text-align: center; margin: 4px 0 2px; border-top: 1px solid #334155; padding-top: 6px; }
.field { width: 100%; box-sizing: border-box; padding: 5px 8px; border-radius: 7px; border: 1px solid #334155; background: #1E293B; color: #F8FAFC; font-size: 12px; outline: none; }
.field-area { height: 50px; resize: none; font-family: inherit; }
.file-input { font-size: 11px; color: #CBD5E1; }
.install-msg { font-size: 11px; color: #FBBF24; }
.role-grid { display: flex; flex-direction: column; gap: 5px; max-height: 240px; overflow-y: auto; }
.role-item { width: 100%; box-sizing: border-box; border: 1px solid rgba(148, 163, 184, 0.2); background: rgba(30, 41, 59, 0.8); color: #F1F5F9; padding: 7px 10px; border-radius: 9px; font-size: 12px; cursor: pointer; display: flex; align-items: center; justify-content: space-between; }
.role-item:hover { background: rgba(56, 189, 248, 0.2); }
.role-item.selected { border-color: #38BDF8; background: rgba(27, 77, 92, 0.65); color: #7DD3FC; font-weight: 600; }
.role-badges { display: flex; align-items: center; gap: 4px; }
.type-tag { font-size: 9.5px; padding: 1px 5px; border-radius: 4px; font-weight: 700; }
.tag-2d { background: rgba(14, 165, 233, 0.25); color: #7DD3FC; }
.tag-3d { background: rgba(168, 85, 247, 0.3); color: #D8B4FE; }
.del-btn { border: none; border-radius: 5px; padding: 1px 6px; font-size: 10px; color: #FECACA; background: rgba(220, 38, 38, 0.35); cursor: pointer; }
.del-btn:hover { background: rgba(220, 38, 38, 0.75); color: #FFF; }
.role-tag { font-size: 10px; padding: 1px 6px; border-radius: 999px; background: rgba(56, 189, 248, 0.25); }
.modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 4px; }
.btn { border: none; border-radius: 999px; padding: 4px 11px; font-size: 12px; color: #FFF; background: #1B4D5C; cursor: pointer; }
.btn-talk { background: #059669; font-weight: 600; }
.btn-close { background: #475569; }
</style>