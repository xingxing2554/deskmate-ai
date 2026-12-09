import fs from 'fs'
let code = fs.readFileSync('src/App.vue', 'utf8')

// 1. 兜底默认角色加上 builtin: true
code = code.replace(
  "{ id: 'haru', name: 'Haru', modelType: 'live2d', custom_voice_id: '',",
  "{ id: 'haru', name: 'Haru', modelType: 'live2d', builtin: true, custom_voice_id: '',"
)

// 2. 启动时若后端还在加载 Whisper，自动每 1.5 秒重试拉取角色列表（最多 10 次）
const oldFetch = `async function fetchCharacters() {
  try {
    const res = await fetch(\`\${API_BASE}/api/characters\`)
    if (!res.ok) return
    const data = await res.json()
    if (data.characters?.length) characters.value = data.characters
  } catch {}
}`

const newFetch = `async function fetchCharacters(retries = 10) {
  for (let i = 0; i < retries; i++) {
    try {
      const res = await fetch(\`\${API_BASE}/api/characters\`)
      if (res.ok) {
        const data = await res.json()
        if (data.characters?.length) {
          characters.value = data.characters
          return
        }
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 1500))
  }
}`

if (code.includes(oldFetch)) {
  code = code.replace(oldFetch, newFetch)
}

// 3. 修复 .role-item 宽度溢出导致“删”按钮被裁切和出现横向滚动条
code = code.replace(
  '.role-item { width: 100%; border:',
  '.role-item { width: 100%; box-sizing: border-box; border:'
)

fs.writeFileSync('src/App.vue', code, 'utf8')
console.log('>>> 自动重连 + 弹窗样式修复完成！')