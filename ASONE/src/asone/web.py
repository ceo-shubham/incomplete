"""Lightweight local Web Control Center for ASONE (zero extra web frameworks needed)."""

from __future__ import annotations

import argparse
import json
import threading
import webbrowser
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from asone.cli import build_agent
from asone.config import load_settings
from asone.tools.google_accounts import GoogleAccountManager
from asone.voice import VoiceInterface


HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>ASONE Control Center</title>
  <style>
    :root {
      --bg: #0b0f17; --panel: #131a26; --border: #243045;
      --text: #e6edf7; --muted: #93a4bd; --accent: #38bdf8; --ok: #22c55e; --warn: #f59e0b;
    }
    * { box-sizing: border-box; font-family: Inter, Segoe UI, system-ui, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); height: 100vh; display: grid; grid-template-columns: 300px 1fr; }
    aside { background: var(--panel); border-right: 1px solid var(--border); padding: 16px; display: flex; flex-direction: column; gap: 14px; overflow-y: auto; }
    main { display: flex; flex-direction: column; height: 100vh; }
    h1 { font-size: 18px; margin: 0; color: var(--accent); letter-spacing: 0.05em; }
    .card { background: #0e1420; border: 1px solid var(--border); border-radius: 10px; padding: 12px; font-size: 13px; }
    .card h3 { margin: 0 0 8px 0; font-size: 12px; text-transform: uppercase; color: var(--muted); }
    .row { display: flex; gap: 6px; align-items: center; margin-top: 6px; }
    input, button, select { background: #0b101b; color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; font-size: 13px; }
    button { background: #1d4ed8; border-color: #2563eb; cursor: pointer; font-weight: 600; }
    button:hover { filter: brightness(1.1); }
    button.secondary { background: #1a2436; border-color: var(--border); }
    #chat { flex: 1; padding: 20px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
    .msg { max-width: 82%; padding: 12px 14px; border-radius: 12px; white-space: pre-wrap; line-height: 1.45; font-size: 14px; }
    .msg.user { align-self: flex-end; background: #1e3a8a; }
    .msg.assistant { align-self: flex-start; background: var(--panel); border: 1px solid var(--border); }
    .msg.tool { align-self: flex-start; background: #0f172a; border: 1px dashed #334155; color: var(--muted); font-size: 12px; }
    form#composer { display: flex; gap: 10px; padding: 14px 20px; border-top: 1px solid var(--border); background: var(--panel); }
    form#composer input { flex: 1; padding: 11px 14px; font-size: 14px; }
    .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; background: #172554; color: #93c5fd; margin: 2px 2px 0 0; }
    img#shot { width: 100%; border-radius: 8px; border: 1px solid var(--border); margin-top: 8px; display: none; }
  </style>
</head>
<body>
  <aside>
    <div>
      <h1>ASONE AI</h1>
      <div style="color:var(--muted);font-size:12px;margin-top:4px;">Local Qwen + Tools Control Center</div>
    </div>

    <div class="card">
      <h3>Status</h3>
      <div id="statusText">Loading...</div>
    </div>

    <div class="card">
      <h3>Google Accounts</h3>
      <div id="googleList" style="color:var(--muted)">None connected</div>
      <div class="row">
        <input id="acctLabel" placeholder="label (e.g. personal)" style="flex:1;min-width:0;" />
        <button type="button" onclick="connectGoogle()">Connect</button>
      </div>
    </div>

    <div class="card">
      <h3>Screen Vision</h3>
      <div class="row">
        <button type="button" class="secondary" style="flex:1" onclick="captureScreen()">Capture Screen</button>
      </div>
      <img id="shot" alt="Latest screen capture" />
    </div>

    <div class="card">
      <h3>Quick Actions</h3>
      <div class="row"><button type="button" class="secondary" style="width:100%" onclick="sendQuick('Check my laptop battery, RAM, disk space, and open windows')">Laptop Status</button></div>
      <div class="row"><button type="button" class="secondary" style="width:100%" onclick="sendQuick('List files on my Desktop')">Desktop Files</button></div>
      <div class="row"><button type="button" class="secondary" style="width:100%" onclick="sendQuick('List my GitHub repos')">List GitHub Repos</button></div>
      <div class="row"><button type="button" class="secondary" style="width:100%" onclick="sendQuick('Inspect my screen right now and tell me what is open')">Inspect My Screen</button></div>
      <div class="row"><button type="button" class="secondary" style="width:100%" onclick="sendQuick('List my connected Google accounts')">Check Google Accounts</button></div>
    </div>

    <div class="card">
      <h3>Voice (GPU)</h3>
      <label style="display:flex;gap:8px;align-items:center;cursor:pointer;">
        <input type="checkbox" id="speakToggle" />
        <span>Speak replies (OmniVoice)</span>
      </label>
    </div>

    <div class="card">
      <h3>Control</h3>
      <div class="row">
        <button type="button" style="width:100%;background:#991b1b;border-color:#dc2626;" onclick="shutdownAsone()">Terminate ASONE</button>
      </div>
    </div>
  </aside>

  <main>
    <div id="chat">
      <div class="msg assistant">ASONE is online. Bolo boss—laptop files, apps, screen control, Resend emails, Google accounts, GitHub, ya Gemini delegation—kya kaam karna hai?</div>
    </div>
    <form id="composer" onsubmit="sendChat(event)">
      <input id="prompt" placeholder="Talk to ASONE (English / Hinglish)..." autocomplete="off" />
      <button type="button" class="secondary" id="micBtn" onclick="voiceTalk()">Speak</button>
      <button type="submit" id="sendBtn">Send</button>
    </form>
  </main>

  <script>
    function addMsg(role, text) {
      const chat = document.getElementById('chat');
      const div = document.createElement('div');
      div.className = 'msg ' + role;
      div.textContent = text;
      chat.appendChild(div);
      chat.scrollTop = chat.scrollHeight;
    }

    async function refreshStatus() {
      const res = await fetch('/api/status');
      const data = await res.json();
      document.getElementById('statusText').innerHTML =
        `Model: <b>${data.chat_model}</b><br/>Vision: <b>${data.vision_model}</b><br/>` +
        `Resend: <b>${data.resend ? 'Ready' : 'Missing'}</b> | GitHub: <b>${data.github ? 'Ready' : 'Missing'}</b><br/>` +
        `Gemini: <b>${data.gemini ? 'Ready' : 'Key not set'}</b>`;
      const gl = document.getElementById('googleList');
      gl.innerHTML = data.google_accounts.length
        ? data.google_accounts.map(a => `<span class="pill">${a.label}: ${a.email || 'connected'}</span>`).join('')
        : 'None connected yet';
    }

    async function connectGoogle() {
      const label = document.getElementById('acctLabel').value.trim() || 'personal';
      addMsg('tool', `Opening browser OAuth for Google account "${label}"...`);
      const res = await fetch('/api/google/connect', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({label})
      });
      const data = await res.json();
      addMsg('tool', data.ok ? `Connected ${data.label} (${data.email})` : `Google connect error: ${data.error}`);
      refreshStatus();
    }

    async function captureScreen() {
      const res = await fetch('/api/screen');
      const data = await res.json();
      if (data.ok) {
        const img = document.getElementById('shot');
        img.src = '/api/screen/image?t=' + Date.now();
        img.style.display = 'block';
      }
    }

    function sendQuick(text) {
      document.getElementById('prompt').value = text;
      document.getElementById('composer').requestSubmit();
    }

    async function sendChat(e) {
      e.preventDefault();
      const input = document.getElementById('prompt');
      const btn = document.getElementById('sendBtn');
      const text = input.value.trim();
      if (!text) return;
      input.value = '';
      addMsg('user', text);
      btn.disabled = true;
      try {
        const res = await fetch('/api/chat', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({message: text})
        });
        const data = await res.json();
        if (data.tools && data.tools.length) {
          addMsg('tool', 'Tools used: ' + data.tools.join(', '));
        }
        addMsg('assistant', data.reply || data.error || '(empty response)');
        if (data.reply && document.getElementById('speakToggle').checked) {
          speakText(data.reply);
        }
      } catch (err) {
        addMsg('tool', 'Request failed: ' + err);
      } finally {
        btn.disabled = false;
        refreshStatus();
      }
    }

    async function speakText(text) {
      try {
        const res = await fetch('/api/voice/speak', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text})
        });
        if (!res.ok) return;
        const blob = await res.blob();
        const audio = new Audio(URL.createObjectURL(blob));
        audio.play();
      } catch (err) {
        console.warn('TTS error', err);
      }
    }

    async function voiceTalk() {
      const micBtn = document.getElementById('micBtn');
      micBtn.disabled = true;
      micBtn.textContent = 'Listening...';
      try {
        const res = await fetch('/api/voice/listen', { method: 'POST' });
        const data = await res.json();
        if (data.text) {
          document.getElementById('prompt').value = data.text;
          document.getElementById('composer').requestSubmit();
        } else if (data.error) {
          addMsg('tool', 'Mic error: ' + data.error);
        }
      } finally {
        micBtn.disabled = false;
        micBtn.textContent = 'Speak';
      }
    }

    async function shutdownAsone() {
      addMsg('tool', 'Terminating ASONE and freeing GPU...');
      try { await fetch('/api/shutdown', { method: 'POST' }); } catch (_) {}
      document.getElementById('statusText').innerHTML = '<b>Terminated</b>';
    }

    refreshStatus();
  </script>
</body>
</html>
"""


def run_web_ui(host: str = "127.0.0.1", port: int = 7860, open_browser: bool = True) -> None:
    """Start the local ASONE web control center."""
    settings = load_settings()
    settings = replace(settings, require_confirmation=False)
    tool_trace: list[str] = []
    brain, registry = build_agent(settings)
    brain.on_tool_call = lambda name, _args: tool_trace.append(name)
    agent_lock = threading.Lock()
    google_mgr = GoogleAccountManager(settings)
    voice = VoiceInterface(settings=settings)

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/":
                body = HTML_PAGE.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/status":
                self._send_json(
                    {
                        "ai_name": settings.ai_name,
                        "chat_model": settings.chat_model,
                        "vision_model": settings.vision_model,
                        "resend": bool(settings.resend_api_key),
                        "github": bool(settings.github_token),
                        "gemini": bool(settings.gemini_api_key),
                        "google_accounts": google_mgr.list_accounts(),
                        "tools": registry.names(),
                    }
                )
                return

            if path == "/api/screen":
                res = json.loads(registry.execute("capture_screen", {}))
                self._send_json(res)
                return

            if path == "/api/screen/image":
                shot = settings.screenshots_dir / "latest.png"
                if not shot.exists():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                data = shot.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/api/chat":
                data = self._read_json()
                message = (data.get("message") or "").strip()
                if not message:
                    self._send_json({"error": "Empty message"}, status=HTTPStatus.BAD_REQUEST)
                    return
                with agent_lock:
                    tool_trace.clear()
                    try:
                        reply = brain.chat(message)
                        self._send_json({"reply": reply, "tools": list(tool_trace)})
                    except Exception as exc:
                        self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/google/connect":
                data = self._read_json()
                label = (data.get("label") or "personal").strip()
                try:
                    res = google_mgr.add_account(label)
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/voice/listen":
                try:
                    text = voice.listen_once(max_seconds=12.0)
                    self._send_json({"ok": True, "text": text})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/voice/speak":
                data = self._read_json()
                text = (data.get("text") or "").strip()
                try:
                    wav = voice.synthesize_wav(text)
                    if not wav:
                        self._send_json({"ok": False, "error": "OmniVoice unavailable"}, status=HTTPStatus.SERVICE_UNAVAILABLE)
                        return
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(wav)))
                    self.end_headers()
                    self.wfile.write(wav)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/shutdown":
                self._send_json({"ok": True, "message": "ASONE terminating"})
                if voice._tts_proc is not None and voice._tts_proc.poll() is None:
                    voice._tts_proc.terminate()
                threading.Thread(target=server.shutdown, daemon=True).start()
                return

            self.send_error(HTTPStatus.NOT_FOUND)

    server = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}"
    print(f"ASONE Control Center running at {url}")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ASONE Web Control Center")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    run_web_ui(host=args.host, port=args.port, open_browser=not args.no_browser)
