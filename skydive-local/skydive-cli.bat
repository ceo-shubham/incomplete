@echo off
if "%~1"=="" (
  echo Usage: skydive-cli.bat ^<subcommand^> [args...]
  echo Examples:
  echo   skydive-cli.bat status
  echo   skydive-cli.bat query "G.V().Has('Type', 'container').Values('Name')"
  echo   skydive-cli.bat capture list
  echo   skydive-cli.bat inject-packet list
  exit /b 1
)
wsl -d Ubuntu -u root -- docker exec -e SKYDIVE_ANALYZER=127.0.0.1:8082 skydive-analyzer /usr/bin/skydive client %*
