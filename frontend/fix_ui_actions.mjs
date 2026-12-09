import fs from 'fs'

// 1. 修复 App.vue 中 runUiActions 插错位置的问题
let vue = fs.readFileSync('src/App.vue', 'utf8')
vue = vue.replaceAll("await runUiActions(pendingActions.filter((a) => a.action !== 'quit_app'))\n    ", '')
vue = vue.replace(
  '    activeRenderer?.applyEmotion(data.emotion)\n    showSubtitle(data.reply_text, 9000)\n',
  "    activeRenderer?.applyEmotion(data.emotion)\n    showSubtitle(data.reply_text, 9000)\n    await runUiActions(pendingActions.filter((a) => a.action !== 'quit_app'))\n"
)
fs.writeFileSync('src/App.vue', vue, 'utf8')

// 2. 修复 Electron 后台日志中文乱码
let main = fs.readFileSync('electron/main.cjs', 'utf8')
main = main.replace(
  "{ cwd: backendDir, windowsHide: true, stdio: 'pipe' }",
  "{ cwd: backendDir, windowsHide: true, stdio: 'pipe', env: { ...process.env, PYTHONIOENCODING: 'utf-8' } }"
)
fs.writeFileSync('electron/main.cjs', main, 'utf8')

console.log('>>> 语音控软件执行位置 + 中文日志编码已修好！')