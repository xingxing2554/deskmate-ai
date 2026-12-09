const { app, BrowserWindow, ipcMain, screen, Tray, Menu, shell, nativeImage } = require('electron')
const { spawn, exec } = require('child_process')
const fs = require('fs')
const path = require('path')

app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required')

// 单实例锁：防止重复双击开出两个桌宠导致 8000 端口冲突
const gotLock = app.requestSingleInstanceLock()
if (!gotLock) {
  app.quit()
}

const WIN_WIDTH = 340
const WIN_HEIGHT = 420
let mainWindow = null
let tray = null
let dragOrigin = null
let backendProc = null

const posFile = path.join(app.getPath('userData'), 'window-pos.json')

function loadWindowPos() {
  const { width: workW, height: workH } = screen.getPrimaryDisplay().workAreaSize
  const fallback = { x: workW - WIN_WIDTH - 40, y: workH - WIN_HEIGHT - 20 }
  try {
    if (fs.existsSync(posFile)) {
      const saved = JSON.parse(fs.readFileSync(posFile, 'utf8'))
      if (typeof saved.x === 'number' && typeof saved.y === 'number') {
        const x = Math.max(-100, Math.min(saved.x, workW - 80))
        const y = Math.max(0, Math.min(saved.y, workH - 80))
        return { x, y }
      }
    }
  } catch {}
  return fallback
}

function saveWindowPos() {
  if (!mainWindow || mainWindow.isDestroyed()) return
  try {
    const { x, y } = mainWindow.getBounds()
    fs.writeFileSync(posFile, JSON.stringify({ x, y }), 'utf8')
  } catch {}
}

function startBackendSilently() {
  const commonEnv = {
    ...process.env,
    PYTHONIOENCODING: 'utf-8',
    ...(app.isPackaged ? { DESKMATE_DATA_DIR: app.getPath('userData') } : {})
  }

  if (app.isPackaged) {
    const backendDir = path.join(process.resourcesPath, 'backend')
    const backendExe = path.join(backendDir, 'deskmate-backend.exe')
    if (!fs.existsSync(backendExe)) {
      console.error('[Backend] 未找到打包后的后端程序:', backendExe)
      return
    }
    backendProc = spawn(backendExe, [], {
      cwd: backendDir,
      windowsHide: true,
      stdio: 'pipe',
      env: commonEnv
    })
  } else {
    const backendDir = path.resolve(__dirname, '..', '..', 'backend')
    const pyExe = path.join(backendDir, '.venv', 'Scripts', 'python.exe')
    if (!fs.existsSync(pyExe)) return
    backendProc = spawn(
      pyExe,
      ['-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000'],
      { cwd: backendDir, windowsHide: true, stdio: 'pipe', env: commonEnv }
    )
  }

  backendProc.stdout?.on('data', (d) => process.stdout.write(`[Backend] ${d}`))
  backendProc.stderr?.on('data', (d) => process.stderr.write(`[Backend] ${d}`))
}

function killBackendTree() {
  if (backendProc && backendProc.pid) {
    exec(`taskkill /PID ${backendProc.pid} /T /F`, () => {})
    backendProc = null
  }
}

function createTray() {
  try {
    const iconPath = app.isPackaged
      ? path.join(process.resourcesPath, 'icon.png')
      : path.join(__dirname, '..', 'build', 'icon.png')
    const icon = fs.existsSync(iconPath)
      ? nativeImage.createFromPath(iconPath).resize({ width: 16, height: 16 })
      : nativeImage.createEmpty()
    tray = new Tray(icon)
    tray.setToolTip('DeskMate AI 桌灵')
    const menu = Menu.buildFromTemplate([
      {
        label: '显示并置顶桌宠',
        click: () => {
          if (mainWindow && !mainWindow.isDestroyed()) {
            mainWindow.show()
            mainWindow.setAlwaysOnTop(true, 'screen-saver')
          }
        }
      },
      {
        label: '打开插件市场 (Hub)',
        click: () => shell.openExternal('http://127.0.0.1:8000/hub')
      },
      {
        label: '打开用户配置目录',
        click: () => shell.openPath(app.getPath('userData'))
      },
      { type: 'separator' },
      {
        label: '退出 DeskMate AI',
        click: () => {
          saveWindowPos()
          killBackendTree()
          app.quit()
        }
      }
    ])
    tray.setContextMenu(menu)
  } catch (e) {
    console.warn('创建系统托盘失败:', e)
  }
}

function createWindow() {
  const { x, y } = loadWindowPos()
  mainWindow = new BrowserWindow({
    width: WIN_WIDTH,
    height: WIN_HEIGHT,
    x,
    y,
    transparent: true,
    frame: false,
    alwaysOnTop: true,
    resizable: false,
    hasShadow: false,
    backgroundColor: '#00000000',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false
    }
  })
  mainWindow.setAlwaysOnTop(true, 'screen-saver')
  mainWindow.setIgnoreMouseEvents(true, { forward: true })

  if (app.isPackaged) {
    mainWindow.loadFile(path.join(__dirname, '..', 'dist', 'index.html'))
  } else {
    mainWindow.loadURL('http://localhost:5173')
  }
}

app.on('second-instance', () => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.show()
    mainWindow.setAlwaysOnTop(true, 'screen-saver')
  }
})

ipcMain.on('window:set-ignore-mouse', (_e, ignore) => {
  if (!mainWindow || mainWindow.isDestroyed()) return
  mainWindow.setIgnoreMouseEvents(ignore, { forward: true })
})

ipcMain.on('window:drag-start', () => {
  if (!mainWindow || mainWindow.isDestroyed()) return
  const cursor = screen.getCursorScreenPoint()
  const bounds = mainWindow.getBounds()
  dragOrigin = { cursorX: cursor.x, cursorY: cursor.y, winX: bounds.x, winY: bounds.y }
})

ipcMain.on('window:drag-move', () => {
  if (!mainWindow || mainWindow.isDestroyed() || !dragOrigin) return
  const cursor = screen.getCursorScreenPoint()
  mainWindow.setBounds({
    x: Math.round(dragOrigin.winX + (cursor.x - dragOrigin.cursorX)),
    y: Math.round(dragOrigin.winY + (cursor.y - dragOrigin.cursorY)),
    width: WIN_WIDTH,
    height: WIN_HEIGHT
  })
})

ipcMain.on('window:drag-end', () => {
  dragOrigin = null
  saveWindowPos()
})

ipcMain.on('window:close', () => {
  saveWindowPos()
  killBackendTree()
  app.quit()
})

app.whenReady().then(() => {
  startBackendSilently()
  createWindow()
  createTray()
})

app.on('will-quit', () => {
  saveWindowPos()
  killBackendTree()
})

app.on('window-all-closed', () => {
  killBackendTree()
  app.quit()
})
