import fs from 'fs'
let code = fs.readFileSync('src/App.vue', 'utf8')

if (!code.includes('orb-7')) {
  code = code.replace(
    `<button class="orb orb-6 orb-danger" @click="closeApp">
          <span class="orb-icon">✕</span>
          <span class="orb-text">退出</span>
        </button>`,
    `<button class="orb orb-6 orb-danger" @click="closeApp">
          <span class="orb-icon">✕</span>
          <span class="orb-text">退出</span>
        </button>
        <button class="orb orb-7" @click="onBubbleAction(playRandomExpression)">
          <span class="orb-icon">✨</span>
          <span class="orb-text">换表情</span>
        </button>`
  )
  code = code.replace(
    '.bubble-ring.open .orb-6 {',
    '.bubble-ring.open .orb-7 { transform: translate(0px, 136px) scale(1); transition-delay: 150ms; animation: floatOrb7 3.2s ease-in-out 0.6s infinite alternate; }\n@keyframes floatOrb7 { from { transform: translate(0px, 136px); } to { transform: translate(0px, 130px); } }\n.bubble-ring.open .orb-6 {'
  )
  fs.writeFileSync('src/App.vue', code, 'utf8')
  console.log('>>> 已升级为 7 气泡对称阵！')
}