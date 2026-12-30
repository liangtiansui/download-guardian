@echo off
setlocal
set "host=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%ProgramFiles%\PowerShell\7\pwsh.exe" (
  set "host=%ProgramFiles%\PowerShell\7\pwsh.exe"
) else (
  for %%P in (pwsh.exe) do if not "%%~$PATH:P"=="" set "host=%%~$PATH:P"
)
"%host%" -NoLogo -NoProfile -NonInteractive -STA -File "%~dp0Guardian.ps1" -SelfTest
if errorlevel 1 (
  echo This script could not start. Use the App package if your device allows it.
  echo No security settings were changed.
  pause
  exit /b 1
)
start "" "%host%" -NoLogo -NoProfile -STA -WindowStyle Hidden -File "%~dp0Guardian.ps1"
exit /b 0
