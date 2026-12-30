const { app, BrowserWindow, ipcMain, session, shell } = require("electron");
const { execFile, spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");
const engineMgr = require("./engine_manager");

let mainWindow = null;
let backendProc = null;
let backendPort = null;

function getEngineSrcDir() {
  if (app.isPackaged) {
    return path.join(process.resourcesPath, "engine_src");
  }
  return path.join(__dirname, "engine_src");
}

function getIconPath(ext = "png") {
  if (ext === "ico" && app.isPackaged) {
    return path.join(process.resourcesPath, "icon.ico");
  }
  return path.join(__dirname, "assets", `icon.${ext}`);
}

function sendSetupLog(message) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("setup:log", { message });
  }
}

function sendSetupProgress(payload) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("setup:progress", payload);
  }
}

function waitForServer(port, timeoutMs = 45000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const check = () => {
      const req = http.get(`http://127.0.0.1:${port}/api/health`, (res) => {
        res.resume();
        if (res.statusCode === 200) {
          resolve();
        } else if (Date.now() - start > timeoutMs) {
          reject(new Error(`Server responded with ${res.statusCode}`));
        } else {
          setTimeout(check, 400);
        }
      });
      req.on("error", () => {
        if (Date.now() - start > timeoutMs) {
          reject(new Error("Timed out waiting for local OmniVoice backend."));
        } else {
          setTimeout(check, 400);
        }
      });
    };
    check();
  });
}

async function launchStudioBackend(pythonExe) {
  const paths = engineMgr.getPaths(app);
  engineMgr.ensureDirs(paths);

  if (backendProc) {
    stopBackend();
  }

  backendPort = await engineMgr.findFreePort(18010);
  const engineSrcDir = getEngineSrcDir();

  sendSetupProgress({ text: `Starting local OmniVoice engine on port ${backendPort}...`, pct: 90 });
  sendSetupLog(`Launching Python backend: ${pythonExe}`);

  backendProc = spawn(pythonExe, ["-m", "app.main"], {
    cwd: engineSrcDir,
    windowsHide: true,
    env: {
      ...process.env,
      HOST: "127.0.0.1",
      PORT: String(backendPort),
      PYTHONPATH: engineSrcDir,
      ZENSTRO_DATA_DIR: paths.dataDir,
      PYTHONUNBUFFERED: "1",
    },
  });

  backendProc.stdout.on("data", (d) => sendSetupLog(d.toString().trim()));
  backendProc.stderr.on("data", (d) => sendSetupLog(d.toString().trim()));
  backendProc.on("exit", (code) => {
    sendSetupLog(`Backend exited with code ${code}`);
  });

  await waitForServer(backendPort);
  sendSetupProgress({ text: "ZENSTRO Voice Studio ready!", pct: 100, ok: true });

  if (mainWindow && !mainWindow.isDestroyed()) {
    await mainWindow.loadURL(`http://127.0.0.1:${backendPort}/`);
  }
}

function stopBackend() {
  if (!backendProc) return;
  const pid = backendProc.pid;
  backendProc = null;
  if (pid && process.platform === "win32") {
    execFile("taskkill", ["/PID", String(pid), "/T", "/F"], () => {});
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 960,
    minHeight: 680,
    title: "ZENSTRO Voice Studio",
    icon: getIconPath("png"),
    backgroundColor: "#ffffff",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http://127.0.0.1") || url.startsWith("http://localhost")) {
      return { action: "allow" };
    }
    shell.openExternal(url);
    return { action: "deny" };
  });

  mainWindow.loadFile(path.join(__dirname, "setup.html"));
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    session.defaultSession.setPermissionRequestHandler((_webContents, permission, callback) => {
      if (permission === "media" || permission === "microphone" || permission === "audioCapture") {
        callback(true);
        return;
      }
      callback(false);
    });

    if (app.isPackaged) {
      engineMgr.createDesktopShortcutIfNeeded(process.execPath, getIconPath("ico"));
    }

    createWindow();
  });

  ipcMain.handle("setup:state", async () => {
    const paths = engineMgr.getPaths(app);
    engineMgr.ensureDirs(paths);
    const gpu = await engineMgr.detectGpu();
    const found = await engineMgr.findCandidatePython(paths);

    if (found.configured) {
      setTimeout(() => {
        launchStudioBackend(found.configured).catch((err) => {
          sendSetupLog(`Startup error: ${err.message}`);
          sendSetupProgress({ text: `Error: ${err.message}`, pct: 100 });
        });
      }, 150);
      return { ready: true, dataDir: paths.dataDir, gpuName: gpu.gpuName, existingPython: null };
    }

    return {
      ready: false,
      dataDir: paths.dataDir,
      gpuName: gpu.gpuName,
      existingPython: found.existing,
    };
  });

  ipcMain.handle("setup:use-existing", async (_ev, pythonPath) => {
    const paths = engineMgr.getPaths(app);
    const ok = await engineMgr.verifyPythonEnv(pythonPath);
    if (!ok) {
      throw new Error("Selected Python environment failed verification.");
    }
    const cfg = engineMgr.readConfig(paths.configPath);
    engineMgr.writeConfig(paths.configPath, { ...cfg, pythonPath });
    await launchStudioBackend(pythonPath);
    return true;
  });

  ipcMain.handle("setup:auto-install", async () => {
    const paths = engineMgr.getPaths(app);
    const pythonExe = await engineMgr.autoInstallEngine(
      paths,
      getEngineSrcDir(),
      sendSetupLog,
      sendSetupProgress
    );
    await launchStudioBackend(pythonExe);
    return true;
  });

  app.on("before-quit", () => stopBackend());
  app.on("window-all-closed", () => {
    stopBackend();
    app.quit();
  });
}
