import fs from 'fs'
let code = fs.readFileSync('src/App.vue', 'utf8')

// 1. 增加休眠状态标识（右上角圆点休眠时变柔和蓝紫色）
code = code.replace(
  `const vadEnabled = ref(false)\nconst vadSpeaking = ref(false)`,
  `const vadEnabled = ref(false)\nconst vadSpeaking = ref(false)\nconst isSleeping = ref(false)`
)
code = code.replace(
  `<div v-if="vadEnabled && !activeModal" class="vad-dot" :class="{ speaking: vadSpeaking }"></div>`,
  `<div v-if="vadEnabled && !activeModal" class="vad-dot" :class="{ speaking: vadSpeaking, sleeping: isSleeping }" :title="isSleeping ? '休眠待命中（喊我名字唤醒）' : '自动监听中'"></div>`
)
code = code.replace(
  `.vad-dot.speaking {`,
  `.vad-dot.sleeping { background: #818CF8; box-shadow: 0 0 0 4px rgba(129, 140, 248, 0.3); }\n.vad-dot.speaking {`
)

// 2. 启动自动还原上次选中的角色模型
code = code.replace(
  `if (data.characters?.length) {\n          characters.value = data.characters\n          return\n        }`,
  `if (data.characters?.length) {\n          characters.value = data.characters\n          const savedId = localStorage.getItem('deskmate_last_char_id')\n          if (savedId) {\n            const idx = data.characters.findIndex((c) => c.id === savedId)\n            if (idx >= 0) modelIndex.value = idx\n          }\n          return\n        }`
)

// 切换或安装模型时持久化角色 ID
code = code.replace(
  `function selectModel(idx) {\n  activeModal.value = ''\n  if (idx === modelIndex.value) return\n  modelIndex.value = idx\n  loadCharacterModel(currentPreset.value)\n}`,
  `function selectModel(idx) {\n  activeModal.value = ''\n  if (idx === modelIndex.value) return\n  modelIndex.value = idx\n  localStorage.setItem('deskmate_last_char_id', currentPreset.value.id)\n  loadCharacterModel(currentPreset.value)\n}`
)
code = code.replace(
  `modelIndex.value = characters.value.length - 1\n    activeModal.value = ''`,
  `modelIndex.value = characters.value.length - 1\n    localStorage.setItem('deskmate_last_char_id', data.character.id)\n    activeModal.value = ''`
)

// 3. 发送语音时附带 sleeping 状态，并执行后端返回的 ui_actions
code = code.replace(
  `form.append('character_id', currentPreset.value.id)\n    const res = await fetch(\`\${API_BASE}/api/voice-chat\`, { method: 'POST', body: form })`,
  `form.append('character_id', currentPreset.value.id)\n    form.append('sleeping', String(isSleeping.value))\n    const res = await fetch(\`\${API_BASE}/api/voice-chat\`, { method: 'POST', body: form })`
)

const uiActionRunner = `
async function runUiActions(actions) {
  if (!actions?.length) return
  for (const item of actions) {
    if (item.action === 'wake') {
      isSleeping.value = false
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
      setTimeout(() => closeApp(), 1500)
    }
  }
}
`

if (!code.includes('function runUiActions')) {
  code = code.replace('async function sendVoiceToBackend(blob) {', uiActionRunner + '\nasync function sendVoiceToBackend(blob) {')
  code = code.replace(
    `if (!data.reply_text) { subtitle.value = ''; return }`,
    `if (!data.reply_text) { subtitle.value = ''; return }\n    const pendingActions = data.ui_actions || []`
  )
  code = code.replace(
    `if (data.audio_base64) {`,
    `await runUiActions(pendingActions.filter((a) => a.action !== 'quit_app'))\n    if (data.audio_base64) {`
  )
  code = code.replace(
    `} finally {\n    isThinking.value = false\n  }`,
    `if (pendingActions.some((a) => a.action === 'quit_app')) { setTimeout(() => closeApp(), 2200) }\n  } finally {\n    isThinking.value = false\n  }`
  )
}

fs.writeFileSync('src/App.vue', code, 'utf8')
console.log('>>> 前端状态持久化 + 语音总控指令执行升级完成！')