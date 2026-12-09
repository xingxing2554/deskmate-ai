import fs from 'fs'
let vue = fs.readFileSync('src/App.vue', 'utf8')

// 移除误插进 catch 块的 quit_app
vue = vue.replace("if (pendingActions.some((a) => a.action === 'quit_app')) { setTimeout(() => closeApp(), 2200) }\n  } finally {", "} finally {")

// 在 runUiActions 中新增 disable_vad，并将 quit_app 设为说完告别语后稳稳退出
vue = vue.replace(
  "} else if (item.action === 'sleep') {",
  "} else if (item.action === 'disable_vad') {\n      stopVadMode()\n    } else if (item.action === 'sleep') {"
)
vue = vue.replace(
  "    await runUiActions(pendingActions.filter((a) => a.action !== 'quit_app'))",
  "    await runUiActions(pendingActions)"
)
vue = vue.replace(
  "    } else if (item.action === 'quit_app') {\n      setTimeout(() => closeApp(), 1500)\n    }",
  "    } else if (item.action === 'quit_app') {\n      setTimeout(() => closeApp(), 2800)\n    }"
)

fs.writeFileSync('src/App.vue', vue, 'utf8')
console.log('>>> 前端关闭语音模式 + 语音退出软件修复完成！')