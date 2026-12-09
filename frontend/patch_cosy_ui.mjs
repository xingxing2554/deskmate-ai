import fs from 'fs'
let vue = fs.readFileSync('src/App.vue', 'utf8')

const oldSelect = `<select class="field" :value="currentPreset.custom_voice_id || ''" @change="onBindExistingVoice">
          <option value="">默认 edge-tts 音色</option>
          <option v-for="v in voices" :key="v.id" :value="v.id">GPT-SoVITS：{{ v.name }}</option>
        </select>`

const newSelect = `<select class="field" :value="currentPreset.custom_voice_id || ''" @change="onBindExistingVoice">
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
        </select>`

if (vue.includes(oldSelect)) {
  vue = vue.replace(oldSelect, newSelect)
  vue = vue.replace(
    "modalMsg.value = voiceId ? '已切换为 GPT-SoVITS 专属音色！' : '已切回默认 edge-tts 音色'",
    "modalMsg.value = voiceId.startsWith('sf:') ? '已切换为云端 CosyVoice2 音色（免开9880）！' : (voiceId ? '已切换为本地 GPT-SoVITS 专属音色！' : '已切回默认云端 CosyVoice2 音色')"
  )
  fs.writeFileSync('src/App.vue', vue, 'utf8')
  console.log('>>> 前端云端 CosyVoice2 音色菜单升级完成！')
} else {
  console.log('>>> 未匹配到音色下拉框，请检查 App.vue')
}