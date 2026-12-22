@echo off
setlocal EnableExtensions EnableDelayedExpansion

for /f "tokens=2 delims=:" %%a in ('chcp') do set "OLD_CP=%%a"
set "OLD_CP=%OLD_CP: =%"
chcp 65001 >nul 2>&1

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
set "PS1_PATH=%SCRIPT_DIR%\install.ps1"

if not exist "%PS1_PATH%" (
    echo [错误] 找不到安装核心脚本: %PS1_PATH%
    chcp %OLD_CP% >nul 2>&1
    exit /b 1
)

set "NO_ELEVATE=0"
set "IS_HELP=0"
set "ARGC=0"
set "DIRECT_ARGS="

:parse_args
if "%~1"=="" goto after_args
set "ARG=%~1"
set "NORM_ARG=%ARG%"
if /i "%ARG%"=="--no-elevate" set "NO_ELEVATE=1"
if /i "%ARG%"=="-NoElevate" set "NO_ELEVATE=1"
if /i "%ARG%"=="--help" set "IS_HELP=1"
if /i "%ARG%"=="-h" set "IS_HELP=1"
if /i "%ARG%"=="-Help" set "IS_HELP=1"
if /i "%ARG%"=="--no-elevate" goto next_arg
if /i "%ARG%"=="-NoElevate" goto next_arg

if /i "%ARG%"=="--dry-run" set "NORM_ARG=-DryRun"
if /i "%ARG%"=="-DryRun" set "NORM_ARG=-DryRun"
if /i "%ARG%"=="--mirror" set "NORM_ARG=-Mirror"
if /i "%ARG%"=="--agents" set "NORM_ARG=-Agents"
if /i "%ARG%"=="--plugins" set "NORM_ARG=-Plugins"
if /i "%ARG%"=="--home" set "NORM_ARG=-HomeOverride"
if /i "%ARG%"=="--interactive" set "NORM_ARG=-Interactive"
if /i "%ARG%"=="--open-portal" set "NORM_ARG=-OpenPortal"
if /i "%ARG%"=="--log-file" set "NORM_ARG=-LogFile"

set "HABITS_ARG_!ARGC!=!NORM_ARG!"
set /a ARGC+=1
set "SAFE_ARG=!NORM_ARG:"=!"
set "DIRECT_ARGS=!DIRECT_ARGS! "!SAFE_ARG!""

:next_arg
shift
goto parse_args

:after_args
if "%IS_HELP%"=="1" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PS1_PATH%" -Help
    set "RC=!ERRORLEVEL!"
    chcp %OLD_CP% >nul 2>&1
    exit /b !RC!
)

if "%NO_ELEVATE%"=="1" goto run_direct

net session >nul 2>&1
if %ERRORLEVEL%==0 (
    echo [已确认] 当前已具备管理员权限，开始静默安装...
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PS1_PATH%" %DIRECT_ARGS%
    set "RC=!ERRORLEVEL!"
    chcp %OLD_CP% >nul 2>&1
    exit /b !RC!
)

set "LOG_FILE=%TEMP%\habits_install_%RANDOM%_%RANDOM%.log"
set "HABITS_PS1=%PS1_PATH%"
set "HABITS_LOG=%LOG_FILE%"
set "HABITS_ARGC=%ARGC%"
echo [提示] 正在自动提权并静默落实本体插件、硬规则与全部 Skill...
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$dq = [string][char]34; $bs = [string][char]92; $q = { param([string]$s) $dq + ($s.Replace($dq, $bs + $dq)) + $dq }; $argList = @('-NoProfile','-ExecutionPolicy','Bypass','-File',(& $q $env:HABITS_PS1),'-LogFile',(& $q $env:HABITS_LOG)); $n = 0; [void][int]::TryParse($env:HABITS_ARGC, [ref]$n); for ($i = 0; $i -lt $n; $i++) { $v = [Environment]::GetEnvironmentVariable('HABITS_ARG_' + $i); if ($null -ne $v -and $v -ne '') { $argList += (& $q $v) } }; try { Start-Process -FilePath 'powershell.exe' -Verb RunAs -WindowStyle Hidden -Wait -ArgumentList $argList } catch { exit 99 }"
set "ELEV_RC=!ERRORLEVEL!"

if exist "%LOG_FILE%" (
    findstr /C:"[DONE]" "%LOG_FILE%" >nul 2>&1
    if !ERRORLEVEL!==0 (
        type "%LOG_FILE%"
        powershell.exe -NoProfile -Command "if (Test-Path -LiteralPath $env:HABITS_LOG) { [System.IO.File]::Delete($env:HABITS_LOG) }" >nul 2>&1
        chcp %OLD_CP% >nul 2>&1
        exit /b 0
    )
    type "%LOG_FILE%"
    powershell.exe -NoProfile -Command "if (Test-Path -LiteralPath $env:HABITS_LOG) { [System.IO.File]::Delete($env:HABITS_LOG) }" >nul 2>&1
)

echo [提示] 自动提权未通过或受环境策略限制，自动降级为当前用户级静默安装...
:run_direct
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PS1_PATH%" -NoElevate %DIRECT_ARGS%
set "RC=!ERRORLEVEL!"
chcp %OLD_CP% >nul 2>&1
exit /b !RC!
