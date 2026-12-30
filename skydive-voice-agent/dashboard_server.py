"""Local FastAPI Web Dashboard for Skydive Voice & Screen Agent (http://127.0.0.1:8787)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Skydive Voice & Screen Dashboard</title>
<style>
  :root {
    --bg: #0b0f17;
    --card: #121826;
    --border: #1e293b;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --green: #22c55e;
    --amber: #f59e0b;
    --red: #ef4444;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: "Segoe UI", system-ui, sans-serif;
    background: var(--bg); color: var(--text);
  }
  .wrap { max-width: 1020px; margin: 24px auto; padding: 0 18px; }
  .header {
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px; margin-bottom: 18px; flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: 10px; }
  .dot { width: 12px; height: 12px; border-radius: 50%; background: var(--accent); }
  h1 { margin: 0; font-size: 20px; font-weight: 700; letter-spacing: 0.3px; }
  .pill {
    display: inline-flex; align-items: center; gap: 8px;
    padding: 6px 12px; border-radius: 999px;
    background: #162032; border: 1px solid var(--border); font-size: 13px;
  }
  .grid { display: grid; grid-template-columns: 1.25fr 1fr; gap: 16px; }
  @media (max-width: 820px) { .grid { grid-template-columns: 1fr; } }
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px;
  }
  .card h2 { margin: 0 0 10px; font-size: 14px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.6px; }
  textarea {
    width: 100%; min-height: 84px; resize: vertical;
    background: #0d131f; color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 10px; font-family: inherit; font-size: 14px;
  }
  .row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; align-items: center; }
  button, select {
    border: 1px solid var(--border); border-radius: 8px; padding: 8px 12px;
    font-size: 13px; cursor: pointer; background: #1c2536; color: var(--text);
  }
  button.primary { background: #0284c7; border-color: #0369a1; font-weight: 600; }
  button.blue { background: #2563eb; border-color: #1d4ed8; }
  button.amber { background: #b45309; border-color: #92400e; }
  button.danger { background: #b91c1c; border-color: #991b1b; }
  button.ghost { background: transparent; }
  button:hover { filter: brightness(1.1); }
  label.chk { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; color: var(--text); cursor: pointer; }
  .q-item {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 8px 10px; border-radius: 8px; background: #0d131f; border: 1px solid var(--border);
    margin-bottom: 6px; font-size: 13px;
  }
  .logs {
    background: #080c14; border: 1px solid var(--border); border-radius: 8px;
    padding: 10px; height: 240px; overflow-y: auto; font-family: Consolas, monospace;
    font-size: 12px; line-height: 1.5; white-space: pre-wrap;
  }
  .meta { font-size: 12px; color: var(--muted); line-height: 1.6; }
  .badge-ok { color: #86efac; }
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <div class="brand">
      <div id="statusDot" class="dot"></div>
      <h1>Skydive AI Dashboard</h1>
      <span id="statusText" class="pill">Connecting...</span>
    </div>
    <div class="row" style="margin-top:0">
      <button onclick="ctl('toggle_handsfree')" id="btnHf">Hands-Free: OFF</button>
      <button class="ghost" onclick="ctl('open_net_ui')">Network Topology (:8082)</button>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <h2>Voice &amp; Text Command</h2>
      <div class="meta" style="margin-bottom:8px">
        Hold <b>Right Alt</b> anytime (idle or while working) to speak. Double-tap <b>Right Alt</b> for Hands-Free.
        <b>Left Alt</b> stays free for Hex. Press <b>Esc</b> twice to stop immediately.
      </div>
      <textarea id="cmdInput" placeholder="Speak with Right Alt or type a command (e.g. Open Chrome and go to YouTube)..."></textarea>
      <div class="row">
        <button class="primary" onclick="sendCmd('auto')">Run / Steer</button>
        <button class="blue" onclick="sendCmd('queue')">Add to Queue</button>
        <button onclick="sendCmd('dictate')">Type at Cursor</button>
        <button class="amber" onclick="ctl('pause_resume')">Pause / Resume</button>
        <button class="danger" onclick="ctl('stop_all')">Stop All</button>
      </div>
      <div class="row" style="margin-top:14px">
        <label class="chk"><input type="checkbox" id="chkLive" onchange="saveSettings()"> Live Control</label>
        <label class="chk"><input type="checkbox" id="chkSplit" onchange="saveSettings()"> Split Multi-Command</label>
        <span class="meta">Mid-Task Right Alt:</span>
        <select id="selBusy" onchange="saveSettings()">
          <option value="steer">Steer Active Task</option>
          <option value="queue">Queue Next</option>
          <option value="dictate">Type Text at Cursor</option>
          <option value="text_box">Put in Command Box</option>
        </select>
      </div>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between; margin-top:0; margin-bottom:8px">
        <h2 style="margin:0">Queued Commands</h2>
        <button class="ghost" style="padding:4px 8px;font-size:12px" onclick="ctl('clear_queue')">Clear</button>
      </div>
      <div id="queueList" style="min-height:110px"></div>
      <div class="meta" id="sysMeta" style="margin-top:10px"></div>
    </div>
  </div>

  <div class="card" style="margin-top:16px">
    <div class="row" style="justify-content:space-between; margin-top:0; margin-bottom:8px">
      <h2 style="margin:0">Live Activity &amp; Transcripts</h2>
      <span class="meta" id="activeTask"></span>
    </div>
    <div id="logBox" class="logs"></div>
  </div>
</div>
<script>
const el = id => document.getElementById(id);
let editing = false;
el('cmdInput').addEventListener('focus', () => editing = true);
el('cmdInput').addEventListener('blur', () => editing = false);
el('cmdInput').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendCmd(e.ctrlKey ? 'queue' : 'auto');
  }
});

async function post(url, body) {
  await fetch(url, { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
  await refresh();
}
async function sendCmd(mode) {
  const txt = el('cmdInput').value.trim();
  if (!txt) return;
  el('cmdInput').value = '';
  await post('/api/command', { text: txt, mode });
}
async function ctl(action, extra={}) {
  await post('/api/control', { action, ...extra });
}
async function saveSettings() {
  await post('/api/settings', {
    live_mode: el('chkLive').checked,
    split_chains: el('chkSplit').checked,
    busy_behavior: el('selBusy').value,
  });
}

let lastTranscript = '';
async function refresh() {
  try {
    const r = await fetch('/api/state');
    const s = await r.json();
    el('statusText').textContent = s.status;
    const dot = el('statusDot');
    dot.style.background = s.pill_state === 'recording' ? '#ef4444'
      : s.pill_state === 'paused' ? '#f59e0b'
      : s.pill_state === 'working' ? '#22c55e'
      : s.pill_state === 'handsfree' ? '#06b6d4' : '#38bdf8';
    el('btnHf').textContent = s.handsfree ? 'Hands-Free: ON' : 'Hands-Free: OFF';
    if (!editing) {
      el('chkLive').checked = !!s.live_mode;
      el('chkSplit').checked = !!s.split_chains;
      el('selBusy').value = s.busy_behavior || 'steer';
      if (s.last_transcript && s.last_transcript !== lastTranscript && s.busy_behavior === 'text_box') {
        el('cmdInput').value = s.last_transcript;
      }
      lastTranscript = s.last_transcript || '';
    }
    el('activeTask').textContent = s.active_task ? ('Active: ' + s.active_task) : 'Idle';
    const qDiv = el('queueList');
    if (!s.queue || s.queue.length === 0) {
      qDiv.innerHTML = '<div class="meta">No queued commands. Hold Right Alt while busy with Queue mode or say "queue ...".</div>';
    } else {
      qDiv.innerHTML = s.queue.map((q, i) =>
        `<div class="q-item"><span>${i+1}. ${q.replace(/</g,'&lt;')}</span><button class="ghost" style="padding:2px 6px" onclick="ctl('remove_queue',{index:${i}})">✕</button></div>`
      ).join('');
    }
    el('sysMeta').innerHTML =
      `Vision LLM: <b>${s.provider}</b> &bull; Voice STT: <b>${s.stt}</b><br>` +
      `Auto-Start on Boot: <span class="badge-ok">${s.autostart_enabled ? 'Enabled' : 'Disabled'}</span> &bull; Last Heard: <i>${(s.last_transcript || '—').replace(/</g,'&lt;')}</i>`;
    const lb = el('logBox');
    const atBottom = lb.scrollTop + lb.clientHeight >= lb.scrollHeight - 24;
    lb.textContent = (s.logs || []).join('\\n');
    if (atBottom) lb.scrollTop = lb.scrollHeight;
  } catch (e) {}
}
refresh();
setInterval(refresh, 450);
</script>
</body>
</html>
"""


class CommandBody(BaseModel):
    text: str
    mode: str = "auto"


class ControlBody(BaseModel):
    action: str
    index: int | None = None


class SettingsBody(BaseModel):
    live_mode: bool | None = None
    split_chains: bool | None = None
    busy_behavior: str | None = None


def create_dashboard_app(controller: Any) -> FastAPI:
    app = FastAPI(title="Skydive Dashboard", version="1.0.0")

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return DASHBOARD_HTML

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return controller.snapshot()

    @app.post("/api/command")
    def command(body: CommandBody) -> dict[str, str]:
        controller.submit_text(body.text, mode=body.mode)
        return {"ok": "true"}

    @app.post("/api/control")
    def control(body: ControlBody) -> dict[str, Any]:
        act = body.action
        if act == "pause_resume":
            controller.toggle_pause_resume()
        elif act == "stop_all":
            controller.stop_all()
        elif act == "toggle_handsfree":
            controller._on_toggle_handsfree()
        elif act == "clear_queue":
            controller.clear_queue()
        elif act == "remove_queue" and body.index is not None:
            controller.remove_queue_item(body.index)
        elif act == "open_net_ui":
            controller.open_network_ui()
        return {"ok": True}

    @app.post("/api/settings")
    def settings(body: SettingsBody) -> dict[str, Any]:
        if body.live_mode is not None:
            controller.live_mode = bool(body.live_mode)
        if body.split_chains is not None:
            controller.split_chains = bool(body.split_chains)
        if body.busy_behavior in {"steer", "queue", "dictate", "text_box"}:
            controller.busy_behavior = body.busy_behavior
        return {"ok": True}

    return app
