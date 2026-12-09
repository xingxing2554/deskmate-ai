const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('deskmate', {
  setIgnoreMouse: (ignore) => ipcRenderer.send('window:set-ignore-mouse', ignore),
  dragStart: () => ipcRenderer.send('window:drag-start'),
  dragMove: () => ipcRenderer.send('window:drag-move'),
  dragEnd: () => ipcRenderer.send('window:drag-end'),
  closeWindow: () => ipcRenderer.send('window:close')
})