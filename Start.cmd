@echo off
setlocal
if exist "%~dp0runtime\pythonw.exe" (
  start "" "%~dp0runtime\pythonw.exe" -B "%~dp0app\steam_guard.pyw"
  exit /b
)
if exist "%~dp0steam_guard.pyw" (
  where pythonw.exe >nul 2>nul
  if not errorlevel 1 (
    start "" pythonw.exe -B "%~dp0steam_guard.pyw"
    exit /b
  )
)
echo Please extract the full Windows App package with its runtime folder.
pause
exit /b 1
