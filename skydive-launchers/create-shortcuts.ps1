$ErrorActionPreference = "Stop"
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$LaunchDir = "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-launchers"
$PSExe = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$WshShell = New-Object -ComObject WScript.Shell

$items = @(
    @{
        Name = "Freefall Start (Voice).lnk"
        Script = Join-Path $LaunchDir "freefall-voice.ps1"
        Icon = Join-Path $LaunchDir "freefall-voice.ico"
        Desc = "Start Freefall Original in Live Voice Mode"
    },
    @{
        Name = "Freefall Current Run.lnk"
        Script = Join-Path $LaunchDir "freefall-run.ps1"
        Icon = Join-Path $LaunchDir "freefall-run.ico"
        Desc = "Run a task or open shell in Freefall Original"
    },
    @{
        Name = "Skydive Start All.lnk"
        Script = Join-Path $LaunchDir "skydive-start-all.ps1"
        Icon = Join-Path $LaunchDir "skydive-start.ico"
        Desc = "Start Skydive Voice Agent, Whisper STT, Dashboard (:8787), and Network UI (:8082)"
    },
    @{
        Name = "Skydive Kill All.lnk"
        Script = Join-Path $LaunchDir "skydive-kill-all.ps1"
        Icon = Join-Path $LaunchDir "skydive-kill.ico"
        Desc = "Stop and kill all Skydive, Freefall, Whisper STT, Docker, and Ollama servers"
    }
)

foreach ($it in $items) {
    $lnkPath = Join-Path $DesktopDir $it.Name
    $sc = $WshShell.CreateShortcut($lnkPath)
    $sc.TargetPath = $PSExe
    $sc.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$($it.Script)`""
    $sc.WorkingDirectory = $LaunchDir
    if (Test-Path $it.Icon) {
        $sc.IconLocation = "$($it.Icon),0"
    }
    $sc.Description = $it.Desc
    $sc.Save()
    Write-Host ("Created: {0} -> {1}" -f $lnkPath, $it.Script)
}
