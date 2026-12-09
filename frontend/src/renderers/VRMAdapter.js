import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm'

const VRM_EMOTION_MAP = {
  happy: 'happy',
  surprised: 'surprised',
  shy: 'relaxed',
  sad: 'sad',
  angry: 'angry'
}

export class VRMAdapter {
  constructor(container, width = 320, height = 390) {
    this.container = container
    this.width = width
    this.height = height
    this.vrm = null
    this.lipSyncValue = 0
    this.activeEmotion = ''
    this.emotionClearAt = 0
    this.bounceAmp = 0
    this.rafId = null
    this.lastFrame = 0
    this.clock = new THREE.Clock()

    this.scene = new THREE.Scene()
    this.camera = new THREE.PerspectiveCamera(28, width / height, 0.1, 20)
    this.camera.position.set(0, 1.32, 2.35)
    this.camera.lookAt(0, 1.22, 0)

    this.renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true })
    this.renderer.setSize(width, height)
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    this.renderer.outputColorSpace = THREE.SRGBColorSpace
    this.renderer.domElement.className = 'pet-canvas'
    this.container.appendChild(this.renderer.domElement)

    // 柔和动漫三点打光
    const dirLight = new THREE.DirectionalLight(0xffffff, 1.8)
    dirLight.position.set(1.2, 2.0, 2.2)
    this.scene.add(dirLight)
    const ambLight = new THREE.AmbientLight(0xffffff, 0.9)
    this.scene.add(ambLight)

    this.lookAtTarget = new THREE.Object3D()
    this.lookAtTarget.position.set(0, 1.35, 2.0)
    this.camera.add(this.lookAtTarget)
    this.scene.add(this.camera)
  }

  async load(url) {
    const loader = new GLTFLoader()
    loader.register((parser) => new VRMLoaderPlugin(parser))
    const gltf = await loader.loadAsync(url)
    const vrm = gltf.userData.vrm
    if (!vrm) throw new Error('该文件不是有效的 VRM 模型')

    VRMUtils.removeUnnecessaryVertices(gltf.scene)
    VRMUtils.combineSkeletons(gltf.scene)
    VRMUtils.rotateVRM0(vrm)

    vrm.scene.traverse((obj) => { obj.frustumCulled = false })
    if (vrm.lookAt) vrm.lookAt.target = this.lookAtTarget

    // 脱离默认 T-Pose，设为自然垂手放松站姿
    this._setRelaxedPose(vrm)

    // 自动居中对齐头部和上半身
    const head = vrm.humanoid?.getNormalizedBoneNode('head')
    if (head) {
      const headPos = new THREE.Vector3()
      head.getWorldPosition(headPos)
      this.camera.position.set(0, headPos.y - 0.12, 2.05)
      this.camera.lookAt(0, headPos.y - 0.16, 0)
    }

    this.scene.add(vrm.scene)
    this.vrm = vrm
    this._startLoop()
  }

  _setRelaxedPose(vrm) {
    const h = vrm.humanoid
    if (!h) return
    const lArm = h.getNormalizedBoneNode('leftUpperArm')
    const rArm = h.getNormalizedBoneNode('rightUpperArm')
    const lFore = h.getNormalizedBoneNode('leftLowerArm')
    const rFore = h.getNormalizedBoneNode('rightLowerArm')
    if (lArm) lArm.rotation.z = -1.22
    if (rArm) rArm.rotation.z = 1.22
    if (lFore) lFore.rotation.z = -0.15
    if (rFore) rFore.rotation.z = 0.15
  }

  _startLoop() {
    const animate = (ts) => {
      this.rafId = requestAnimationFrame(animate)
      if (ts - this.lastFrame < 16.6) return
      this.lastFrame = ts

      const dt = Math.min(this.clock.getDelta(), 0.05)
      const t = this.clock.elapsedTime

      if (this.vrm) {
        // 轻微呼吸晃动 + 点击弹跳互动
        const chest = this.vrm.humanoid?.getNormalizedBoneNode('chest')
        if (chest) chest.rotation.x = Math.sin(t * 2.1) * 0.025
        if (this.bounceAmp > 0.001) {
          this.vrm.scene.position.y = Math.sin(t * 16) * this.bounceAmp
          this.bounceAmp *= 0.9
        } else {
          this.vrm.scene.position.y = 0
        }

        const em = this.vrm.expressionManager
        if (em) {
          // 自动眨眼
          const blink = (t % 4.3) > 4.15 ? 1 : 0
          em.setValue('blink', blink)
          // 实时口型同步
          em.setValue('aa', Math.min(1, this.lipSyncValue * 1.1))
          // 情绪表情（6秒后自动回正）
          if (this.activeEmotion && ts > this.emotionClearAt) {
            em.setValue(this.activeEmotion, 0)
            this.activeEmotion = ''
          }
        }
        this.vrm.update(dt)
      }
      this.renderer.render(this.scene, this.camera)
    }
    this.rafId = requestAnimationFrame(animate)
  }

  setLipSync(v) { this.lipSyncValue = v }

  lookAt(localX, localY) {
    const nx = (localX / this.width - 0.5) * 1.8
    const ny = -(localY / this.height - 0.45) * 1.2
    this.lookAtTarget.position.set(nx, ny, -1.5)
  }

  playRandomMotion() {
    this.bounceAmp = 0.045
  }

  playRandomExpression() {
    const keys = ['happy', 'surprised', 'relaxed', 'sad', 'angry']
    this.applyEmotion(keys[Math.floor(Math.random() * keys.length)])
  }

  applyEmotion(emotion) {
    if (!this.vrm?.expressionManager || !emotion || emotion === 'neutral') return
    const em = this.vrm.expressionManager
    if (this.activeEmotion) em.setValue(this.activeEmotion, 0)
    const vrmExpr = VRM_EMOTION_MAP[emotion] || emotion
    em.setValue(vrmExpr, 0.85)
    this.activeEmotion = vrmExpr
    this.emotionClearAt = performance.now() + 6000
    this.playRandomMotion()
  }

  destroy() {
    if (this.rafId) cancelAnimationFrame(this.rafId)
    if (this.vrm) {
      this.scene.remove(this.vrm.scene)
      VRMUtils.deepDispose(this.vrm.scene)
      this.vrm = null
    }
    this.renderer?.dispose()
    this.renderer?.domElement?.remove()
  }
}