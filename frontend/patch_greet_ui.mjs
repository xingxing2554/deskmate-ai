import fs from 'fs'
let vue = fs.readFileSync('src/App.vue', 'utf8')

const greetFn = `
async function greetAndAutoListen() {
  try {
    const form = new FormData()
    form.append('character_id', currentPreset.value.id)
    const res = await fetch(\`\${API_BASE}/api/greet\`, { method: 'POST', body: form })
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
`

if (!vue.includes('async function greetAndAutoListen')) {
  vue = vue.replace('onMounted(async () => {', greetFn + '\nonMounted(async () => {')
  vue = vue.replace(
    '  await loadCharacterModel(currentPreset.value)\n})',
    '  await loadCharacterModel(currentPreset.value)\n  await greetAndAutoListen()\n})'
  )
  // 去掉 toggleVadMode 开启时的覆盖气泡，避免顶掉大肥鱼的打招呼台词
  vue = vue.replace(
    "showSubtitle('已开启自动听，直接开口说话就行！', 2500)",
    "if (!subtitle.value) showSubtitle('已开启自动听，直接开口说话就行！', 2500)"
  )
  fs.writeFileSync('src/App.vue', vue, 'utf8')
  console.log('>>> 前端启动自动打招呼 + 自动开启监听升级完成！')
}