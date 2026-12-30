$ErrorActionPreference = "Stop"
$VenvDir = "C:\Users\VICTUS\.gemini\antigravity\scratch\freefall\.venv\Scripts"
$AppScript = "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent\skydive_companion.py"
$PythonW = Join-Path $VenvDir "pythonw.exe"
if (-not (Test-Path $PythonW)) {
    $PythonW = Join-Path $VenvDir "python.exe"
}

Start-Process -FilePath $PythonW -ArgumentList @("`"$AppScript`"", "--background") -WorkingDirectory "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent"
Write-Host "Skydive Voice Agent started in background (Hold Right Alt to talk, Double-tap Right Alt for hands-free, Dashboard: http://127.0.0.1:8787)."
