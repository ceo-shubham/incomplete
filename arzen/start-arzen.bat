@echo off
setlocal
cd /d "%~dp0"
if /I "%~1"=="--console" (
    where node >nul 2>nul
    if errorlevel 1 (
        "C:\Program Files\nodejs\node.exe" server\index.mjs
    ) else (
        node server\index.mjs
    )
    goto :eof
)
start "" wscript.exe "%~dp0launch-arzen.vbs"
