import fs from 'fs'
let code = fs.readFileSync('src/App.vue', 'utf8')

// 1. 右侧中间气泡升级为“🎮 陪玩模式”开关
code = code.replace(
  `<button class="orb orb-5" @click="onBubbleAction(playRandomExpression)">
          <span class="orb-icon">✨</span>
          <span class="orb-text">换表情</span>
        </button>`,
  `<button class="orb orb-5" :class="{ 'orb-game': gameWatchEnabled }" @click="onBubbleAction(toggleGameWatch)">
          <span class="orb-icon">🎮</span>
          <span class="orb-text">{{ gameWatchEnabled ? '陪玩中' : '陪玩' }}</span>
        </button>`
)

// 2. 增加陪玩状态小橙点
code = code.replace(
  `<div v-if="vadEnabled && !activeModal" class="vad-dot" :class="{ speaking: vadSpeaking }"></div>`,
  `<div v-if="vadEnabled && !activeModal" class="vad-dot" :class="{ speaking: vadSpeaking }"></div>
      <div v-if="gameWatchEnabled && !activeModal" class="game-dot" title="实时看屏陪玩中"></div>`
)

// 3. 注入定时看屏轮询逻辑
const gameScript = `
const gameWatchEnabled = ref(false)
let gameWatchTimer = null
let gameWatchBusy = false

function toggleGameWatch() {
  if (gameWatchEnabled.value) {
    stopGameWatch()
    showSubtitle('已关闭游戏陪玩模式', 2000)
    return
  }
  gameWatchEnabled.value = true
  showSubtitle('游戏陪玩已开启！我会帮你看着画面，死了安慰你、出货夸你！', 3200)
  gameWatchTimer = setInterval(async () => {
    if (!gameWatchEnabled.value || gameWatchBusy || isThinking.value || vadSpeaking.value) return
    if (currentAudio && !currentAudio.paused && !currentAudio.ended) return
    gameWatchBusy = true
    try {
      const form = new FormData()
      form.append('character_id', currentPreset.value.id)
      const res = await fetch(\`\${API_BASE}/api/game-watch/tick\`, { method: 'POST', body: form })
      if (!res.ok) return
      const data = await res.json()
      if (data.should_speak && data.reply_text) {
        activeRenderer?.applyEmotion(data.emotion)
        showSubtitle(data.reply_text, 9000)
        if (data.audio_base64) {
          await playAudioWithLipSync(data.audio_base64, data.audio_mime || 'audio/mp3')
        }
      }
    } catch {} finally {
      gameWatchBusy = false
    }
  }, 4500)
}

function stopGameWatch() {
  gameWatchEnabled.value = false
  if (gameWatchTimer) { clearInterval(gameWatchTimer); gameWatchTimer = null }
}
`

if (!code.includes('toggleGameWatch')) {
  code = code.replace('function playRandomExpression()', gameScript + '\nfunction playRandomExpression()')
  code = code.replace('function closeApp() { stopVadMode();', 'function closeApp() { stopVadMode(); stopGameWatch();')
  code = code.replace('onBeforeUnmount(() => {\n  stopVadMode()', 'onBeforeUnmount(() => {\n  stopVadMode()\n  stopGameWatch()')
}

// 4. 陪玩橙光样式
if (!code.includes('.orb-game')) {
  code = code.replace(
    '.orb-voice {',
    '.game-dot { position: absolute; top: 14px; right: 32px; z-index: 22; width: 10px; height: 10px; border-radius: 50%; background: #F59E0B; box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.3); }\n.orb-game { border-color: rgba(251, 191, 36, 0.85); background: radial-gradient(circle at 30% 25%, rgba(245, 158, 11, 0.6), rgba(120, 53, 15, 0.92)); }\n.orb-voice {'
  )
}

fs.writeFileSync('src/App.vue', code, 'utf8')
console.log('>>> 前端陪玩模式气泡升级完成！')