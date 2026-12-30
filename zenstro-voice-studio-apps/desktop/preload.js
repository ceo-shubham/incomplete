const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("zenstroDesktop", {
  getSetupState: () => ipcRenderer.invoke("setup:state"),
  startAutoInstall: () => ipcRenderer.invoke("setup:auto-install"),
  useExistingEngine: (pythonPath) => ipcRenderer.invoke("setup:use-existing", pythonPath),
  onSetupLog: (cb) => ipcRenderer.on("setup:log", (_ev, data) => cb(data)),
  onSetupProgress: (cb) => ipcRenderer.on("setup:progress", (_ev, data) => cb(data)),
});
