$ErrorActionPreference = "Stop"
$StartupDir = [Environment]::GetFolderPath("Startup")
$VbsPath = Join-Path $StartupDir "Skydive-Voice-Agent.vbs"
$PythonW = "C:\Users\VICTUS\.gemini\antigravity\scratch\freefall\.venv\Scripts\pythonw.exe"
$Script = "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent\skydive_companion.py"

$vbs = @"
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent"
WshShell.Run """$PythonW"" ""$Script"" --background", 0, False
"@
[System.IO.File]::WriteAllText($VbsPath, $vbs)
Write-Host "Enabled Windows login auto-start at: $VbsPath"
