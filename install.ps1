<#
.SYNOPSIS
    工程纪律与排障技能套件 —— Windows 自动安装器
.DESCRIPTION
    读取根目录 agents-map.json，仅按真实标志文件、可执行命令或非空配置目录探测目标 Agent，
    默认先备份再写入通用常驻规则与全部 Skill。未检测到 Antigravity 时不会创建 .gemini 目录。
    兼容单横线 PowerShell 参数（-DryRun）与双横线参数（--dry-run）。
#>
[CmdletBinding()]
param(
    [switch]$Interactive,
    [switch]$Elevate,
    [switch]$NoElevate,
    [switch]$DryRun,
    [string]$LogFile = "",
    [string]$Mirror = "direct",
    [string[]]$Plugins = @(),
    [string[]]$Agents = @("auto"),
    [string]$HomeOverride = "",
    [switch]$KeepSyncManaged,
    [switch]$OpenPortal,
    [switch]$Help,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$RawExtraArgs = @()
)

$ErrorActionPreference = "Stop"
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

# 兼容通过 install.bat 原样透传的双横线 GNU 风格参数（如 --dry-run / --plugins a,b）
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
            "--interactive" { $Interactive = $true; $i++; continue }
            "--open-portal" { $OpenPortal = $true; $i++; continue }
            "--keep-sync-managed" { $KeepSyncManaged = $true; $i++; continue }
            "--mirror" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --mirror 缺少取值（direct|gh-proxy|ghproxy-net）" }
                $Mirror = [string]$RawExtraArgs[$i + 1]; $i += 2; continue
            }
            "--plugins" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --plugins 缺少取值" }
                $Plugins += [string]$RawExtraArgs[$i + 1]; $i += 2; continue
            }
            "--agents" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --agents 缺少取值" }
                $Agents = @([string]$RawExtraArgs[$i + 1]); $i += 2; continue
            }
            "--home" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --home 缺少取值" }
                $HomeOverride = [string]$RawExtraArgs[$i + 1]; $i += 2; continue
            }
            "--log-file" {
                if ($i + 1 -ge $RawExtraArgs.Count) { throw "参数 --log-file 缺少取值" }
                $LogFile = [string]$RawExtraArgs[$i + 1]; $i += 2; continue
            }
            default {
                throw "无法识别的参数: $tok（使用 -Help 或 --help 查看用法）"
            }
        }
    }
}

if ($Help) {
    Write-Output @"
工程纪律与排障技能套件 —— Windows 安装器用法：
  .\install.bat [参数]            推荐入口（自动处理代码页与参数透传，默认当前用户态安装）
  .\install.ps1 [参数]            直接通过 PowerShell 安装

常用参数（兼容 --xxx 与 -Xxx）：
  -DryRun / --dry-run                       仅预览探测结果与拟写入路径，不修改文件且不提权
  -Mirror / --mirror direct|gh-proxy|ghproxy-net
  -Plugins / --plugins agy-fast,usage-monitor
  -Agents / --agents auto|all|antigravity,doubao
  -Interactive / --interactive              进入交互挑选模式（仅 Antigravity 命中时）
  -OpenPortal / --open-portal               安装后打开离线选装插件页
  -HomeOverride / --home <路径>             覆盖默认目标用户主目录
  -KeepSyncManaged / --keep-sync-managed    保留外部 sync.py 托管块不覆盖（默认扫出所有旧规则并完全覆盖）
  -Elevate / --elevate                      显式请求管理员提权安装（默认当前用户态安装）
  -NoElevate / --no-elevate                 显式禁用提权，保持当前用户态安装（兼容旧参数）
"@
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
    $elevArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Quote-Arg $MyInvocation.MyCommand.Path), "-LogFile", (Quote-Arg $tempLog), "-Mirror", (Quote-Arg $Mirror), "-HomeOverride", (Quote-Arg $effectiveHome))
    if ($Interactive) { $elevArgs += "-Interactive" }
    if ($OpenPortal) { $elevArgs += "-OpenPortal" }
    if ($Agents -and $Agents.Count -gt 0) { $elevArgs += @("-Agents", (Quote-Arg ($Agents -join ","))) }
    if ($Plugins -and $Plugins.Count -gt 0) { $elevArgs += @("-Plugins", (Quote-Arg ($Plugins -join ","))) }

    $pwshCmd = Get-Command pwsh.exe -ErrorAction SilentlyContinue
    $elevExe = if ($pwshCmd -and $pwshCmd.Source) { $pwshCmd.Source } else { "powershell.exe" }
    Write-Output "[提示] 正在尝试提权安装（取消 UAC 或受策略限制将自动降级为当前用户级安装）..."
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
        Write-Output "[提示] 自动提权未通过或被环境策略拒绝，降级为当前用户级安装..."
    }
}

$TargetHome = if ($HomeOverride) { $HomeOverride } else { $env:USERPROFILE }
$Timestamp = (Get-Date).ToString("yyyyMMdd-HHmmss-fff") + "_$PID"
$BackupRoot = Join-Path $TargetHome ".ai-habits-kit\backup\$Timestamp"
$Script:Logs = New-Object System.Collections.Generic.List[string]
$Script:HadFailure = $false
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
    param([string]$Kind, [string]$Dst, [string]$Bak = "")
    $Script:TxActions.Add(@{ Kind = $Kind; Dst = $Dst; Bak = $Bak }) | Out-Null
}

function Invoke-TxRollback {
    if ($Script:TxActions.Count -eq 0) { return }
    Write-Log ("[事务回滚] 核心安装未完成，正在逆序回滚 {0} 项改动..." -f $Script:TxActions.Count)
    for ($i = $Script:TxActions.Count - 1; $i -ge 0; $i--) {
        $act = $Script:TxActions[$i]
        try {
            if ($act.Kind -eq "restore_dir") {
                if (Test-Path -LiteralPath $act.Dst) { Remove-TreeNoFollow -Path $act.Dst }
                if ($act.Bak -and (Test-Path -LiteralPath $act.Bak)) {
                    $parent = Split-Path -Parent $act.Dst
                    if (-not [string]::IsNullOrEmpty($parent)) { [System.IO.Directory]::CreateDirectory($parent) | Out-Null }
                    Move-Item -LiteralPath $act.Bak -Destination $act.Dst
                }
            } elseif ($act.Kind -eq "restore_file") {
                if ($act.Bak -and (Test-Path -LiteralPath $act.Bak)) {
                    $parent = Split-Path -Parent $act.Dst
                    if (-not [string]::IsNullOrEmpty($parent)) { [System.IO.Directory]::CreateDirectory($parent) | Out-Null }
                    [System.IO.File]::Copy($act.Bak, $act.Dst, $true)
                }
            } elseif ($act.Kind -eq "remove_new") {
                if (Test-Path -LiteralPath $act.Dst) { Remove-TreeNoFollow -Path $act.Dst }
            } elseif ($act.Kind -eq "remove_empty_dir") {
                if (Test-Path -LiteralPath $act.Dst -PathType Container) {
                    $anyLeft = Get-ChildItem -LiteralPath $act.Dst -Force -ErrorAction SilentlyContinue | Select-Object -First 1
                    if (-not $anyLeft) { [System.IO.Directory]::Delete($act.Dst, $false) }
                }
            }
        } catch {
            Write-Log ("[回滚警告] 还原失败 {0}: {1}" -f $act.Dst, $_.Exception.Message)
        }
    }
    $Script:TxActions.Clear()
}

function Test-ValidPluginDir {
    param([string]$Dir)
    if (-not (Test-Path -LiteralPath $Dir -PathType Container)) { return $false }
    $manifest = Join-Path $Dir "plugin.json"
    if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) { return $false }
    try {
        $obj = Read-Utf8Safe -Path $manifest | ConvertFrom-Json
        return ($null -ne $obj -and $obj.PSObject.Properties.Name -contains "name" -and -not [string]::IsNullOrWhiteSpace([string]$obj.name))
    } catch {
        return $false
    }
}

function Remove-TreeNoFollow {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return }
    $item = Get-Item -LiteralPath $Path -Force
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
    $backedUpPath = ""
    $existedAsDir = $false
    $backedUpFile = ""
    if (Test-Path -LiteralPath $Dst) {
        $item = Get-Item -LiteralPath $Dst -Force
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            Remove-TreeNoFollow -Path $Dst
        } elseif ($item.PSIsContainer) {
            $existedAsDir = $true
            $srcHasFiles = $null -ne (Get-ChildItem -LiteralPath $Dst -Force -ErrorAction SilentlyContinue | Select-Object -First 1)
            $dirBakBase = Join-Path $BackupRoot "dirs"
            [System.IO.Directory]::CreateDirectory($dirBakBase) | Out-Null
            $safeName = ($Dst -replace '[:\\/]+', '_').Trim('_')
            $backedUpPath = Join-Path $dirBakBase $safeName
            if (Test-Path -LiteralPath $backedUpPath) {
                $backedUpPath = $backedUpPath + "_" + [Guid]::NewGuid().ToString("N").Substring(0, 6)
            }
            Move-Item -LiteralPath $Dst -Destination $backedUpPath
            if ($srcHasFiles) {
                $bakHasFiles = $null -ne (Get-ChildItem -LiteralPath $backedUpPath -Force -ErrorAction SilentlyContinue | Select-Object -First 1)
                if (-not $bakHasFiles) {
                    throw "备份目录校验为空，拒绝覆盖: $Dst -> $backedUpPath"
                }
            }
        } else {
            $backedUpFile = Backup-IfExists -Path $Dst
            Remove-TreeNoFollow -Path $Dst
        }
    }
    try {
        [System.IO.Directory]::CreateDirectory($Dst) | Out-Null
        Get-ChildItem -LiteralPath $Src -Recurse -Force | ForEach-Object {
            if ($_.Name -eq "__pycache__" -or $_.Extension -eq ".pyc" -or $_.Name -eq ".DS_Store") { return }
            $rel = $_.FullName.Substring($Src.Length).TrimStart('\', '/')
            if ([string]::IsNullOrEmpty($rel)) { return }
            if ($rel -match '(^|[\\/])__pycache__([\\/]|$)') { return }
            $target = Join-Path $Dst $rel
            if ($_.PSIsContainer) {
                [System.IO.Directory]::CreateDirectory($target) | Out-Null
            } else {
                $parent = Split-Path -Parent $target
                [System.IO.Directory]::CreateDirectory($parent) | Out-Null
                [System.IO.File]::Copy($_.FullName, $target, $true)
            }
        }
        if ($RecordTx) {
            if ($existedAsDir -and $backedUpPath) {
                Add-TxAction -Kind "restore_dir" -Dst $Dst -Bak $backedUpPath
            } elseif ($backedUpFile) {
                Add-TxAction -Kind "restore_file" -Dst $Dst -Bak $backedUpFile
            } else {
                Add-TxAction -Kind "remove_new" -Dst $Dst
            }
        }
    } catch {
        if ($backedUpPath -and (Test-Path -LiteralPath $backedUpPath)) {
            try {
                if (Test-Path -LiteralPath $Dst) { Remove-TreeNoFollow -Path $Dst }
                Move-Item -LiteralPath $backedUpPath -Destination $Dst
                Write-Log ("[已回滚] 覆盖失败，已从备份自动恢复原目录: {0}" -f $Dst)
            } catch {
                Write-Log ("[提示] 覆盖失败且自动回滚失败，原目录已保留在备份: {0}" -f $backedUpPath)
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
            return "标志路径: $full"
        }
    }
    if (-not $HomeOverride) {
        foreach ($cmdName in @($Def.probeCmds)) {
            if (-not $cmdName) { continue }
            $found = Get-Command $cmdName -ErrorAction SilentlyContinue
            if ($found -and $found.Source) {
                return "命令: $($found.Source)"
            }
        }
    }
    if ($Def.probeNonEmptyDir) {
        $nd = Join-Path $BaseDir ($Def.probeNonEmptyDir -replace '/', '\')
        if (Test-Path -LiteralPath $nd -PathType Container) {
            $firstItem = Get-ChildItem -LiteralPath $nd -Force -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($firstItem) {
                return "非空目录: $nd"
            }
        }
    }
    return ""
}

try {
    # 1. 读源资产与通用 Agent 映射清单
    $CatalogPath = Join-Path $RepoRoot "plugins-catalog.json"
    $AgentsMapPath = Join-Path $RepoRoot "agents-map.json"
    $CoreRulePath = Join-Path $RepoRoot "standalone-rules\AGENTS.core.md"
    $PluginSrc = Join-Path $RepoRoot "antigravity-plugin\engineering-habits-kit"
    $SkillsSrc = Join-Path $RepoRoot "skills"

    if (-not (Test-Path -LiteralPath $CatalogPath)) { throw "缺少 plugins-catalog.json" }
    if (-not (Test-Path -LiteralPath $AgentsMapPath)) { throw "缺少 agents-map.json" }
    if (-not (Test-Path -LiteralPath $CoreRulePath)) { throw "缺少 standalone-rules\AGENTS.core.md" }

    $Catalog = Read-Utf8Safe -Path $CatalogPath | ConvertFrom-Json
    $ValidMirrors = @($Catalog.mirrors | ForEach-Object { [string]$_.id })
    if ($ValidMirrors -notcontains $Mirror) {
        throw ("不支持的 Mirror 值: {0}（可选: {1}）" -f $Mirror, ($ValidMirrors -join "|"))
    }
    $AgentsMap = Read-Utf8Safe -Path $AgentsMapPath | ConvertFrom-Json
    $CoreRuleText = Read-Utf8Safe -Path $CoreRulePath

    Write-Log ("=== 工程纪律与排障技能套件安装报告 (v{0}) ===" -f $Catalog.version)
    Write-Log ("模式: {0} | 权限: {1} | 目标主目录: {2}" -f ($(if ($DryRun) { "DryRun 只读预览" } else { "执行安装" }), $(if ($IsAdmin) { "管理员提权模式" } else { "当前用户模式" }), $TargetHome))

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

    Write-Log ("探测结果（目标 {0} 个）:" -f $TargetAgents.Count)
    if ($TargetAgents.Count -eq 0) {
        Write-Log "  未自动探测到满足标志条件的已安装 Agent；仅向通用目录 ~/.agents/skills/ 部署 Skill（可用 -Agents <id> 显式指定或编辑 agents-map.json）。"
    } else {
        foreach ($a in $TargetAgents) {
            $why = if ($a.Reason) { $a.Reason } else { "用户显式指定" }
            Write-Log ("  - {0} ({1}) [{2}]" -f $a.Id, $a.Name, $why)
        }
    }

    $ShouldInstallAntigravityPlugin = @($TargetAgents | Where-Object { $_.Id -eq "antigravity" }).Count -gt 0

    if ($DryRun) {
        $CommonSkillsDir = Join-Path $TargetHome ".agents\skills"
        Write-Log ("[预览] 将同步通用技能目录: {0}" -f $CommonSkillsDir)
        foreach ($a in $TargetAgents) {
            Write-Log ("[预览] {0} -> 规则: {1} | 技能: {2}" -f $a.Id, $a.RulePath, $a.SkillDir)
            if (Test-Path -LiteralPath $a.RulePath -PathType Leaf) {
                $oldTxt = Read-Utf8Safe -Path $a.RulePath
                if ($oldTxt -match $ManagedMarkerRegex) {
                    $actLbl = if ($KeepSyncManaged) { "跳过（-KeepSyncManaged）" } elseif ($a.Id -eq "antigravity" -and $ShouldInstallAntigravityPlugin) { "拟剥离旧规则避免与插件双重注入" } else { "拟剥离所有旧规则块并覆盖写入唯一新块" }
                    Write-Log ("[预览·旧规则] {0}: {1}" -f $actLbl, $a.RulePath)
                }
            }
            foreach ($leg in (Find-LegacySiblingFiles -RulePath $a.RulePath)) {
                $why = if ($leg.ByName -and $leg.ByMarker) { "旧文件名+旧标记" } elseif ($leg.ByMarker) { "旧规则标记" } else { "旧规则文件名" }
                Write-Log ("[预览·拟清理旧规则文件] ({0}) {1}" -f $why, $leg.Path)
            }
        }
        if ($ShouldInstallAntigravityPlugin) {
            Write-Log ("[预览] 将部署 Antigravity 本体插件: {0}" -f (Join-Path $TargetHome ".gemini\config\plugins\engineering-habits-kit"))
        } else {
            Write-Log "[预览] 未命中 Antigravity，跳过创建 .gemini\config\plugins\ 目录"
        }
        if ($Plugins -and $Plugins.Count -gt 0) {
            Write-Log ("[预览] 选装插件参数: {0}（镜像: {1}）" -f (($Plugins -join ",")), $Mirror)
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
        Write-Log ("[{0}] 技能集 ({1} 个): {2}" -f ($(if ($okAll) { "已确认" } else { "已失败" }), $SkillFolders.Count, $sd))
    }

    # 4. 仅在目标包含 Antigravity 时部署本体插件（从单一源实时组装）
    if ($ShouldInstallAntigravityPlugin) {
        $PluginDst = Join-Path $TargetHome ".gemini\config\plugins\engineering-habits-kit"
        Copy-DirClean -Src $PluginSrc -Dst $PluginDst -RecordTx
        Copy-DirClean -Src $SkillsSrc -Dst (Join-Path $PluginDst "skills")
        [System.IO.Directory]::CreateDirectory((Join-Path $PluginDst "mcp")) | Out-Null
        [System.IO.File]::Copy((Join-Path $RepoRoot "mcp\server.mjs"), (Join-Path $PluginDst "mcp\server.mjs"), $true)
        [System.IO.Directory]::CreateDirectory((Join-Path $PluginDst "assets")) | Out-Null
        [System.IO.File]::Copy($CatalogPath, (Join-Path $PluginDst "assets\plugins-catalog.json"), $true)
        [System.IO.File]::Copy($AgentsMapPath, (Join-Path $PluginDst "assets\agents-map.json"), $true)

        $NodeBin = Resolve-NodePath
        $McpCfgPath = Join-Path $PluginDst "mcp_config.json"
        if ($NodeBin) {
            $mcpObj = @{
                mcpServers = @{
                    panel = @{
                        command = $NodeBin
                        args = @('${PLUGIN_ROOT}/mcp/server.mjs')
                    }
                }
            }
            $mcpJson = $mcpObj | ConvertTo-Json -Depth 5
            Write-Utf8NoBomLf -Path $McpCfgPath -Text ($mcpJson + "`n")
        }

        $VerifyPluginOk = (Test-ValidPluginDir -Dir $PluginDst) `
            -and (Test-Path -LiteralPath (Join-Path $PluginDst "mcp\server.mjs")) `
            -and (Test-Path -LiteralPath (Join-Path $PluginDst "assets\plugins-catalog.json")) `
            -and (Test-Path -LiteralPath (Join-Path $PluginDst "assets\agents-map.json")) `
            -and (Test-Path -LiteralPath (Join-Path $PluginDst "assets\plugins-panel.html")) `
            -and (Test-Path -LiteralPath (Join-Path $PluginDst "skills\cross-agent-rules-sync\SKILL.md"))
        if (-not $VerifyPluginOk) { $Script:HadFailure = $true }
        Write-Log ("[{0}] 本体必装插件: {1} (Node={2})" -f ($(if ($VerifyPluginOk) { "已确认" } else { "已失败" }), $PluginDst, $(if ($NodeBin) { $NodeBin } else { "未检测到Node.js，弹窗需安装Node20+" })))
    } else {
        Write-Log "[已跳过] 未命中 Antigravity，跳过部署 .gemini\config\plugins\engineering-habits-kit"
    }

    # 5. 清理同目录旧规则并落实目标 Agent 常驻规则（默认扫出所有旧规则并完全覆盖，消除双份冲突）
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

        # 5.2 Antigravity 已通过本体插件 rules/AGENTS.md 注入常驻底线；若全局 GEMINI.md 存在旧规则，必须剥离避免双份并存
        if ($a.Id -eq "antigravity" -and $ShouldInstallAntigravityPlugin) {
            if (-not (Test-Path -LiteralPath $a.RulePath)) {
                Write-Log ("[已跳过] Antigravity 全局 GEMINI.md（已由本体插件 rules/AGENTS.md 注入常驻底线，避免双重占用上下文）: {0}" -f $a.RulePath)
            } else {
                $gst = Clear-LegacyFile -Path $a.RulePath -MoveIfEmptyOnly
                if ($gst -eq "MOVED_LEGACY") {
                    Write-Log ("[已清理] Antigravity 全局旧 GEMINI.md（已备份并移出，统一改用插件 rules/AGENTS.md）: {0}" -f $a.RulePath)
                } elseif ($gst -eq "CLEANED_LEGACY") {
                    Write-Log ("[已清理] Antigravity 全局 GEMINI.md 旧规则区块（已保留个人内容，避免与插件双重注入）: {0}" -f $a.RulePath)
                } elseif ($gst -eq "SKIPPED_SYNC") {
                    Write-Log ("[已跳过] Antigravity 全局 GEMINI.md（-KeepSyncManaged）: {0}" -f $a.RulePath)
                } else {
                    Write-Log ("[已跳过] Antigravity 全局 GEMINI.md（未含旧规则标记，保持个人文件不动）: {0}" -f $a.RulePath)
                }
            }
            continue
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
            Write-Log ("[{0}] {1} 独立硬规则（完全覆盖）: {2}" -f ($(if ($ok) { "已确认" } else { "已失败" }), $a.Name, $a.RulePath))
        } else {
            $st = Upsert-RuleMarkerBlock -TargetPath $a.RulePath -CoreText $CoreRuleText
            if ($st -eq "SKIPPED_SYNC") {
                Write-Log ("[已跳过] {0} 硬规则（-KeepSyncManaged）: {1}" -f $a.Name, $a.RulePath)
            } else {
                $readBack = Read-Utf8Safe -Path $a.RulePath
                $ok = $readBack -match "BEGIN: engineering-habits-core"
                if (-not $ok) { $Script:HadFailure = $true }
                Write-Log ("[{0}] {1} 常驻硬规则 ({2}): {3}" -f ($(if ($ok) { "已确认" } else { "已失败" }), $a.Name, $st, $a.RulePath))
            }
        }
    }

    # 核心安装阶段校验通过则提交事务；否则立刻逆序回滚全部核心改动
    if ($Script:HadFailure) {
        throw "核心安装阶段存在失败项，触发整事务回滚"
    }
    $Script:CoreCommitted = $true

    # 6. 交互挑选或命令行指定的选装插件安装（仅在命中 Antigravity 时写入 .gemini）
    $ChosenIds = New-Object System.Collections.Generic.List[string]
    foreach ($pidArg in $Plugins) {
        foreach ($seg in ($pidArg -split ",")) {
            $t = $seg.Trim()
            if ($t) { $ChosenIds.Add($t) | Out-Null }
        }
    }

    if ($Interactive -and $ShouldInstallAntigravityPlugin) {
        Write-Log ""
        Write-Log "=== 可选装插件交互选择 ==="
        $gitOpts = @($Catalog.optionalPlugins | Where-Object { $_.installKind -eq "git-plugin" })
        for ($i = 0; $i -lt $gitOpts.Count; $i++) {
            Write-Output ("  [{0}] {1} - {2}" -f ($i + 1), $gitOpts[$i].id, $gitOpts[$i].name)
        }
        $ans = Read-Host "输入要额外安装的编号（逗号分隔，直接回车跳过）"
        if ($ans) {
            foreach ($part in ($ans -split ",")) {
                $idx = 0
                if ([int]::TryParse($part.Trim(), [ref]$idx) -and $idx -ge 1 -and $idx -le $gitOpts.Count) {
                    $ChosenIds.Add($gitOpts[$idx - 1].id) | Out-Null
                }
            }
        }
    }

    if ($ChosenIds.Count -gt 0) {
        if (-not $ShouldInstallAntigravityPlugin) {
            Write-Log "[已跳过] 未命中 Antigravity，跳过向 .gemini\config\plugins\ 安装选装插件（可用 -Agents antigravity 显式启用）"
        } else {
            $mirrorPrefix = ""
            foreach ($m in $Catalog.mirrors) {
                if ($m.id -eq $Mirror) { $mirrorPrefix = $m.prefix }
            }
            $pluginsBase = Join-Path $TargetHome ".gemini\config\plugins"
            [System.IO.Directory]::CreateDirectory($pluginsBase) | Out-Null
            foreach ($cid in ($ChosenIds | Select-Object -Unique)) {
                $spec = $Catalog.optionalPlugins | Where-Object { $_.id -eq $cid } | Select-Object -First 1
                if (-not $spec -or $spec.installKind -ne "git-plugin") {
                    Write-Log ("[已跳过] {0}: 非可自动 Git 拉取的选装项（请在插件选装页面查看引导）" -f $cid)
                    continue
                }
                $dstOpt = Join-Path $pluginsBase $spec.pluginDirName
                $cloneUrl = $mirrorPrefix + $spec.repoUrl
                $pinnedRef = if ($spec.PSObject.Properties.Name -contains "ref" -and $spec.ref) { [string]$spec.ref } else { "" }
                $pinnedCommit = if ($spec.PSObject.Properties.Name -contains "commit" -and $spec.commit -match '^[0-9a-fA-F]{40}$') { ([string]$spec.commit).ToLowerInvariant() } else { "" }
                if (Test-Path -LiteralPath (Join-Path $dstOpt ".git")) {
                    if ($pinnedCommit) {
                        $curShaOut = & git.exe -C $dstOpt rev-parse HEAD 2>&1
                        $curSha = if ($LASTEXITCODE -eq 0) { (($curShaOut -join "").Trim()).ToLowerInvariant() } else { "" }
                        if ($curSha -eq $pinnedCommit) {
                            Write-Log ("[已确认] 选装插件 {0} 已安装且匹配锁定版本 ({1}): {2}" -f $cid, ($(if ($pinnedRef) { $pinnedRef } else { $pinnedCommit.Substring(0, 8) })), $dstOpt)
                        } else {
                            Write-Log ("[已确认] 选装插件 {0} 已存在仓库（当前 {1}，目录清单锁定 {2}，保持本地不动）: {3}" -f $cid, ($(if ($curSha) { $curSha.Substring(0, 8) } else { "未知" })), $pinnedCommit.Substring(0, 8), $dstOpt)
                        }
                    } else {
                        $outGit = & git.exe -C $dstOpt pull --ff-only 2>&1
                        if ($LASTEXITCODE -eq 0) {
                            Write-Log ("[已确认] 选装插件 {0} 已更新: {1}" -f $cid, $dstOpt)
                        } else {
                            $Script:HadFailure = $true
                            Write-Log ("[已失败] 选装插件 {0} 更新失败 (rc={1}): {2}" -f $cid, $LASTEXITCODE, (($outGit -join " ").Trim()))
                        }
                    }
                } elseif (Test-Path -LiteralPath $dstOpt) {
                    if (Test-ValidPluginDir -Dir $dstOpt) {
                        Write-Log ("[已跳过] 选装插件 {0}: 目标已存在且含合法 plugin.json（保持不动）: {1}" -f $cid, $dstOpt)
                    } else {
                        $Script:HadFailure = $true
                        Write-Log ("[已失败] 选装插件 {0}: 目标目录已存在但既非 Git 仓库也不含合法 plugin.json，请先清理后再装: {1}" -f $cid, $dstOpt)
                    }
                } else {
                    if ($pinnedRef) {
                        $outGit = & git.exe -c http.sslBackend=openssl -c http.version=HTTP/1.1 clone --branch $pinnedRef --depth 1 $cloneUrl $dstOpt 2>&1
                    } else {
                        $outGit = & git.exe -c http.sslBackend=openssl -c http.version=HTTP/1.1 clone --filter=blob:none --single-branch $cloneUrl $dstOpt 2>&1
                    }
                    if ($LASTEXITCODE -ne 0 -or -not (Test-ValidPluginDir -Dir $dstOpt)) {
                        Remove-TreeNoFollow -Path $dstOpt
                        $Script:HadFailure = $true
                        Write-Log ("[已失败] 选装插件 {0} 拉取失败并已清理残留目录 (rc={1}): {2}" -f $cid, $LASTEXITCODE, (($outGit -join " ").Trim()))
                    } elseif ($pinnedCommit) {
                        $curShaOut = & git.exe -C $dstOpt rev-parse HEAD 2>&1
                        $curSha = if ($LASTEXITCODE -eq 0) { (($curShaOut -join "").Trim()).ToLowerInvariant() } else { "" }
                        if ($curSha -ne $pinnedCommit) {
                            Remove-TreeNoFollow -Path $dstOpt
                            $Script:HadFailure = $true
                            Write-Log ("[已失败] 选装插件 {0} 提交 SHA 校验不一致（期望 {1}，实得 {2}），已清理残留目录" -f $cid, $pinnedCommit.Substring(0, 8), ($(if ($curSha) { $curSha.Substring(0, 8) } else { "空" })))
                        } else {
                            if ($mirrorPrefix) { & git.exe -C $dstOpt remote set-url origin $spec.repoUrl 2>&1 | Out-Null }
                            Write-Log ("[已确认] 选装插件 {0} 已安装并校验通过 ({1}): {2}" -f $cid, ($(if ($pinnedRef) { $pinnedRef } else { $curSha.Substring(0, 8) })), $dstOpt)
                        }
                    } else {
                        if ($mirrorPrefix) { & git.exe -C $dstOpt remote set-url origin $spec.repoUrl 2>&1 | Out-Null }
                        Write-Log ("[已确认] 选装插件 {0} 已安装: {1}" -f $cid, $dstOpt)
                    }
                }
            }
        }
    }

    # 7. 收尾提示后续选装面板入口
    Write-Log ""
    Write-Log ($(if ($Script:HadFailure) { "=== 安装完成（存在失败项，请检查上方 [已失败] 记录） ===" } else { "=== 安装完成 ===" }))
    if ($ShouldInstallAntigravityPlugin) {
        Write-Log "  1) Antigravity 内置面板：打开右侧栏 '+' -> '插件选装'，或在对话输入「打开插件选装管理面板」"
    }
    Write-Log ("  - 通用离线选装页：{0}" -f (Join-Path $RepoRoot "plugins-portal\index.html"))
    Write-Log "  - 终端命令行选装：python scripts\open_plugin_selector.py --cli"
    Rotate-Backups -Keep 4
    if (Test-Path -LiteralPath $BackupRoot) {
        Write-Log ("  - 自动备份位置：{0}（最多保留最近 4 份）" -f $BackupRoot)
    }

    if ($OpenPortal) {
        $portal = Join-Path $RepoRoot "plugins-portal\index.html"
        if (Test-Path -LiteralPath $portal) {
            Start-Process -FilePath $portal
        }
    }

    Flush-And-Exit $(if ($Script:HadFailure) { 1 } else { 0 })
} catch {
    if (-not $Script:CoreCommitted) {
        Invoke-TxRollback
    }
    Write-Log ("[已失败] 安装中断: {0}" -f $_.Exception.Message)
    Flush-And-Exit 1
}
