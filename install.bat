@echo off
setlocal DisableDelayedExpansion

set "OLD_CP="
for /f "tokens=2 delims=:" %%a in ('chcp') do set "OLD_CP=%%a"
if defined OLD_CP set "OLD_CP=%OLD_CP: =%"
chcp 65001 >nul 2>&1

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
set "PS1_PATH=%SCRIPT_DIR%\install.ps1"

if not exist "%PS1_PATH%" (
    echo [ERROR] Installer script not found: %PS1_PATH%
    if defined OLD_CP chcp %OLD_CP% >nul 2>&1
    exit /b 1
)

set "PS_EXE=powershell.exe"
where pwsh.exe >nul 2>&1 && set "PS_EXE=pwsh.exe"
"%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%PS1_PATH%" %*
set "RC=%ERRORLEVEL%"

if defined OLD_CP chcp %OLD_CP% >nul 2>&1
exit /b %RC%
