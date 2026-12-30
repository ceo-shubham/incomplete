const { execFile, spawn } = require("child_process");
const fs = require("fs");
const net = require("net");
const os = require("os");
const path = require("path");

function getPaths(app) {
  const baseLocal = process.env.LOCALAPPDATA || app.getPath("userData");
  const appRoot = path.join(baseLocal, "ZenstroVoiceStudio");
  const dataDir = path.join(appRoot, "data");
  const engineDir = path.join(appRoot, "engine");
  const binDir = path.join(appRoot, "bin");
  const configPath = path.join(appRoot, "config.json");
  const managedPython = path.join(engineDir, ".venv", "Scripts", "python.exe");
  return { appRoot, dataDir, engineDir, binDir, configPath, managedPython };
}

function ensureDirs(paths) {
  for (const dir of [paths.appRoot, paths.dataDir, paths.engineDir, paths.binDir]) {
    fs.mkdirSync(dir, { recursive: true });
  }
}

function readConfig(configPath) {
  try {
    if (fs.existsSync(configPath)) {
      return JSON.parse(fs.readFileSync(configPath, "utf8"));
    }
  } catch {}
  return {};
}

function writeConfig(configPath, obj) {
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  fs.writeFileSync(configPath, JSON.stringify(obj, null, 2), "utf8");
}

function runCommand(cmd, args, opts = {}) {
  return new Promise((resolve) => {
    const child = spawn(cmd, args, {
      windowsHide: true,
      shell: false,
      ...opts,
    });
    let stdout = "";
    let stderr = "";
    if (child.stdout) {
      child.stdout.on("data", (d) => {
        const txt = d.toString();
        stdout += txt;
        if (opts.onLine) opts.onLine(txt);
      });
    }
    if (child.stderr) {
      child.stderr.on("data", (d) => {
        const txt = d.toString();
        stderr += txt;
        if (opts.onLine) opts.onLine(txt);
      });
    }
    child.on("error", (err) => resolve({ code: -1, stdout, stderr: String(err) }));
    child.on("close", (code) => resolve({ code: code ?? -1, stdout, stderr }));
  });
}

async function detectGpu() {
  const res = await runCommand("nvidia-smi", [
    "--query-gpu=name",
    "--format=csv,noheader",
  ]);
  if (res.code === 0 && res.stdout.trim()) {
    return { hasNvidia: true, gpuName: res.stdout.trim().split(/\r?\n/)[0].trim() };
  }
  return { hasNvidia: false, gpuName: null };
}

async function verifyPythonEnv(pythonExe) {
  if (!pythonExe || !fs.existsSync(pythonExe)) return false;
  const res = await runCommand(pythonExe, [
    "-c",
    "import omnivoice, torch, fastapi, uvicorn, soundfile; print('ZENSTRO_ENV_OK')",
  ]);
  return res.code === 0 && res.stdout.includes("ZENSTRO_ENV_OK");
}

async function findCandidatePython(paths) {
  const cfg = readConfig(paths.configPath);
  if (cfg.pythonPath && (await verifyPythonEnv(cfg.pythonPath))) {
    return { configured: cfg.pythonPath, existing: null };
  }
  if (await verifyPythonEnv(paths.managedPython)) {
    writeConfig(paths.configPath, { ...cfg, pythonPath: paths.managedPython });
    return { configured: paths.managedPython, existing: null };
  }

  const home = os.homedir();
  const candidates = [
    path.join(home, ".gemini", "antigravity", "scratch", "OmniVoice", ".venv", "Scripts", "python.exe"),
    path.join(home, "OmniVoice", ".venv", "Scripts", "python.exe"),
  ];
  for (const c of candidates) {
    if (await verifyPythonEnv(c)) {
      return { configured: null, existing: c };
    }
  }
  return { configured: null, existing: null };
}

async function ensureUv(paths, onLog) {
  const localUv = path.join(paths.binDir, "uv.exe");
  if (fs.existsSync(localUv)) return localUv;

  const whereRes = await runCommand("where", ["uv"]);
  if (whereRes.code === 0 && whereRes.stdout.trim()) {
    const found = whereRes.stdout.trim().split(/\r?\n/)[0].trim();
    if (fs.existsSync(found)) return found;
  }

  onLog("Downloading uv package manager for Python/OmniVoice setup...");
  const zipPath = path.join(paths.binDir, "uv.zip");
  const psScript = `
    $ErrorActionPreference = 'Stop';
    Invoke-WebRequest -Uri 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile '${zipPath.replace(/'/g, "''")}' -UseBasicParsing;
    Expand-Archive -Path '${zipPath.replace(/'/g, "''")}' -DestinationPath '${paths.binDir.replace(/'/g, "''")}' -Force;
    Remove-Item '${zipPath.replace(/'/g, "''")}' -Force -ErrorAction SilentlyContinue;
  `;
  const dl = await runCommand("powershell.exe", ["-NoProfile", "-Command", psScript], {
    onLine: (line) => onLog(line.trim()),
  });
  if (dl.code === 0 && fs.existsSync(localUv)) return localUv;
  // uv zip sometimes extracts into a nested subfolder
  const entries = fs.readdirSync(paths.binDir, { withFileTypes: true });
  for (const entry of entries) {
    if (entry.isDirectory()) {
      const nested = path.join(paths.binDir, entry.name, "uv.exe");
      if (fs.existsSync(nested)) {
        fs.copyFileSync(nested, localUv);
        return localUv;
      }
    }
  }
  throw new Error("Could not install uv automatically: " + dl.stderr);
}

async function autoInstallEngine(paths, engineSrcDir, onLog, onProgress) {
  ensureDirs(paths);
  onProgress({ text: "Detecting GPU hardware...", pct: 15 });
  const gpu = await detectGpu();
  onLog(gpu.hasNvidia ? `NVIDIA GPU detected: ${gpu.gpuName}` : "No NVIDIA GPU detected; configuring CPU PyTorch.");

  onProgress({ text: "Preparing uv & Python 3.12...", pct: 28 });
  const uvExe = await ensureUv(paths, onLog);

  const venvDir = path.join(paths.engineDir, ".venv");
  if (!fs.existsSync(paths.managedPython)) {
    onLog("Creating Python 3.12 virtual environment in AppData...");
    const venvRes = await runCommand(uvExe, ["venv", "--python", "3.12", venvDir], {
      onLine: (t) => t.trim() && onLog(t.trim()),
    });
    if (venvRes.code !== 0) {
      throw new Error("Failed to create Python 3.12 environment.");
    }
  }

  onProgress({
    text: gpu.hasNvidia ? "Installing PyTorch CUDA (RTX GPU)..." : "Installing PyTorch CPU...",
    pct: 48,
  });
  const torchArgs = gpu.hasNvidia
    ? [
        "pip",
        "install",
        "--python",
        paths.managedPython,
        "torch==2.8.0+cu128",
        "torchaudio==2.8.0+cu128",
        "--index-url",
        "https://download.pytorch.org/whl/cu128",
      ]
    : ["pip", "install", "--python", paths.managedPython, "torch", "torchaudio"];

  const torchRes = await runCommand(uvExe, torchArgs, {
    onLine: (t) => t.trim() && onLog(t.trim()),
  });
  if (torchRes.code !== 0) {
    throw new Error("PyTorch installation failed.");
  }

  onProgress({ text: "Installing OmniVoice & Studio server packages...", pct: 76 });
  const reqPath = path.join(engineSrcDir, "requirements.txt");
  const pkgArgs = fs.existsSync(reqPath)
    ? ["pip", "install", "--python", paths.managedPython, "-r", reqPath]
    : [
        "pip",
        "install",
        "--python",
        paths.managedPython,
        "omnivoice",
        "fastapi",
        "uvicorn",
        "python-multipart",
        "soundfile",
        "pydub",
        "scipy",
        "numpy",
        "httpx",
      ];

  const pkgRes = await runCommand(uvExe, pkgArgs, {
    onLine: (t) => t.trim() && onLog(t.trim()),
  });
  if (pkgRes.code !== 0) {
    throw new Error("OmniVoice package installation failed.");
  }

  onProgress({ text: "Verifying OmniVoice engine...", pct: 92 });
  const ok = await verifyPythonEnv(paths.managedPython);
  if (!ok) {
    throw new Error("Environment verification failed after installation.");
  }

  const cfg = readConfig(paths.configPath);
  writeConfig(paths.configPath, { ...cfg, pythonPath: paths.managedPython });
  onProgress({ text: "OmniVoice installed! Starting studio...", pct: 98, ok: true });
  return paths.managedPython;
}

function findFreePort(startPort = 18010) {
  return new Promise((resolve) => {
    const tryPort = (port) => {
      const server = net.createServer();
      server.unref();
      server.on("error", () => tryPort(port + 1));
      server.listen({ host: "127.0.0.1", port }, () => {
        server.close(() => resolve(port));
      });
    };
    tryPort(startPort);
  });
}

function createDesktopShortcutIfNeeded(exePath, iconPath) {
  if (!exePath || !fs.existsSync(exePath)) return;
  const desktopDir = path.join(os.homedir(), "Desktop");
  const lnkPath = path.join(desktopDir, "ZENSTRO Voice Studio.lnk");
  if (fs.existsSync(lnkPath)) return;

  const ps = `
    $ws = New-Object -ComObject WScript.Shell;
    $sc = $ws.CreateShortcut('${lnkPath.replace(/'/g, "''")}');
    $sc.TargetPath = '${exePath.replace(/'/g, "''")}';
    $sc.WorkingDirectory = '${path.dirname(exePath).replace(/'/g, "''")}';
    $sc.IconLocation = '${iconPath.replace(/'/g, "''")}';
    $sc.Description = 'ZENSTRO Voice Studio — Local OmniVoice GPU';
    $sc.Save();
  `;
  execFile("powershell.exe", ["-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], () => {});
}

module.exports = {
  getPaths,
  ensureDirs,
  readConfig,
  writeConfig,
  detectGpu,
  verifyPythonEnv,
  findCandidatePython,
  autoInstallEngine,
  findFreePort,
  createDesktopShortcutIfNeeded,
};
