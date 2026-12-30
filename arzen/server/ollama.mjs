import { spawn, execFile } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);
const OLLAMA_URL = process.env.OLLAMA_URL || 'http://127.0.0.1:11434';
const OLLAMA_EXE = path.join(os.homedir(), 'AppData', 'Local', 'Programs', 'Ollama', 'ollama.exe');
const TASKKILL_EXE = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'taskkill.exe');
const NVIDIA_SMI_EXE = 'C:\\Windows\\System32\\nvidia-smi.exe';

let spawnedOllama = null;
let ensurePromise = null;
let cachedGpu = null;
let cachedGpuAt = 0;

async function isOllamaUp(timeoutMs = 3000) {
  try {
    const res = await fetch(`${OLLAMA_URL}/api/tags`, { signal: AbortSignal.timeout(timeoutMs) });
    return res.ok;
  } catch {
    return false;
  }
}

export async function cleanupOrphanedRunners() {
  if (process.platform !== 'win32') return;
  try {
    const psExe = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
    const script = `
      $alive = @(Get-Process -Name 'ollama' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id);
      Get-CimInstance Win32_Process -Filter "Name='llama-server.exe'" -ErrorAction SilentlyContinue | ForEach-Object {
        if ($alive -notcontains $_.ParentProcessId) {
          Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
      }
    `;
    await execFileAsync(psExe, ['-NoProfile', '-WindowStyle', 'Hidden', '-Command', script], {
      timeout: 4000,
      windowsHide: true,
    });
  } catch {}
}

export async function ensureOllamaRunning() {
  if (await isOllamaUp(2500)) return { running: true, startedByArzen: false };
  if (ensurePromise) return ensurePromise;

  ensurePromise = (async () => {
    try {
      if (await isOllamaUp(2500)) return { running: true, startedByArzen: false };
      if (!fs.existsSync(OLLAMA_EXE)) {
        throw new Error('Ollama binary not found on system');
      }

      await cleanupOrphanedRunners();

      const stillAlive = spawnedOllama && spawnedOllama.exitCode === null && !spawnedOllama.killed;
      if (!stillAlive) {
        // Never pass detached:true on Windows — windowsHide + detached:false sets CREATE_NO_WINDOW.
        spawnedOllama = spawn(OLLAMA_EXE, ['serve'], {
          detached: false,
          stdio: 'ignore',
          windowsHide: true,
          env: {
            ...process.env,
            OLLAMA_FLASH_ATTENTION: '1',
            OLLAMA_MAX_LOADED_MODELS: '1',
            OLLAMA_NUM_PARALLEL: '1',
          },
        });
        spawnedOllama.on('error', () => {});
      }

      for (let i = 0; i < 24; i++) {
        await new Promise((r) => setTimeout(r, 500));
        if (await isOllamaUp(2500)) {
          return { running: true, startedByArzen: true };
        }
      }
      throw new Error('Timed out waiting for headless ollama serve on port 11434');
    } finally {
      ensurePromise = null;
    }
  })();

  return ensurePromise;
}

export async function warmupModel(model = 'qwen3.5:4b', keepAlive = '30m', numCtx = 8192) {
  try {
    await ensureOllamaRunning();
    const loaded = await getLoadedModels();
    if (loaded.some((m) => m.name === model)) return { ok: true, alreadyWarm: true };
    await fetch(`${OLLAMA_URL}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        model,
        messages: [{ role: 'user', content: 'hi' }],
        stream: false,
        think: false,
        keep_alive: keepAlive,
        options: { num_ctx: Number(numCtx) || 8192, num_predict: 1 },
      }),
      signal: AbortSignal.timeout(25000),
    });
    return { ok: true, alreadyWarm: false };
  } catch {
    return { ok: false };
  }
}

export async function listOllamaModels() {
  await ensureOllamaRunning();
  const res = await fetch(`${OLLAMA_URL}/api/tags`, { signal: AbortSignal.timeout(4000) });
  if (!res.ok) throw new Error(`Ollama /api/tags HTTP ${res.status}`);
  const data = await res.json();
  return (data.models || []).map((m) => ({
    name: m.name,
    sizeBytes: m.size,
    sizeGB: +(m.size / 1e9).toFixed(2),
    family: m.details?.family || '',
    parameterSize: m.details?.parameter_size || '',
    quantization: m.details?.quantization_level || '',
  }));
}

export async function getLoadedModels() {
  if (!(await isOllamaUp(1500))) return [];
  try {
    const res = await fetch(`${OLLAMA_URL}/api/ps`, { signal: AbortSignal.timeout(2500) });
    if (!res.ok) return [];
    const data = await res.json();
    return (data.models || []).map((m) => ({
      name: m.name,
      sizeGB: +(m.size / 1e9).toFixed(2),
      vramGB: +(m.size_vram / 1e9).toFixed(2),
      gpuPercent: m.size > 0 ? +((m.size_vram / m.size) * 100).toFixed(1) : 0,
      expiresAt: m.expires_at,
    }));
  } catch {
    return [];
  }
}

export async function stopSpawnedOllama() {
  if (!spawnedOllama || spawnedOllama.exitCode !== null || spawnedOllama.killed) return;
  const pid = spawnedOllama.pid;
  try {
    if (process.platform === 'win32' && pid && fs.existsSync(TASKKILL_EXE)) {
      await execFileAsync(TASKKILL_EXE, ['/PID', String(pid), '/T', '/F'], {
        timeout: 3000,
        windowsHide: true,
      });
    } else {
      spawnedOllama.kill('SIGTERM');
    }
  } catch {
    try { spawnedOllama.kill(); } catch {}
  }
  spawnedOllama = null;
  await cleanupOrphanedRunners();
}

export async function unloadModel(model) {
  if (!(await isOllamaUp(1500))) return { ok: true };
  await fetch(`${OLLAMA_URL}/api/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, keep_alive: 0 }),
    signal: AbortSignal.timeout(8000),
  });
  cachedGpuAt = 0;
  return { ok: true };
}

async function readGpuStats(forceRefresh = false) {
  const now = Date.now();
  if (!forceRefresh && cachedGpu && now - cachedGpuAt < 25000) {
    return cachedGpu;
  }
  const smiBin = fs.existsSync(NVIDIA_SMI_EXE) ? NVIDIA_SMI_EXE : 'nvidia-smi';
  try {
    const { stdout } = await execFileAsync(
      smiBin,
      [
        '--query-gpu=name,memory.used,memory.total,memory.free,temperature.gpu,power.draw,utilization.gpu',
        '--format=csv,noheader,nounits',
      ],
      { timeout: 2500, windowsHide: true },
    );
    const line = stdout.trim().split(/\r?\n/)[0];
    if (line) {
      const [name, memUsed, memTotal, memFree, temp, power, util] = line.split(',').map((s) => s.trim());
      cachedGpu = {
        name,
        vramUsedMiB: Number(memUsed),
        vramTotalMiB: Number(memTotal),
        vramFreeMiB: Number(memFree),
        tempC: Number(temp),
        powerW: Number(power),
        utilPercent: Number(util),
      };
      cachedGpuAt = now;
    }
  } catch {
    // keep cached reading
  }
  return cachedGpu;
}

export async function getSystemTelemetry(forceGpu = false) {
  const totalRamGB = +(os.totalmem() / 1024 ** 3).toFixed(1);
  const freeRamGB = +(os.freemem() / 1024 ** 3).toFixed(1);
  const usedRamGB = +(totalRamGB - freeRamGB).toFixed(1);
  const cpus = os.cpus();

  const [gpu, loadedModels, ollamaOnline] = await Promise.all([
    readGpuStats(forceGpu),
    getLoadedModels(),
    isOllamaUp(1500),
  ]);

  return {
    ollamaOnline,
    gpu,
    cpu: {
      model: cpus[0]?.model?.trim() || 'CPU',
      threads: cpus.length,
    },
    ram: {
      usedGB: usedRamGB,
      freeGB: freeRamGB,
      totalGB: totalRamGB,
    },
    loadedModels,
  };
}

/**
 * Splits streaming <think>...</think> blocks safely across chunk boundaries.
 */
export function createThinkTagSplitter(onToken, onThinking) {
  let insideThink = false;
  let pending = '';

  function holdPartialTag(str, tag) {
    const maxHold = tag.length - 1;
    const scanStart = Math.max(0, str.length - maxHold);
    for (let i = scanStart; i < str.length; i++) {
      if (str[i] === '<') {
        const tail = str.slice(i);
        if (tag.startsWith(tail)) {
          return { safe: str.slice(0, i), hold: tail };
        }
      }
    }
    return { safe: str, hold: '' };
  }

  return {
    push(rawChunk) {
      if (!rawChunk) return;
      let remaining = pending + rawChunk;
      pending = '';

      while (remaining.length > 0) {
        if (insideThink) {
          const endIdx = remaining.indexOf('</think>');
          if (endIdx === -1) {
            const { safe, hold } = holdPartialTag(remaining, '</think>');
            if (safe) onThinking?.(safe);
            pending = hold;
            break;
          }
          const part = remaining.slice(0, endIdx);
          if (part) onThinking?.(part);
          insideThink = false;
          remaining = remaining.slice(endIdx + 8);
        } else {
          const startIdx = remaining.indexOf('<think>');
          if (startIdx === -1) {
            const { safe, hold } = holdPartialTag(remaining, '<think>');
            if (safe) onToken?.(safe);
            pending = hold;
            break;
          }
          const before = remaining.slice(0, startIdx);
          if (before) onToken?.(before);
          insideThink = true;
          remaining = remaining.slice(startIdx + 7);
        }
      }
    },
    flush() {
      if (!pending) return;
      if (insideThink) onThinking?.(pending);
      else onToken?.(pending);
      pending = '';
    },
  };
}

export async function streamOllamaChat({
  model = 'qwen3.5:4b',
  messages,
  tools = null,
  think = false,
  numCtx = 8192,
  keepAlive = '5m',
  signal,
  onToken,
  onThinking,
}) {
  await ensureOllamaRunning();

  const payload = {
    model,
    messages,
    stream: true,
    think: Boolean(think),
    keep_alive: keepAlive,
    options: {
      num_ctx: Number(numCtx) || 8192,
      temperature: 0.35,
    },
  };
  if (tools && tools.length > 0) {
    payload.tools = tools;
  }

  const res = await fetch(`${OLLAMA_URL}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });

  if (!res.ok) {
    const errText = (await res.text()).slice(0, 300);
    throw new Error(`Ollama request failed (HTTP ${res.status}): ${errText}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let content = '';
  let thinking = '';
  const toolCalls = [];
  let metrics = null;

  const splitter = createThinkTagSplitter(
    (t) => { content += t; onToken?.(t); },
    (t) => { thinking += t; onThinking?.(t); },
  );

  const handleNdjsonLine = (rawLine) => {
    const line = rawLine.trim();
    if (!line) return;
    let chunk;
    try {
      chunk = JSON.parse(line);
    } catch {
      return;
    }
    const msg = chunk.message;
    if (msg) {
      if (msg.thinking) {
        thinking += msg.thinking;
        onThinking?.(msg.thinking);
      }
      if (msg.content) {
        splitter.push(msg.content);
      }
      if (Array.isArray(msg.tool_calls) && msg.tool_calls.length > 0) {
        toolCalls.push(...msg.tool_calls);
      }
    }
    if (chunk.done) {
      const evalSec = chunk.eval_duration ? chunk.eval_duration / 1e9 : 0;
      const promptSec = chunk.prompt_eval_duration ? chunk.prompt_eval_duration / 1e9 : 0;
      metrics = {
        model,
        evalCount: chunk.eval_count || 0,
        promptEvalCount: chunk.prompt_eval_count || 0,
        tokPerSec: evalSec > 0 ? +((chunk.eval_count || 0) / evalSec).toFixed(1) : 0,
        promptTokPerSec: promptSec > 0 ? +((chunk.prompt_eval_count || 0) / promptSec).toFixed(1) : 0,
        loadSec: chunk.load_duration ? +(chunk.load_duration / 1e9).toFixed(2) : 0,
        totalSec: chunk.total_duration ? +(chunk.total_duration / 1e9).toFixed(2) : 0,
      };
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    if (buffer.length > 4 * 1024 * 1024) {
      throw new Error('Ollama stream buffer exceeded limit');
    }
    const lines = buffer.split('\n');
    buffer = lines.pop() ?? '';
    for (const l of lines) handleNdjsonLine(l);
  }

  buffer += decoder.decode();
  if (buffer.trim()) handleNdjsonLine(buffer);
  splitter.flush();

  return { content, thinking, toolCalls, metrics };
}
