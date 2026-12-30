# incomplete

Archive of work-in-progress / incomplete projects, organized into separate folders:

- `skydive/`
- `skydive-voice-agent/`
- `skydive-launchers/`
- `skydive-local/`
- `opendot-main/`
- `arzen/`
- `zenstro-voice-studio/`
- `zenstro-voice-studio-apps/`
- `VoiceStudio/`
- `Aru/`
- `zenstro-voice-agent/`
- `freefall/`
- `freefall-original/`
- `ASONE/`

## Notes
- `.venv`, `node_modules`, `__pycache__`, `.pytest_cache`, and `.wrangler` directories were excluded; reinstall dependencies per project before running.
- `.env` files preserve required runtime configuration keys with personal API keys/secrets redacted to `YOUR_*_HERE` placeholders; `ASONE/secrets/google_tokens/` OAuth tokens were excluded.
- Large base/runtime model caches (`ASONE/models/`, `Aru/models/`, `Aru/browsers/`) were excluded due to GitHub size limits; desktop builds (`zenstro-voice-studio-apps/dist/win-unpacked/ZENSTRO Voice Studio.exe`) are tracked with Git LFS.
