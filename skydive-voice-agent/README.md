# Skydive Voice & Screen Agent (Windows + Freefall)

Voice-controlled Windows computer-use companion combining **Freefall** (`https://github.com/walidboulanouar/freefall`), your local **Ollama** GPU vision model (`skydive-vision` based on `qwen3.5:4b`), and local **faster-whisper** speech-to-text (`127.0.0.1:8178`) — with **Right Alt** as the dedicated voice hotkey so **Left Alt** stays free for **Hex**.

Skydive runs **hidden in the background** (system tray) and shows only a **small floating top-of-screen text pill** while listening, paused, or actively executing tasks. Full controls, queue management, logs, and text commands live in the **Web Dashboard** (`http://127.0.0.1:8787`), accessible via the **`Skydive Dashboard`** shortcut on your Desktop or the system tray icon.

## Hotkeys & Controls

- **Hold `Right Alt`**: Push-to-talk. Speak a command like *"Skydive open Notepad and write hello"* and release `Right Alt` to execute.
- **Double-tap `Right Alt`**: Toggle Hands-Free mode (continuous VAD listening for `"Skydive ..."` commands).
- **Hold `Right Alt` while Skydive is working**:
  - Immediately pauses the active task safely (`pause_for_voice`) and shows **"Paused • Speak extra task..."** in the top pill.
  - Depending on your Dashboard **Mid-Task Right Alt** setting (or spoken prefix):
    - `steer` (default): Immediately steers/updates the running task with your extra command(s) (any follow-up `then ...` steps are queued automatically).
    - `queue`: Places extra/multiple spoken commands into **Queued Commands** to run sequentially.
    - `dictate`: Types your spoken text straight at the active cursor.
    - `text_box`: Captures your voice transcript into the Dashboard command box for review/editing.
- **Emergency Stop**: Press **`Esc` twice within 1 second** (or say `"stop"` / `"cancel"` / `"ruk jao"`).

## Scripts & Shortcuts

- **Desktop Shortcut**: `Skydive Dashboard` (`open-dashboard.vbs` -> opens `http://127.0.0.1:8787`, auto-starting Skydive silently if not running)
- **Start in background**: `start-agent.bat` (or `.\start-agent.ps1`)
- **Stop**: `stop-agent.bat`
- **Auto-start on Windows login**: `enable-autostart.bat` (installed to Windows Startup folder) / `disable-autostart.bat`
- **Network Topology Skydive**: Click **Network Topology (:8082)** in the Dashboard/tray or run `..\skydive-local\start-skydive.bat` (`http://localhost:8082`).
