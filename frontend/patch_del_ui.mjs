import fs from 'fs'
let code = fs.readFileSync('src/App.vue', 'utf8')

const oldList = `<button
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
            </span>
          </button>`

const newList = `<div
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
          </div>`

if (code.includes(oldList)) {
  code = code.replace(oldList, newList)
}

const delFn = `
async function deleteCustomModel(char, idx) {
  try {
    const res = await fetch(\`\${API_BASE}/api/characters/\${encodeURIComponent(char.id)}\`, { method: 'DELETE' })
    if (!res.ok) return
    characters.value.splice(idx, 1)
    if (idx === modelIndex.value) {
      modelIndex.value = 0
      await loadCharacterModel(characters.value[0])
    } else if (idx < modelIndex.value) {
      modelIndex.value -= 1
    }
    showSubtitle(\`已删除模型「\${char.name}」\`, 2400)
  } catch {}
}
`

if (!code.includes('deleteCustomModel')) {
  code = code.replace('function selectModel(idx) {', delFn + '\nfunction selectModel(idx) {')
}

if (!code.includes('.del-btn')) {
  code = code.replace(
    '.role-tag {',
    '.del-btn { border: none; border-radius: 5px; padding: 1px 6px; font-size: 10px; color: #FECACA; background: rgba(220, 38, 38, 0.35); cursor: pointer; }\n.del-btn:hover { background: rgba(220, 38, 38, 0.75); color: #FFF; }\n.role-tag {'
  )
}

fs.writeFileSync('src/App.vue', code, 'utf8')
console.log('>>> 前端删除模型按钮升级完成！')