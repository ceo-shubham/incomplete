$ErrorActionPreference = "Stop"
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopDir "Skydive Dashboard.lnk"
$TargetVbs = "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent\open-dashboard.vbs"
$IconPath = "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent\skydive.ico"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = "$env:SystemRoot\System32\wscript.exe"
$Shortcut.Arguments = "`"$TargetVbs`""
$Shortcut.WorkingDirectory = "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent"
if (Test-Path $IconPath) {
    $Shortcut.IconLocation = "$IconPath,0"
}
$Shortcut.Description = "Open Skydive Voice & Screen Agent Dashboard"
$Shortcut.Save()
Write-Host "Created Desktop shortcut at: $ShortcutPath"
