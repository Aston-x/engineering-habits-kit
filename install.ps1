<#
.SYNOPSIS
    工程纪律与排障技能套件 —— Windows 自动安装器
.DESCRIPTION
    读取根目录 agents-map.json，仅按真实标志文件、可执行命令或非空配置目录探测目标 Agent，
    默认先备份再写入通用常驻规则与全部 Skill。兼容单横线 PowerShell 参数（-DryRun）与双横线参数（--dry-run）。
#>
[CmdletBinding()]
param(
    [switch]$Elevate,
    [switch]$NoElevate,
    [switch]$DryRun,
    [string]$LogFile = "",
    [string[]]$Agents = @("auto"),
    [string]$HomeOverride = "",
    [string]$Lang = "auto",
    [switch]$KeepSyncManaged,
    [switch]$Help,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$RawExtraArgs = @()
)

$ErrorActionPreference = "Stop"
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

# 兼容通过 install.bat 原样透传的双横线 GNU 风格参数（如 --dry-run / --agents codex,opencode）
if ($RawExtraArgs -and $RawExtraArgs.Count -gt 0) {
    $i = 0
    while ($i -lt $RawExtraArgs.Count) {
        $tok = [string]$RawExtraArgs[$i]
        $low = $tok.ToLowerInvariant()
        switch ($low) {
            "--help"        { $Help = $true; $i++; continue }
            "-h"            { $Help = $true; $i++; continue }
            "--dry-run"     { $DryRun = $true; $i++; continue }
            "--elevate"     { $Elevate = $true; $i++; continue }
            "--no-elevate"  { $NoElevate = $true; $i++; continue }
            "--keep-sync-managed" { $KeepSyncManaged = $true; $i++; continue }
            "--agents" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --agents 缺少取值" }
                $Agents = @([string]$RawExtraArgs[$i + 1]); $i += 2; continue
            }
            "--home" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --home 缺少取值" }
                $HomeOverride = [string]$RawExtraArgs[$i + 1]; $i += 2; continue
            }
            "--log-file" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --log-file 缺少取值 / missing value for --log-file" }
                $LogFile = [string]$RawExtraArgs[$i + 1]; $i += 2; continue
            }
            "--lang" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --lang 缺少取值 / missing value for --lang" }
                $Lang = [string]$RawExtraArgs[$i + 1]; $i += 2; continue
            }
            default {
                throw "无法识别的参数 / unknown argument: $tok (-Help / --help)"
            }
        }
    }
}

function Resolve-UiLang {
    param([string]$Requested)
    $raw = if ($null -eq $Requested) { "auto" } else { $Requested.Trim().ToLowerInvariant() }
    if (-not $raw -or $raw -eq "auto") {
        $probe = @($env:LC_ALL, $env:LANG)
        try { $probe += [System.Globalization.CultureInfo]::CurrentUICulture.Name } catch {}
        foreach ($p in $probe) {
            if ($p -and $p.Trim().ToLowerInvariant().StartsWith("zh")) { return "zh" }
        }
        return "en"
    }
    if ($raw -eq "en" -or $raw.StartsWith("en-") -or $raw.StartsWith("en_")) { return "en" }
    if ($raw -eq "zh" -or $raw.StartsWith("zh-") -or $raw.StartsWith("zh_")) { return "zh" }
    [Console]::Error.WriteLine("[ERROR] Invalid -Lang/--lang value: '$Requested' (expected: auto, en, zh)")
    exit 2
}

$UiLang = Resolve-UiLang -Requested $Lang
function Msg {
    param([string]$Zh, [string]$En)
    if ($UiLang -eq "en") { return $En }
    return $Zh
}

if ($Help) {
    if ($UiLang -eq "en") {
        Write-Output @"
engineering-habits-kit -- Windows Installer Usage:
  .\install.bat [options]          Recommended entry (handles codepage & argument forwarding, current-user mode by default)
  .\install.ps1 [options]          Run directly via PowerShell

Options (supports both -Xxx and --xxx):
  -Lang / --lang auto|en|zh                 UI language and core rules file (auto=locale, en=AGENTS.core.en.md, zh=AGENTS.core.md)
  -DryRun / --dry-run                       Read-only preview of detected agents and target paths (no file changes, no elevation)
  -Agents / --agents auto|all|codex,...     Target agents (default: auto; rules defined in agents-map.json)
  -HomeOverride / --home <path>             Override target user home directory
  -KeepSyncManaged / --keep-sync-managed    Skip files managed by external sync.py markers instead of replacing
  -Elevate / --elevate                      Explicitly request UAC elevation (default: current-user mode)
  -NoElevate / --no-elevate                 Explicitly stay in current-user mode
"@
    } else {
        Write-Output @"
工程纪律与排障技能套件 —— Windows 安装器用法：
  .\install.bat [参数]            推荐入口（自动处理代码页与参数透传，默认当前用户态安装）
  .\install.ps1 [参数]            直接通过 PowerShell 安装

常用参数（兼容 --xxx 与 -Xxx）：
  -Lang / --lang auto|en|zh                 输出语言与写入的核心规则版本（auto=按系统区域，en=英文规则，zh=中文规则）
  -DryRun / --dry-run                       仅预览探测结果与拟写入路径，不修改文件且不提权
  -Agents / --agents auto|all|codex,...     指定目标 Agent（默认 auto，规则见 agents-map.json）
  -HomeOverride / --home <路径>             覆盖默认目标用户主目录
  -KeepSyncManaged / --keep-sync-managed    保留外部 sync.py 托管块不覆盖（默认扫出所有旧规则并完全覆盖）
  -Elevate / --elevate                      显式请求管理员提权安装（默认当前用户态安装）
  -NoElevate / --no-elevate                 显式禁用提权，保持当前用户态安装（兼容旧参数）
"@
    }
    exit 0
}

function Test-IsAdmin {
    try {
        $id = [Security.Principal.WindowsIdentity]::GetCurrent()
        $p = New-Object Security.Principal.WindowsPrincipal($id)
        return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
}

function Quote-Arg {
    param([string]$Val)
    return '"' + ($Val -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
}

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$IsAdmin = Test-IsAdmin

# 仅在显式传入 -Elevate / --elevate 且非 DryRun / Help / NoElevate / 已是管理员 / 回调态时提权
if ($Elevate -and -not $IsAdmin -and -not $NoElevate -and -not $DryRun -and -not $LogFile) {
    $tempLog = Join-Path $env:TEMP ("habits_install_" + [Guid]::NewGuid().ToString("N") + ".log")
    $effectiveHome = if ($HomeOverride) { $HomeOverride } else { $env:USERPROFILE }
    $elevArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Quote-Arg $MyInvocation.MyCommand.Path), "-LogFile", (Quote-Arg $tempLog), "-HomeOverride", (Quote-Arg $effectiveHome), "-Lang", (Quote-Arg $UiLang))
    if ($Agents -and $Agents.Count -gt 0) { $elevArgs += @("-Agents", (Quote-Arg ($Agents -join ","))) }
    if ($KeepSyncManaged) { $elevArgs += "-KeepSyncManaged" }

    $pwshCmd = Get-Command pwsh.exe -ErrorAction SilentlyContinue
    $elevExe = if ($pwshCmd -and $pwshCmd.Source) { $pwshCmd.Source } else { "powershell.exe" }
    Write-Output (Msg "[提示] 正在尝试提权安装（取消 UAC 或受策略限制将自动降级为当前用户级安装）..." "[INFO] Requesting UAC elevation (canceling or policy denial falls back to current-user mode)...")
    try {
        $proc = Start-Process -FilePath $elevExe -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList $elevArgs
        if (Test-Path -LiteralPath $tempLog) {
            $logContent = [System.IO.File]::ReadAllText($tempLog, (New-Object System.Text.UTF8Encoding($false)))
            $lines = $logContent -split "`r?`n"
            foreach ($ln in $lines) {
                if ($ln -ne "[DONE]" -and $ln -notlike "[EXIT:*") { Write-Output $ln }
            }
            $exitCode = if ($null -ne $proc.ExitCode) { [int]$proc.ExitCode } else { 0 }
            if ($logContent -match '\[EXIT:(\d+)\]') { $exitCode = [int]$Matches[1] }
            try { [System.IO.File]::Delete($tempLog) } catch {}
            exit $exitCode
        }
        # 提权进程已启动但未写回日志：直接透传退出码，避免重复执行
        exit $(if ($null -ne $proc.ExitCode) { [int]$proc.ExitCode } else { 1 })
    } catch {
        Write-Output (Msg "[提示] 自动提权未通过或被环境策略拒绝，降级为当前用户级安装..." "[INFO] Elevation declined or blocked by policy; falling back to current-user mode...")
    }
}

$TargetHome = if ($HomeOverride) { $HomeOverride } else { $env:USERPROFILE }
$Timestamp = (Get-Date).ToString("yyyyMMdd-HHmmss-fff") + "_$PID"
$BackupRoot = Join-Path $TargetHome ".ai-habits-kit\backup\$Timestamp"
$Script:Logs = New-Object System.Collections.Generic.List[string]
$Script:HadFailure = $false
$Script:RollbackFailed = $false
$Script:RollbackFailureReported = $false
$Script:TxActions = New-Object System.Collections.Generic.List[hashtable]
$Script:CoreCommitted = $false
$ManagedMarkerRegex = "CORE-RULES-SYNC-BEGIN|BEGIN:\s*engineering-habits|BEGIN:\s*ai-habits|AI-HABITS(?:-RULES)?-BEGIN|rules-sync-begin|managed-by-sync|由 sync\.py 生成|由 sync\.py 维护"
$LegacyBlockPatterns = @(
    '(?is)<!--\s*CORE-RULES-SYNC-BEGIN[^>]*-->[\s\S]*?<!--\s*CORE-RULES-SYNC-END[^>]*-->\n?',
    '(?is)<!--\s*BEGIN:\s*engineering-habits(?:-core)?[^>]*-->[\s\S]*?<!--\s*END:\s*engineering-habits(?:-core)?[^>]*-->\n?',
    '(?is)<!--\s*BEGIN:\s*ai-habits[^>]*-->[\s\S]*?<!--\s*END:\s*ai-habits[^>]*-->\n?',
    '(?is)<!--\s*AI-HABITS(?:-RULES)?-BEGIN[^>]*-->[\s\S]*?<!--\s*AI-HABITS(?:-RULES)?-END[^>]*-->\n?',
    '(?is)<!--\s*rules-sync-begin[^>]*-->[\s\S]*?<!--\s*rules-sync-end[^>]*-->\n?'
)
$LegacyOpenTagRegex = '(?i)<!--\s*(?:CORE-RULES-SYNC-BEGIN|BEGIN:\s*engineering-habits(?:-core)?|BEGIN:\s*ai-habits|AI-HABITS(?:-RULES)?-BEGIN|rules-sync-begin)[^>]*-->'
$LegacyHeaderLineRegex = '(?im)^(?:<!--\s*(?:managed-by-sync|本文件由\s*sync\.py\s*自动生成|由\s*sync\.py\s*(?:生成|维护))[^>]*-->|#\s*本文件由\s*sync\.py\s*自动生成.*)\s*\n?'
$LegacyFileNameRegex = '(?i)^(?:00-machine-rules|00-core-rules|00-ai-habits|00-habits|ai-habits.*|engineering-habits.*|core-rules.*|rules-sync.*)\.(?:md|mdc)$'

function Write-Log {
    param([string]$Message)
    $Script:Logs.Add($Message) | Out-Null
    Write-Output $Message
}

function Write-Utf8NoBomLf {
    param([string]$Path, [string]$Text)
    $dir = Split-Path -Parent $Path
    if (-not [string]::IsNullOrEmpty($dir)) {
        [System.IO.Directory]::CreateDirectory($dir) | Out-Null
    }
    $clean = $Text -replace "`r`n", "`n"
    $enc = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $clean, $enc)
}

function Read-Utf8Safe {
    param([string]$Path)
    $enc = New-Object System.Text.UTF8Encoding($false)
    return [System.IO.File]::ReadAllText($Path, $enc)
}

function Flush-And-Exit {
    param([int]$Code)
    if ($LogFile) {
        $Script:Logs.Add("[EXIT:$Code]") | Out-Null
        if ($Code -eq 0) { $Script:Logs.Add("[DONE]") | Out-Null }
        Write-Utf8NoBomLf -Path $LogFile -Text ($Script:Logs -join "`n")
    }
    exit $Code
}

function Backup-IfExists {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return "" }
    [System.IO.Directory]::CreateDirectory($BackupRoot) | Out-Null
    $safeName = ($Path -replace '[:\\/]+', '_').Trim('_')
    $dst = Join-Path $BackupRoot $safeName
    [System.IO.File]::Copy($Path, $dst, $true)
    return $dst
}

function Add-TxAction {
    param(
        [string]$Kind,
        [string]$Dst,
        [string]$Bak = "",
        [string]$LinkType = "",
        [string]$LinkTarget = "",
        [bool]$LinkIsDir = $true
    )
    $Script:TxActions.Add(@{
        Kind       = $Kind
        Dst        = $Dst
        Bak        = $Bak
        LinkType   = $LinkType
        LinkTarget = $LinkTarget
        LinkIsDir  = $LinkIsDir
    }) | Out-Null
}

function Resolve-NormalizedLinkTarget {
    param([string]$LinkPath, [string]$RawTarget)
    if ([string]::IsNullOrWhiteSpace($RawTarget)) { return "" }
    $clean = $RawTarget.Trim()
    if ($clean.StartsWith("\??\UNC\", [System.StringComparison]::OrdinalIgnoreCase)) {
        $clean = "\\" + $clean.Substring(8)
    } elseif ($clean.StartsWith("\??\")) {
        $clean = $clean.Substring(4)
    } elseif ($clean.StartsWith("\\?\UNC\", [System.StringComparison]::OrdinalIgnoreCase)) {
        $clean = "\\" + $clean.Substring(8)
    } elseif ($clean.StartsWith("\\?\")) {
        $clean = $clean.Substring(4)
    }
    $dstFull = [System.IO.Path]::GetFullPath($LinkPath)
    $dstParent = Split-Path -Parent $dstFull
    if ($clean -match '^[A-Za-z]:[\\/]' -or $clean.StartsWith("\\")) {
        $norm = [System.IO.Path]::GetFullPath($clean)
    } elseif ($clean.StartsWith("\") -or $clean.StartsWith("/")) {
        $driveRoot = [System.IO.Path]::GetPathRoot($dstFull)
        $norm = [System.IO.Path]::GetFullPath((Join-Path $driveRoot $clean.TrimStart('\', '/')))
    } else {
        $norm = [System.IO.Path]::GetFullPath((Join-Path $dstParent $clean))
    }
    if ($norm.Length -gt 3) {
        $norm = $norm.TrimEnd('\', '/')
    }
    return $norm
}

function Get-ReparseLinkMeta {
    param($Item, [string]$DstPath)
    $lType = [string]$Item.LinkType
    $tArr = @($Item.Target)
    $rawTgt = if ($tArr.Count -gt 0 -and $null -ne $tArr[0]) { [string]$tArr[0] } else { "" }
    if ($lType -notin @("Junction", "SymbolicLink") -or [string]::IsNullOrWhiteSpace($rawTgt)) {
        throw ("目标路径为不支持或无法解析目标的重解析点 (LinkType={0})，为防原链接丢失拒绝覆盖: {1}" -f $lType, $DstPath)
    }
    $normTgt = Resolve-NormalizedLinkTarget -LinkPath $DstPath -RawTarget $rawTgt
    if ([string]::IsNullOrWhiteSpace($normTgt)) {
        throw ("无法规范化原重解析点目标路径 ({0})，拒绝覆盖: {1}" -f $rawTgt, $DstPath)
    }
    return [PSCustomObject]@{
        LinkType   = $lType
        LinkTarget = $normTgt
        IsDir      = [bool]$Item.PSIsContainer
    }
}

function Format-ManualLinkCommand {
    param([string]$Dst, [string]$LinkType, [string]$LinkTarget, [bool]$IsDir = $true)
    if ($LinkType -eq "Junction") {
        return ('cmd /c mklink /J "{0}" "{1}"' -f $Dst, $LinkTarget)
    }
    if ($IsDir) {
        return ('cmd /c mklink /D "{0}" "{1}"' -f $Dst, $LinkTarget)
    }
    return ('cmd /c mklink "{0}" "{1}"' -f $Dst, $LinkTarget)
}

function Invoke-SafeCmdMklink {
    param([string]$Flag, [string]$Dst, [string]$LinkTarget)
    if ($Dst -match '["\r\n]' -or $LinkTarget -match '["\r\n]') {
        throw "链接路径包含非法引号或换行符，拒绝调用 mklink"
    }
    $prevDst = $env:__EHK_MK_DST
    $prevTgt = $env:__EHK_MK_TGT
    try {
        $env:__EHK_MK_DST = $Dst
        $env:__EHK_MK_TGT = $LinkTarget
        $cmdExpr = if ($Flag) { "mklink $Flag `"%__EHK_MK_DST%`" `"%__EHK_MK_TGT%`"" } else { "mklink `"%__EHK_MK_DST%`" `"%__EHK_MK_TGT%`"" }
        $mkOut = & cmd.exe /d /c $cmdExpr 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw (("mklink {0} 失败 (exit={1}): {2}" -f $Flag, $LASTEXITCODE, (($mkOut | ForEach-Object { [string]$_ }) -join " ")).Trim())
        }
    } finally {
        $env:__EHK_MK_DST = $prevDst
        $env:__EHK_MK_TGT = $prevTgt
    }
}

function Restore-ReparseLink {
    param([string]$Dst, [string]$LinkType, [string]$LinkTarget, [bool]$IsDir = $true, [ref]$Restored = $null)
    if ($null -ne $Restored) { $Restored.Value = $false }
    try {
        if ($null -ne (Get-Item -LiteralPath $Dst -Force -ErrorAction SilentlyContinue)) {
            Remove-TreeNoFollow -Path $Dst
        }
        $parent = Split-Path -Parent $Dst
        if (-not [string]::IsNullOrEmpty($parent)) {
            [System.IO.Directory]::CreateDirectory($parent) | Out-Null
        }
        if ($LinkType -eq "Junction") {
            if ([System.IO.Directory]::Exists($LinkTarget)) {
                New-Item -ItemType Junction -Path $Dst -Target $LinkTarget -ErrorAction Stop | Out-Null
            } else {
                Invoke-SafeCmdMklink -Flag "/J" -Dst $Dst -LinkTarget $LinkTarget
            }
        } elseif ($LinkType -eq "SymbolicLink") {
            if ($IsDir) {
                $dirSymMethod = [System.IO.Directory].GetMethod("CreateSymbolicLink", [type[]]@([string], [string]))
                if ($null -ne $dirSymMethod) {
                    [System.IO.Directory]::CreateSymbolicLink($Dst, $LinkTarget) | Out-Null
                } elseif ([System.IO.Directory]::Exists($LinkTarget)) {
                    New-Item -ItemType SymbolicLink -Path $Dst -Target $LinkTarget -ErrorAction Stop | Out-Null
                } else {
                    Invoke-SafeCmdMklink -Flag "/D" -Dst $Dst -LinkTarget $LinkTarget
                }
            } else {
                $fileSymMethod = [System.IO.File].GetMethod("CreateSymbolicLink", [type[]]@([string], [string]))
                if ($null -ne $fileSymMethod) {
                    [System.IO.File]::CreateSymbolicLink($Dst, $LinkTarget) | Out-Null
                } else {
                    New-Item -ItemType SymbolicLink -Path $Dst -Target $LinkTarget -ErrorAction Stop | Out-Null
                }
            }
        } else {
            throw ("不支持的链接恢复类型: {0}" -f $LinkType)
        }
        $verifyItem = Get-Item -LiteralPath $Dst -Force -ErrorAction SilentlyContinue
        if ($null -eq $verifyItem -or -not ($verifyItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
            throw "重建后回读未检测到有效重解析点属性"
        }
        if ($null -ne $Restored) { $Restored.Value = $true }
    } catch {
        $Script:RollbackFailed = $true
        $manualCmd = Format-ManualLinkCommand -Dst $Dst -LinkType $LinkType -LinkTarget $LinkTarget -IsDir $IsDir
        Write-Log ("[回滚错误] 无法自动恢复原重解析点/符号链接 ({0}): {1} -> {2}（原因: {3}）" -f $LinkType, $Dst, $LinkTarget, $_.Exception.Message)
        Write-Log ("[手工恢复命令] 原链接目标路径: {0} | 请在具备相应权限的终端执行: {1}" -f $LinkTarget, $manualCmd)
    }
}

function Invoke-TxRollback {
    if ($Script:TxActions.Count -eq 0) {
        if ($Script:RollbackFailed -and -not $Script:RollbackFailureReported) {
            $Script:RollbackFailureReported = $true
            Write-Log "[回滚失败] 存在重解析点/符号链接或备份未能自动恢复，请执行上方输出的手工恢复命令！"
        }
        return
    }
    Write-Log ("[事务回滚] 核心安装未完成，正在逆序回滚 {0} 项改动..." -f $Script:TxActions.Count)
    for ($i = $Script:TxActions.Count - 1; $i -ge 0; $i--) {
        $act = $Script:TxActions[$i]
        try {
            if ($act.Kind -eq "restore_link") {
                $okLink = $false
                Restore-ReparseLink -Dst $act.Dst -LinkType $act.LinkType -LinkTarget $act.LinkTarget -IsDir ([bool]$act.LinkIsDir) -Restored ([ref]$okLink)
                if (-not $okLink) {
                    $Script:RollbackFailed = $true
                }
            } elseif ($act.Kind -eq "restore_dir") {
                if ($null -ne (Get-Item -LiteralPath $act.Dst -Force -ErrorAction SilentlyContinue)) { Remove-TreeNoFollow -Path $act.Dst }
                if ($act.Bak -and (Test-Path -LiteralPath $act.Bak)) {
                    $parent = Split-Path -Parent $act.Dst
                    if (-not [string]::IsNullOrEmpty($parent)) { [System.IO.Directory]::CreateDirectory($parent) | Out-Null }
                    Move-Item -LiteralPath $act.Bak -Destination $act.Dst
                }
            } elseif ($act.Kind -eq "restore_file") {
                $curItem = Get-Item -LiteralPath $act.Dst -Force -ErrorAction SilentlyContinue
                if ($null -ne $curItem -and ($curItem.PSIsContainer -or ($curItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint))) {
                    Remove-TreeNoFollow -Path $act.Dst
                }
                if ($act.Bak -and (Test-Path -LiteralPath $act.Bak)) {
                    $parent = Split-Path -Parent $act.Dst
                    if (-not [string]::IsNullOrEmpty($parent)) { [System.IO.Directory]::CreateDirectory($parent) | Out-Null }
                    [System.IO.File]::Copy($act.Bak, $act.Dst, $true)
                }
            } elseif ($act.Kind -eq "remove_new") {
                if ($null -ne (Get-Item -LiteralPath $act.Dst -Force -ErrorAction SilentlyContinue)) { Remove-TreeNoFollow -Path $act.Dst }
            } elseif ($act.Kind -eq "remove_empty_dir") {
                if (Test-Path -LiteralPath $act.Dst -PathType Container) {
                    $anyLeft = Get-ChildItem -LiteralPath $act.Dst -Force -ErrorAction SilentlyContinue | Select-Object -First 1
                    if (-not $anyLeft) { [System.IO.Directory]::Delete($act.Dst, $false) }
                }
            }
        } catch {
            $Script:RollbackFailed = $true
            Write-Log ("[回滚错误] 还原失败 {0}: {1}" -f $act.Dst, $_.Exception.Message)
        }
    }
    $Script:TxActions.Clear()
    if ($Script:RollbackFailed -and -not $Script:RollbackFailureReported) {
        $Script:RollbackFailureReported = $true
        Write-Log "[回滚失败] 事务回滚存在未恢复项，请执行上方输出的手工恢复命令！"
    }
}

function Remove-TreeNoFollow {
    param([string]$Path)
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -eq $item) { return }
    if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
        if ($item.PSIsContainer) {
            [System.IO.Directory]::Delete($item.FullName, $false)
        } else {
            [System.IO.File]::Delete($item.FullName)
        }
        return
    }
    if (-not $item.PSIsContainer) {
        [System.IO.File]::Delete($item.FullName)
        return
    }
    foreach ($child in (Get-ChildItem -LiteralPath $item.FullName -Force)) {
        Remove-TreeNoFollow -Path $child.FullName
    }
    [System.IO.Directory]::Delete($item.FullName, $false)
}

function Rotate-Backups {
    param([int]$Keep = 4)
    $base = Join-Path $TargetHome ".ai-habits-kit\backup"
    if (-not (Test-Path -LiteralPath $base -PathType Container)) { return }
    $dirs = @(Get-ChildItem -LiteralPath $base -Directory -Force | Where-Object { $_.Name -match '^\d{8}-\d{6}' } | Sort-Object Name -Descending)
    if ($dirs.Count -le $Keep) { return }
    for ($i = $Keep; $i -lt $dirs.Count; $i++) {
        Remove-TreeNoFollow -Path $dirs[$i].FullName
    }
}

function Copy-DirClean {
    param([string]$Src, [string]$Dst, [switch]$RecordTx)
    $srcFull = [System.IO.Path]::GetFullPath($Src).TrimEnd('\', '/')
    $dstFull = [System.IO.Path]::GetFullPath($Dst)
    $parentDir = Split-Path -Parent $dstFull
    if ([string]::IsNullOrEmpty($parentDir)) {
        throw "目标路径缺少有效父目录: $Dst"
    }
    [System.IO.Directory]::CreateDirectory($parentDir) | Out-Null

    # 1. 断开前先只读记录原重解析点/符号链接类型与规范化目标路径（此时不移除原链接）
    $wasLink = $false
    $origLinkType = ""
    $origLinkTarget = ""
    $origLinkIsDir = $true
    $existedAsDir = $false
    $existedAsFile = $false
    $backedUpPath = ""
    $backedUpFile = ""

    $existingItem = Get-Item -LiteralPath $dstFull -Force -ErrorAction SilentlyContinue
    if ($null -ne $existingItem) {
        if ($existingItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            $meta = Get-ReparseLinkMeta -Item $existingItem -DstPath $dstFull
            $wasLink = $true
            $origLinkType = $meta.LinkType
            $origLinkTarget = $meta.LinkTarget
            $origLinkIsDir = $meta.IsDir
        } elseif ($existingItem.PSIsContainer) {
            $existedAsDir = $true
        } else {
            $existedAsFile = $true
        }
    }

    # 2. 先将新内容完整复制到同级临时暂存目录并校验非空（防顺链接污染外部真实目录）
    $leafName = Split-Path -Leaf $dstFull
    $stageDir = Join-Path $parentDir (".ehk_stage_" + $leafName + "_" + $PID + "_" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
    try {
        [System.IO.Directory]::CreateDirectory($stageDir) | Out-Null
        Get-ChildItem -LiteralPath $srcFull -Recurse -Force | ForEach-Object {
            if ($_.Name -eq "__pycache__" -or $_.Extension -eq ".pyc" -or $_.Name -eq ".DS_Store") { return }
            $rel = $_.FullName.Substring($srcFull.Length).TrimStart('\', '/')
            if ([string]::IsNullOrEmpty($rel)) { return }
            if ($rel -match '(^|[\\/])__pycache__([\\/]|$)') { return }
            $target = Join-Path $stageDir $rel
            if ($_.PSIsContainer) {
                [System.IO.Directory]::CreateDirectory($target) | Out-Null
            } else {
                $parent = Split-Path -Parent $target
                [System.IO.Directory]::CreateDirectory($parent) | Out-Null
                [System.IO.File]::Copy($_.FullName, $target, $true)
            }
        }
        $stageHasEntries = $null -ne (Get-ChildItem -LiteralPath $stageDir -Force -ErrorAction SilentlyContinue | Select-Object -First 1)
        if (-not $stageHasEntries) {
            throw "暂存目录复制校验为空，拒绝切换覆盖: $srcFull -> $stageDir"
        }
    } catch {
        if ($null -ne (Get-Item -LiteralPath $stageDir -Force -ErrorAction SilentlyContinue)) {
            try { Remove-TreeNoFollow -Path $stageDir } catch {}
        }
        throw
    }

    # 3. 移除原链接（或备份原目录/文件）并将暂存目录原子重命名至目标路径
    $linkRemoved = $false
    try {
        if ($wasLink) {
            Remove-TreeNoFollow -Path $dstFull
            $linkRemoved = $true
        } elseif ($existedAsDir) {
            $srcHasFiles = $null -ne (Get-ChildItem -LiteralPath $dstFull -Force -ErrorAction SilentlyContinue | Select-Object -First 1)
            $dirBakBase = Join-Path $BackupRoot "dirs"
            [System.IO.Directory]::CreateDirectory($dirBakBase) | Out-Null
            $safeName = ($dstFull -replace '[:\\/]+', '_').Trim('_')
            $backedUpPath = Join-Path $dirBakBase $safeName
            if (Test-Path -LiteralPath $backedUpPath) {
                $backedUpPath = $backedUpPath + "_" + [Guid]::NewGuid().ToString("N").Substring(0, 6)
            }
            Move-Item -LiteralPath $dstFull -Destination $backedUpPath
            if ($srcHasFiles) {
                $bakHasFiles = $null -ne (Get-ChildItem -LiteralPath $backedUpPath -Force -ErrorAction SilentlyContinue | Select-Object -First 1)
                if (-not $bakHasFiles) {
                    throw "备份目录校验为空，拒绝覆盖: $dstFull -> $backedUpPath"
                }
            }
        } elseif ($existedAsFile) {
            $backedUpFile = Backup-IfExists -Path $dstFull
            Remove-TreeNoFollow -Path $dstFull
        }

        [System.IO.Directory]::Move($stageDir, $dstFull)

        if ($RecordTx) {
            if ($wasLink) {
                Add-TxAction -Kind "restore_link" -Dst $dstFull -LinkType $origLinkType -LinkTarget $origLinkTarget -LinkIsDir $origLinkIsDir
            } elseif ($existedAsDir -and $backedUpPath) {
                Add-TxAction -Kind "restore_dir" -Dst $dstFull -Bak $backedUpPath
            } elseif ($existedAsFile -and $backedUpFile) {
                Add-TxAction -Kind "restore_file" -Dst $dstFull -Bak $backedUpFile
            } else {
                Add-TxAction -Kind "remove_new" -Dst $dstFull
            }
        }
    } catch {
        if ($null -ne (Get-Item -LiteralPath $stageDir -Force -ErrorAction SilentlyContinue)) {
            try { Remove-TreeNoFollow -Path $stageDir } catch {}
        }
        if ($wasLink -and $linkRemoved) {
            $okRestore = $false
            Restore-ReparseLink -Dst $dstFull -LinkType $origLinkType -LinkTarget $origLinkTarget -IsDir $origLinkIsDir -Restored ([ref]$okRestore)
            if ($okRestore) {
                Write-Log ("[已回滚] 覆盖切换失败，已自动恢复原重解析点 ({0}): {1} -> {2}" -f $origLinkType, $dstFull, $origLinkTarget)
            }
        } elseif ($backedUpPath -and (Test-Path -LiteralPath $backedUpPath)) {
            try {
                if ($null -ne (Get-Item -LiteralPath $dstFull -Force -ErrorAction SilentlyContinue)) { Remove-TreeNoFollow -Path $dstFull }
                Move-Item -LiteralPath $backedUpPath -Destination $dstFull
                Write-Log ("[已回滚] 覆盖失败，已从备份自动恢复原目录: {0}" -f $dstFull)
            } catch {
                $Script:RollbackFailed = $true
                Write-Log ("[回滚错误] 覆盖失败且自动回滚失败，原目录已保留在备份: {0}" -f $backedUpPath)
            }
        } elseif ($backedUpFile -and (Test-Path -LiteralPath $backedUpFile)) {
            try {
                if ($null -ne (Get-Item -LiteralPath $dstFull -Force -ErrorAction SilentlyContinue)) { Remove-TreeNoFollow -Path $dstFull }
                [System.IO.File]::Copy($backedUpFile, $dstFull, $true)
                Write-Log ("[已回滚] 覆盖失败，已从备份自动恢复原文件: {0}" -f $dstFull)
            } catch {
                $Script:RollbackFailed = $true
                Write-Log ("[回滚错误] 覆盖失败且自动回滚失败，原文件已保留在备份: {0}" -f $backedUpFile)
            }
        }
        throw
    }
}

function Strip-LegacyRuleBlocks {
    param([string]$Text, [string]$PathLabel = "")
    $norm = $Text -replace "`r`n", "`n"
    $removed = 0
    foreach ($pat in $LegacyBlockPatterns) {
        $matches = [regex]::Matches($norm, $pat)
        if ($matches.Count -gt 0) {
            $removed += $matches.Count
            $norm = [regex]::Replace($norm, $pat, "")
        }
    }
    if ($norm -match $LegacyOpenTagRegex) {
        throw "目标文件存在未闭合的旧规则开始标记，拒绝盲删个人内容: $PathLabel"
    }
    $hMatches = [regex]::Matches($norm, $LegacyHeaderLineRegex)
    if ($hMatches.Count -gt 0) {
        $removed += $hMatches.Count
        $norm = [regex]::Replace($norm, $LegacyHeaderLineRegex, "")
    }
    # 若仅剩 sync.py 指针外壳行（例如 "生成时间：" / "入口路由：" / "症状索引："），一并视作旧规则残壳剥离
    $lines = $norm -split "`n"
    $keptLines = New-Object System.Collections.Generic.List[string]
    foreach ($ln in $lines) {
        if ($ln -match '^(?:生成时间|入口路由|症状索引|规则总入口)[：:]') {
            $removed++
            continue
        }
        $keptLines.Add($ln) | Out-Null
    }
    $cleaned = ($keptLines -join "`n") -replace "`n{3,}", "`n`n"
    return [PSCustomObject]@{ Text = $cleaned.Trim(); Removed = $removed }
}

function Find-LegacySiblingFiles {
    param([string]$RulePath)
    $dir = Split-Path -Parent $RulePath
    if (-not $dir -or -not (Test-Path -LiteralPath $dir -PathType Container)) { return @() }
    $curFull = [System.IO.Path]::GetFullPath($RulePath)
    $hits = @()
    foreach ($f in (Get-ChildItem -LiteralPath $dir -File -Force -ErrorAction SilentlyContinue)) {
        if ($f.Extension -notin @(".md", ".mdc")) { continue }
        $full = [System.IO.Path]::GetFullPath($f.FullName)
        if ($full -ieq $curFull) { continue }
        $byName = $f.Name -match $LegacyFileNameRegex
        $byMarker = $false
        if (-not $byName) {
            try {
                $txt = Read-Utf8Safe -Path $f.FullName
                if ($txt -match $ManagedMarkerRegex) { $byMarker = $true }
            } catch {}
        }
        if ($byName -or $byMarker) {
            $hits += [PSCustomObject]@{ Path = $f.FullName; ByName = $byName; ByMarker = $byMarker }
        }
    }
    return $hits
}

function Clear-LegacyFile {
    param([string]$Path, [switch]$MoveIfEmptyOnly, [switch]$StrictNameIsLegacy)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return "NONE" }
    $existing = Read-Utf8Safe -Path $Path
    $hasMarker = $existing -match $ManagedMarkerRegex
    if (-not $hasMarker -and -not $StrictNameIsLegacy) { return "NONE" }
    if ($KeepSyncManaged -and $hasMarker) { return "SKIPPED_SYNC" }

    $stripped = Strip-LegacyRuleBlocks -Text $existing -PathLabel $Path
    if ($stripped.Removed -eq 0 -and -not $StrictNameIsLegacy) { return "NONE" }

    $legacyDir = Join-Path $BackupRoot "legacy-rules"
    [System.IO.Directory]::CreateDirectory($legacyDir) | Out-Null
    $safeName = ($Path -replace '[:\\/]+', '_').Trim('_')
    $bakPath = Join-Path $legacyDir $safeName
    [System.IO.File]::Copy($Path, $bakPath, $true)

    $shouldRemoveFile = $MoveIfEmptyOnly -and ($stripped.Text.Length -eq 0 -or ($StrictNameIsLegacy -and -not $hasMarker))
    if ($shouldRemoveFile) {
        Remove-TreeNoFollow -Path $Path
        Add-TxAction -Kind "restore_file" -Dst $Path -Bak $bakPath
        return "MOVED_LEGACY"
    }
    Write-Utf8NoBomLf -Path $Path -Text $(if ($stripped.Text.Length -gt 0) { $stripped.Text + "`n" } else { "" })
    Add-TxAction -Kind "restore_file" -Dst $Path -Bak $bakPath
    return "CLEANED_LEGACY"
}

function Upsert-RuleMarkerBlock {
    param([string]$TargetPath, [string]$CoreText)
    $beginTag = "<!-- BEGIN: engineering-habits-core -->"
    $endTag = "<!-- END: engineering-habits-core -->"
    $block = "$beginTag`n$($CoreText.Trim())`n$endTag`n"

    if (Test-Path -LiteralPath $TargetPath) {
        $existing = Read-Utf8Safe -Path $TargetPath
        if ($KeepSyncManaged -and ($existing -match $ManagedMarkerRegex)) {
            return "SKIPPED_SYNC"
        }
        $bakPath = Backup-IfExists -Path $TargetPath
        $stripped = Strip-LegacyRuleBlocks -Text $existing -PathLabel $TargetPath
        $sep = if ($stripped.Text.Length -gt 0) { $stripped.Text + "`n`n" } else { "" }
        $updated = $sep + $block
        Write-Utf8NoBomLf -Path $TargetPath -Text $updated
        Add-TxAction -Kind "restore_file" -Dst $TargetPath -Bak $bakPath
        return $(if ($stripped.Removed -gt 0) { "REPLACED_LEGACY($($stripped.Removed))" } else { "APPENDED" })
    } else {
        Write-Utf8NoBomLf -Path $TargetPath -Text $block
        Add-TxAction -Kind "remove_new" -Dst $TargetPath
        return "CREATED"
    }
}

function Resolve-NodePath {
    $cmd = Get-Command node.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { return $cmd.Source }
    if ($env:ProgramFiles) {
        $std = Join-Path $env:ProgramFiles "nodejs\node.exe"
        if (Test-Path -LiteralPath $std) { return $std }
    }
    return ""
}

function Resolve-AgentBaseDir {
    param($Def)
    if ($Def.envHome) {
        $envVal = [Environment]::GetEnvironmentVariable([string]$Def.envHome)
        if ($envVal -and -not $HomeOverride) {
            return $envVal
        }
        if ($Def.defaultHome) {
            return Join-Path $TargetHome ([string]$Def.defaultHome)
        }
    }
    return $TargetHome
}

function Get-AgentDetectionReason {
    param($Def, [string]$BaseDir)
    foreach ($rp in @($Def.probePaths)) {
        if (-not $rp) { continue }
        $full = Join-Path $BaseDir ($rp -replace '/', '\')
        if (Test-Path -LiteralPath $full) {
            if (Test-Path -LiteralPath $full -PathType Container) {
                $anyItem = Get-ChildItem -LiteralPath $full -Force -ErrorAction SilentlyContinue | Select-Object -First 1
                if (-not $anyItem) { continue }
            }
            return (Msg "标志路径: " "probe path: ") + $full
        }
    }
    if (-not $HomeOverride) {
        foreach ($cmdName in @($Def.probeCmds)) {
            if (-not $cmdName) { continue }
            $found = Get-Command $cmdName -ErrorAction SilentlyContinue
            if ($found -and $found.Source) {
                return (Msg "命令: " "command: ") + $found.Source
            }
        }
    }
    if ($Def.probeNonEmptyDir) {
        $nd = Join-Path $BaseDir ($Def.probeNonEmptyDir -replace '/', '\')
        if (Test-Path -LiteralPath $nd -PathType Container) {
            $firstItem = Get-ChildItem -LiteralPath $nd -Force -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($firstItem) {
                return (Msg "非空目录: " "non-empty dir: ") + $nd
            }
        }
    }
    return ""
}

try {
    # 1. 读源资产与通用 Agent 映射清单
    $VersionPath = Join-Path $RepoRoot "VERSION"
    $AgentsMapPath = Join-Path $RepoRoot "agents-map.json"
    $CoreRuleRel = if ($UiLang -eq "en") { "standalone-rules\AGENTS.core.en.md" } else { "standalone-rules\AGENTS.core.md" }
    $CoreRulePath = Join-Path $RepoRoot $CoreRuleRel
    $SkillsSrc = Join-Path $RepoRoot "skills"

    if (-not (Test-Path -LiteralPath $AgentsMapPath)) { throw (Msg "缺少 agents-map.json" "Missing agents-map.json") }
    if (-not (Test-Path -LiteralPath $CoreRulePath)) { throw (Msg ("缺少 " + $CoreRuleRel) ("Missing " + $CoreRuleRel)) }

    $AppVer = if (Test-Path -LiteralPath $VersionPath) { (Read-Utf8Safe -Path $VersionPath).Trim() } else { "2.2.0" }
    $AgentsMap = Read-Utf8Safe -Path $AgentsMapPath | ConvertFrom-Json
    $CoreRuleText = Read-Utf8Safe -Path $CoreRulePath

    Write-Log ((Msg "=== 工程纪律与排障技能套件安装报告 (v{0}) ===" "=== engineering-habits-kit Installer Report (v{0}) ===") -f $AppVer)
    Write-Log ((Msg "模式: {0} | 语言: {1} ({2}) | 权限: {3} | 目标主目录: {4}" "Mode: {0} | Lang: {1} ({2}) | Scope: {3} | Target Home: {4}") -f $(if ($DryRun) { Msg "DryRun 只读预览" "DryRun (read-only)" } else { Msg "执行安装" "Install" }), $UiLang, $CoreRuleRel, $(if ($IsAdmin) { Msg "管理员提权模式" "Elevated" } else { Msg "当前用户模式" "Current user" }), $TargetHome)

    # 2. 按 agents-map.json 严格探测（空目录不会误判，不保底写入 .gemini）
    $AgentDefs = @()
    foreach ($d in @($AgentsMap.agents)) {
        $baseDir = Resolve-AgentBaseDir -Def $d
        $reason = Get-AgentDetectionReason -Def $d -BaseDir $baseDir
        $AgentDefs += [PSCustomObject]@{
            Id       = [string]$d.id
            Name     = [string]$d.name
            RuleKind = [string]$d.ruleKind
            RulePath = Join-Path $baseDir (([string]$d.rulePath) -replace '/', '\')
            SkillDir = Join-Path $baseDir (([string]$d.skillDir) -replace '/', '\')
            Reason   = $reason
        }
    }

    $ExpandedAgents = New-Object System.Collections.Generic.List[string]
    foreach ($aArg in $Agents) {
        foreach ($seg in ($aArg -split ",")) {
            $t = $seg.ToLower().Trim()
            if ($t) { $ExpandedAgents.Add($t) | Out-Null }
        }
    }
    if ($ExpandedAgents.Count -eq 0) { $ExpandedAgents.Add("auto") | Out-Null }

    $TargetAgents = @()
    if ($ExpandedAgents -contains "all") {
        $TargetAgents = $AgentDefs
    } elseif ($ExpandedAgents -contains "auto") {
        foreach ($a in $AgentDefs) {
            if ($a.Reason) { $TargetAgents += $a }
        }
    } else {
        foreach ($a in $AgentDefs) {
            if ($ExpandedAgents -contains $a.Id) { $TargetAgents += $a }
        }
    }

    Write-Log ((Msg "探测结果（目标 {0} 个）:" "Detected targets ({0}):") -f $TargetAgents.Count)
    if ($TargetAgents.Count -eq 0) {
        Write-Log (Msg "  未自动探测到满足标志条件的已安装 Agent；仅向通用目录 ~/.agents/skills/ 部署 Skill（可用 -Agents <id> 显式指定或编辑 agents-map.json）。" "  No installed agent matched probe markers; deploying skills only to ~/.agents/skills/ (use -Agents <id> or edit agents-map.json).")
    } else {
        foreach ($a in $TargetAgents) {
            $why = if ($a.Reason) { $a.Reason } else { Msg "用户显式指定" "explicitly selected" }
            Write-Log ("  - {0} ({1}) [{2}]" -f $a.Id, $a.Name, $why)
        }
    }

    if ($DryRun) {
        $CommonSkillsDir = Join-Path $TargetHome ".agents\skills"
        Write-Log ((Msg "[预览] 将同步通用技能目录: {0}" "[PREVIEW] Common skills dir: {0}") -f $CommonSkillsDir)
        foreach ($a in $TargetAgents) {
            Write-Log ((Msg "[预览] {0} -> 规则: {1} | 技能: {2}" "[PREVIEW] {0} -> Rule: {1} | Skills: {2}") -f $a.Id, $a.RulePath, $a.SkillDir)
            if (Test-Path -LiteralPath $a.RulePath -PathType Leaf) {
                $oldTxt = Read-Utf8Safe -Path $a.RulePath
                if ($oldTxt -match $ManagedMarkerRegex) {
                    $actLbl = if ($KeepSyncManaged) { Msg "跳过（-KeepSyncManaged）" "skip (-KeepSyncManaged)" } else { Msg "拟剥离所有旧规则块并覆盖写入唯一新块" "strip legacy rule blocks and write single updated block" }
                    Write-Log ((Msg "[预览·旧规则] {0}: {1}" "[PREVIEW:legacy] {0}: {1}") -f $actLbl, $a.RulePath)
                }
            }
            foreach ($leg in (Find-LegacySiblingFiles -RulePath $a.RulePath)) {
                $why = if ($leg.ByName -and $leg.ByMarker) { Msg "旧文件名+旧标记" "legacy name+marker" } elseif ($leg.ByMarker) { Msg "旧规则标记" "legacy marker" } else { Msg "旧规则文件名" "legacy filename" }
                Write-Log ((Msg "[预览·拟清理旧规则文件] ({0}) {1}" "[PREVIEW:cleanup] ({0}) {1}") -f $why, $leg.Path)
            }
        }
        Flush-And-Exit 0
    }

    # 3. 部署全部标准 Skill 到通用目录 ~/.agents/skills 及各目标 Agent
    $SkillDirs = New-Object System.Collections.Generic.List[string]
    $CommonSkillsDir = Join-Path $TargetHome ".agents\skills"
    $SkillDirs.Add($CommonSkillsDir) | Out-Null
    foreach ($a in $TargetAgents) {
        if (-not $SkillDirs.Contains($a.SkillDir)) {
            $SkillDirs.Add($a.SkillDir) | Out-Null
        }
    }

    $SkillFolders = Get-ChildItem -LiteralPath $SkillsSrc -Directory | Sort-Object Name
    foreach ($sd in $SkillDirs) {
        if (-not (Test-Path -LiteralPath $sd)) {
            [System.IO.Directory]::CreateDirectory($sd) | Out-Null
            Add-TxAction -Kind "remove_empty_dir" -Dst $sd
        }
        foreach ($sf in $SkillFolders) {
            $dstSkill = Join-Path $sd $sf.Name
            Copy-DirClean -Src $sf.FullName -Dst $dstSkill -RecordTx
        }
        $okAll = $true
        foreach ($sf in $SkillFolders) {
            if (-not (Test-Path -LiteralPath (Join-Path (Join-Path $sd $sf.Name) "SKILL.md"))) { $okAll = $false }
        }
        if (-not $okAll) { $Script:HadFailure = $true }
        Write-Log ((Msg "[{0}] 技能集 ({1} 个): {2}" "[{0}] Skills ({1}): {2}") -f ($(if ($okAll) { Msg "已确认" "OK" } else { Msg "已失败" "FAILED" }), $SkillFolders.Count, $sd))
    }

    # 4. 清理同目录旧规则并落实目标 Agent 常驻规则（所有客户端一视同仁）
    foreach ($a in $TargetAgents) {
        # 5.1 先清理同目录下已知旧规则文件或含旧托管标记的并行规则文件
        foreach ($leg in (Find-LegacySiblingFiles -RulePath $a.RulePath)) {
            $cst = Clear-LegacyFile -Path $leg.Path -MoveIfEmptyOnly -StrictNameIsLegacy:([bool]$leg.ByName)
            if ($cst -eq "MOVED_LEGACY") {
                Write-Log ("[已清理] {0} 旧规则文件（已备份并移出加载目录）: {1}" -f $a.Name, $leg.Path)
            } elseif ($cst -eq "CLEANED_LEGACY") {
                Write-Log ("[已清理] {0} 旧规则区块（已保留个人正文）: {1}" -f $a.Name, $leg.Path)
            } elseif ($cst -eq "SKIPPED_SYNC") {
                Write-Log ("[已跳过] {0} 旧规则文件（-KeepSyncManaged）: {1}" -f $a.Name, $leg.Path)
            }
        }

        if ($a.RuleKind -eq "standalone") {
            $bakPath = ""
            if (Test-Path -LiteralPath $a.RulePath) {
                $oldTxt = Read-Utf8Safe -Path $a.RulePath
                if ($KeepSyncManaged -and ($oldTxt -match $ManagedMarkerRegex)) {
                    Write-Log ("[已跳过] {0} 硬规则（-KeepSyncManaged）: {1}" -f $a.Name, $a.RulePath)
                    continue
                }
                $bakPath = Backup-IfExists -Path $a.RulePath
            }
            Write-Utf8NoBomLf -Path $a.RulePath -Text $CoreRuleText
            if ($bakPath) { Add-TxAction -Kind "restore_file" -Dst $a.RulePath -Bak $bakPath } else { Add-TxAction -Kind "remove_new" -Dst $a.RulePath }
            $ok = Test-Path -LiteralPath $a.RulePath
            if (-not $ok) { $Script:HadFailure = $true }
            Write-Log ((Msg "[{0}] {1} 独立硬规则（完全覆盖）: {2}" "[{0}] {1} standalone rule (overwrite): {2}") -f ($(if ($ok) { Msg "已确认" "OK" } else { Msg "已失败" "FAILED" }), $a.Name, $a.RulePath))
        } else {
            $st = Upsert-RuleMarkerBlock -TargetPath $a.RulePath -CoreText $CoreRuleText
            if ($st -eq "SKIPPED_SYNC") {
                Write-Log ((Msg "[已跳过] {0} 硬规则（-KeepSyncManaged）: {1}" "[SKIPPED] {0} rule (-KeepSyncManaged): {1}") -f $a.Name, $a.RulePath)
            } else {
                $readBack = Read-Utf8Safe -Path $a.RulePath
                $ok = $readBack -match "BEGIN: engineering-habits-core"
                if (-not $ok) { $Script:HadFailure = $true }
                Write-Log ((Msg "[{0}] {1} 常驻硬规则 ({2}): {3}" "[{0}] {1} marker rule ({2}): {3}") -f ($(if ($ok) { Msg "已确认" "OK" } else { Msg "已失败" "FAILED" }), $a.Name, $st, $a.RulePath))
            }
        }
    }

    # 核心安装阶段校验通过则提交事务；否则立刻逆序回滚全部核心改动
    if ($Script:HadFailure) {
        throw (Msg "核心安装阶段存在失败项，触发整事务回滚" "Core installation reported failures; triggering full rollback")
    }
    $Script:CoreCommitted = $true

    Write-Log ""
    Write-Log ($(if ($Script:HadFailure) { Msg "=== 安装完成（存在失败项，请检查上方 [已失败] 记录） ===" "=== Installation finished with errors (see [FAILED] lines above) ===" } else { Msg "=== 安装完成 ===" "=== Installation complete ===" }))
    Rotate-Backups -Keep 4
    if (Test-Path -LiteralPath $BackupRoot) {
        Write-Log ((Msg "  - 自动备份位置：{0}（最多保留最近 4 份）" "  - Backup directory: {0} (keeps latest 4 snapshots)") -f $BackupRoot)
    }

    Flush-And-Exit $(if ($Script:HadFailure) { 1 } else { 0 })
} catch {
    if (-not $Script:CoreCommitted) {
        Invoke-TxRollback
    }
    if ($Script:RollbackFailed -and -not $Script:RollbackFailureReported) {
        $Script:RollbackFailureReported = $true
        Write-Log (Msg "[回滚失败] 存在重解析点/符号链接或备份未能自动恢复，请执行上方输出的手工恢复命令！" "[ROLLBACK FAILED] Some symlink/reparse or backup entries could not be restored; run the manual recovery command above!")
    }
    Write-Log ((Msg "[已失败] 安装中断: {0}" "[FAILED] Installation aborted: {0}") -f $_.Exception.Message)
    Flush-And-Exit $(if ($Script:RollbackFailed) { 2 } else { 1 })
}
