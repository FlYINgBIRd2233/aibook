@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
echo Starting NovelScope...
echo Project: %~dp0
echo.
set "NOVELSCOPE_PROJECT_ROOT=%~dp0"
if not defined NOVELSCOPE_REPORT_DIR set "NOVELSCOPE_REPORT_DIR=%~dp0..\aibookoutput"
if not defined NOVELSCOPE_API_PORT set "NOVELSCOPE_API_PORT=8000"
if not defined NOVELSCOPE_UI_PORT set "NOVELSCOPE_UI_PORT=5173"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\startup\start_novelscope.ps1"
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" (
  echo.
  echo Startup failed. See the reason above and log path shown by the launcher.
  pause
)
exit /b %RESULT%

