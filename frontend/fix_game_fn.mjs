import fs from 'fs'
let code = fs.readFileSync('src/App.vue', 'utf8')

const gameScript = `
const gameWatchEnabled = ref(false)
let gameWatchTimer = null
let gameWatchBusy = false

async function runGameWatchTick() {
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
  gameWatchTimer = setInterval(runGameWatchTick, 4500)
}

function stopGameWatch() {
  gameWatchEnabled.value = false
  if (gameWatchTimer) { clearInterval(gameWatchTimer); gameWatchTimer = null }
}
`

if (!code.includes('function toggleGameWatch')) {
  code = code.replace('function playRandomExpression()', gameScript + '\nfunction playRandomExpression()')
  code = code.replace('function closeApp() { stopVadMode();', 'function closeApp() { stopVadMode(); stopGameWatch();')
  code = code.replace('onBeforeUnmount(() => {\n  stopVadMode()', 'onBeforeUnmount(() => {\n  stopVadMode()\n  stopGameWatch()')
}

fs.writeFileSync('src/App.vue', code, 'utf8')
console.log('>>> toggleGameWatch 函数补全成功！')