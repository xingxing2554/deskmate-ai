import * as PIXI from 'pixi.js'
import { Live2DModel } from 'pixi-live2d-display/cubism4'

Live2DModel.registerTicker(PIXI.Ticker)

const EMOTION_KEYWORDS = {
  happy: ['happy', 'smile', 'joy', 'laugh', 'star', '笑', '开心', '高兴', '星星', '眼', '乐'],
  surprised: ['surprise', 'shock', 'wow', '惊', '惊讶', '吃惊', '懵'],
  shy: ['shy', 'blush', 'embarrass', '害羞', '脸红', '红晕'],
  sad: ['sad', 'cry', 'tear', '委屈', '难过', '哭', '伤心', '汗'],
  angry: ['angry', 'mad', '生气', '怒', '黑脸', '气']
}

export class Live2DAdapter {
  constructor(container, width = 320, height = 390) {
    this.container = container
    this.width = width
    this.height = height
    this.lipSyncValue = 0
    this.canvas = document.createElement('canvas')
    this.canvas.className = 'pet-canvas'
    this.container.appendChild(this.canvas)

    this.app = new PIXI.Application({
      view: this.canvas,
      width,
      height,
      backgroundAlpha: 0,
      antialias: true,
      resolution: window.devicePixelRatio || 1,
      autoDensity: true
    })
    this.app.ticker.maxFPS = 60
    this.model = null
  }

  async load(url) {
    const model = await Live2DModel.from(url, { autoInteract: false })
    const scale = Math.min(280 / model.width, 350 / model.height)
    model.scale.set(scale)
    model.anchor.set(0.5, 0.5)
    model.x = this.width / 2
    model.y = this.height / 2 + 5
    model.internalModel.on('beforeModelUpdate', () => {
      if (this.lipSyncValue > 0.01) {
        model.internalModel.coreModel.setParameterValueById('ParamMouthOpenY', this.lipSyncValue)
      }
    })
    this.app.stage.addChild(model)
    this.model = model
  }

  setLipSync(v) { this.lipSyncValue = v }

  lookAt(localX, localY) {
    if (this.model) this.model.focus(localX, localY)
  }

  playRandomMotion() {
    if (!this.model) return
    const defs = this.model.internalModel?.motionManager?.definitions || {}
    const groups = Object.keys(defs).filter((g) => defs[g]?.length > 0)
    const active = groups.filter((g) => g.toLowerCase() !== 'idle')
    const pool = active.length > 0 ? active : groups
    if (pool.length) this.model.motion(pool[Math.floor(Math.random() * pool.length)])
  }

  playRandomExpression() {
    if (this.model) this.model.expression()
  }

  applyEmotion(emotion) {
    if (!this.model || !emotion || emotion === 'neutral') return
    const defs = this.model.internalModel?.motionManager?.expressionManager?.definitions || []
    const keywords = EMOTION_KEYWORDS[emotion] || []
    let matched = -1
    for (let i = 0; i < defs.length; i++) {
      const label = `${defs[i].Name || ''} ${defs[i].File || ''}`.toLowerCase()
      if (keywords.some((kw) => label.includes(kw))) { matched = i; break }
    }
    if (matched >= 0) this.model.expression(matched)
    else if (defs.length > 0) this.model.expression()
    this.playRandomMotion()
  }

  destroy() {
    if (this.model) {
      this.app.stage.removeChild(this.model)
      this.model.destroy({ children: true, texture: true, baseTexture: true })
      this.model = null
    }
    this.app?.destroy(true)
    this.canvas?.remove()
  }
}