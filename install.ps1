<#
.SYNOPSIS
    工程纪律与排障技能套件 —— Windows 自动静默安装器
.DESCRIPTION
    读取根目录 agents-map.json，仅按真实标志文件、可执行命令或非空配置目录探测目标 Agent，
    默认采用静默模式并先自动备份再写入通用常驻规则与全部 Skill。未检测到 Antigravity 时不会创建 .gemini 目录。
#>
[CmdletBinding()]
param(
    [switch]$Interactive,
    [switch]$NoElevate,
    [switch]$DryRun,
    [string]$LogFile = "",
    [ValidateSet("direct", "gh-proxy", "ghproxy-net")]
    [string]$Mirror = "direct",
    [string[]]$Plugins = @(),
    [string[]]$Agents = @("auto"),
    [string]$HomeOverride = "",
    [switch]$OpenPortal,
    [switch]$Help
)

$ErrorActionPreference = "Stop"
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

if ($Help) {
    Write-Output @"
工程纪律与排障技能套件 —— Windows 安装器用法：
  .\install.bat [参数]            自动提权并静默安装（推荐入口）
  .\install.ps1 [参数]            直接通过 PowerShell 安装

常用参数：
  -DryRun                               仅预览探测结果与拟写入路径，不修改任何文件
  -Mirror direct|gh-proxy|ghproxy-net   拉取选装插件使用的路线（默认 direct）
  -Plugins agy-fast,usage-monitor       额外安装指定的开源选装插件
  -Agents auto|all|antigravity,doubao   指定目标 Agent（默认 auto，规则见 agents-map.json）
  -Interactive                          进入交互挑选模式
  -OpenPortal                           安装后打开离线跟随系统主题的选装插件页
  -HomeOverride <路径>                  覆盖默认目标用户主目录
  -NoElevate                            跳过自动提权，以当前用户态安装
"@
    exit 0
}

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$TargetHome = if ($HomeOverride) { $HomeOverride } else { $env:USERPROFILE }
$Timestamp = (Get-Date).ToString("yyyyMMdd-HHmmss")
$BackupRoot = Join-Path $TargetHome ".ai-habits-kit\backup\$Timestamp"
$Script:Logs = New-Object System.Collections.Generic.List[string]
$ManagedMarkerRegex = "CORE-RULES-SYNC-BEGIN|managed-by-sync|由 sync\.py 生成|由 sync\.py 维护"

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

function Backup-IfExists {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return }
    [System.IO.Directory]::CreateDirectory($BackupRoot) | Out-Null
    $safeName = ($Path -replace '[:\\/]+', '_').Trim('_')
    $dst = Join-Path $BackupRoot $safeName
    [System.IO.File]::Copy($Path, $dst, $true)
}

function Copy-DirClean {
    param([string]$Src, [string]$Dst)
    if (Test-Path -LiteralPath $Dst) {
        Get-ChildItem -LiteralPath $Dst -Force -Recurse | Sort-Object { $_.FullName.Length } -Descending | ForEach-Object {
            if ($_.PSIsContainer) {
                [System.IO.Directory]::Delete($_.FullName, $false)
            } else {
                [System.IO.File]::Delete($_.FullName)
            }
        }
        [System.IO.Directory]::Delete($Dst, $false)
    }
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
}

function Upsert-RuleMarkerBlock {
    param([string]$TargetPath, [string]$CoreText)
    $beginTag = "<!-- BEGIN: engineering-habits-core -->"
    $endTag = "<!-- END: engineering-habits-core -->"
    $block = "$beginTag`n$($CoreText.Trim())`n$endTag`n"

    if (Test-Path -LiteralPath $TargetPath) {
        $existing = Read-Utf8Safe -Path $TargetPath
        if ($existing -match $ManagedMarkerRegex) {
            return "SKIPPED_SYNC"
        }
        Backup-IfExists -Path $TargetPath
        $norm = $existing -replace "`r`n", "`n"
        $pattern = [regex]::Escape($beginTag) + "[\s\S]*?" + [regex]::Escape($endTag) + "\n?"
        if ($norm -match $pattern) {
            $updated = [regex]::Replace($norm, $pattern, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) $block })
        } else {
            $sep = if ($norm.Trim().Length -gt 0) { $norm.TrimEnd() + "`n`n" } else { "" }
            $updated = $sep + $block
        }
        Write-Utf8NoBomLf -Path $TargetPath -Text $updated
        return "UPDATED"
    } else {
        Write-Utf8NoBomLf -Path $TargetPath -Text $block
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

function Test-IsAdmin {
    try {
        $id = [Security.Principal.WindowsIdentity]::GetCurrent()
        $p = New-Object Security.Principal.WindowsPrincipal($id)
        return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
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
$AgentsMap = Read-Utf8Safe -Path $AgentsMapPath | ConvertFrom-Json
$CoreRuleText = Read-Utf8Safe -Path $CoreRulePath
$IsAdmin = Test-IsAdmin

Write-Log "=== 工程纪律与排障技能套件安装报告 ==="
Write-Log ("模式: {0} | 权限: {1} | 目标主目录: {2}" -f ($(if ($DryRun) { "DryRun 只读预览" } else { "执行安装" }), $(if ($IsAdmin) { "管理员提权模式" } else { "当前用户模式" }), $TargetHome))

# 2. 按 agents-map.json 严格探测（不再仅凭空目录判定，不保底写入 .gemini）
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
    }
    if ($ShouldInstallAntigravityPlugin) {
        Write-Log ("[预览] 将部署 Antigravity 本体插件: {0}" -f (Join-Path $TargetHome ".gemini\config\plugins\engineering-habits-kit"))
    } else {
        Write-Log "[预览] 未命中 Antigravity，跳过创建 .gemini\config\plugins\ 目录"
    }
    if ($LogFile) {
        $Script:Logs.Add("[DONE]") | Out-Null
        Write-Utf8NoBomLf -Path $LogFile -Text ($Script:Logs -join "`n")
    }
    exit 0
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
    foreach ($sf in $SkillFolders) {
        $dstSkill = Join-Path $sd $sf.Name
        Copy-DirClean -Src $sf.FullName -Dst $dstSkill
    }
    $okAll = $true
    foreach ($sf in $SkillFolders) {
        if (-not (Test-Path -LiteralPath (Join-Path (Join-Path $sd $sf.Name) "SKILL.md"))) { $okAll = $false }
    }
    Write-Log ("[{0}] 技能集 ({1} 个): {2}" -f ($(if ($okAll) { "已确认" } else { "已失败" }), $SkillFolders.Count, $sd))
}

# 4. 仅在目标包含 Antigravity 时部署本体插件，避免污染无 Antigravity 的机器
if ($ShouldInstallAntigravityPlugin) {
    $PluginDst = Join-Path $TargetHome ".gemini\config\plugins\engineering-habits-kit"
    Copy-DirClean -Src $PluginSrc -Dst $PluginDst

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

    $VerifyPluginOk = (Test-Path -LiteralPath (Join-Path $PluginDst "plugin.json")) -and (Test-Path -LiteralPath (Join-Path $PluginDst "assets\plugins-panel.html"))
    Write-Log ("[{0}] 本体必装插件: {1} (Node={2})" -f ($(if ($VerifyPluginOk) { "已确认" } else { "已失败" }), $PluginDst, $(if ($NodeBin) { $NodeBin } else { "未检测到Node.js，弹窗需安装Node20+" })))
} else {
    Write-Log "[已跳过] 未命中 Antigravity，跳过部署 .gemini\config\plugins\engineering-habits-kit"
}

# 5. 落实目标 Agent 常驻规则（检测到受控托管标记则跳过）
foreach ($a in $TargetAgents) {
    if ($a.RuleKind -eq "standalone") {
        if (Test-Path -LiteralPath $a.RulePath) {
            $oldTxt = Read-Utf8Safe -Path $a.RulePath
            if ($oldTxt -match $ManagedMarkerRegex) {
                Write-Log ("[已跳过] {0} 硬规则（检测到外部同步托管标记）: {1}" -f $a.Name, $a.RulePath)
                continue
            }
            Backup-IfExists -Path $a.RulePath
        }
        Write-Utf8NoBomLf -Path $a.RulePath -Text $CoreRuleText
        $ok = Test-Path -LiteralPath $a.RulePath
        Write-Log ("[{0}] {1} 独立硬规则: {2}" -f ($(if ($ok) { "已确认" } else { "已失败" }), $a.Name, $a.RulePath))
    } else {
        $st = Upsert-RuleMarkerBlock -TargetPath $a.RulePath -CoreText $CoreRuleText
        if ($st -eq "SKIPPED_SYNC") {
            Write-Log ("[已跳过] {0} 硬规则（检测到外部同步托管标记）: {1}" -f $a.Name, $a.RulePath)
        } else {
            $readBack = Read-Utf8Safe -Path $a.RulePath
            $ok = $readBack -match "BEGIN: engineering-habits-core"
            Write-Log ("[{0}] {1} 常驻硬规则 ({2}): {3}" -f ($(if ($ok) { "已确认" } else { "已失败" }), $a.Name, $st, $a.RulePath))
        }
    }
}

# 6. 交互挑选或命令行指定的选装插件安装（仅在存在 Antigravity 或显式指定时执行）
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
    $mirrorPrefix = ""
    foreach ($m in $Catalog.mirrors) {
        if ($m.id -eq $Mirror) { $mirrorPrefix = $m.prefix }
    }
    $pluginsBase = Join-Path $TargetHome ".gemini\config\plugins"
    foreach ($cid in ($ChosenIds | Select-Object -Unique)) {
        $spec = $Catalog.optionalPlugins | Where-Object { $_.id -eq $cid } | Select-Object -First 1
        if (-not $spec -or $spec.installKind -ne "git-plugin") {
            Write-Log ("[已跳过] {0}: 非可自动 Git 拉取的选装项（请在插件选装页面查看引导）" -f $cid)
            continue
        }
        $dstOpt = Join-Path $pluginsBase $spec.pluginDirName
        $cloneUrl = $mirrorPrefix + $spec.repoUrl
        try {
            if (Test-Path -LiteralPath (Join-Path $dstOpt ".git")) {
                & git.exe -C $dstOpt pull --ff-only | Out-Null
            } elseif (-not (Test-Path -LiteralPath $dstOpt)) {
                & git.exe -c http.sslBackend=openssl -c http.version=HTTP/1.1 clone --filter=blob:none --single-branch $cloneUrl $dstOpt | Out-Null
            }
            $okOpt = Test-Path -LiteralPath $dstOpt
            Write-Log ("[{0}] 选装插件 {1}: {2}" -f ($(if ($okOpt) { "已确认" } else { "已失败" }), $cid, $dstOpt))
        } catch {
            Write-Log ("[已失败] 选装插件 {0}: {1}" -f $cid, $_.Exception.Message)
        }
    }
}

# 7. 收尾提示后续选装面板入口
Write-Log ""
Write-Log "=== 安装完成 ==="
if ($ShouldInstallAntigravityPlugin) {
    Write-Log "  1) Antigravity 内置面板：打开右侧栏 '+' -> '插件选装'，或在对话输入「打开插件选装管理面板」"
}
Write-Log ("  - 通用离线选装页：{0}" -f (Join-Path $RepoRoot "plugins-portal\index.html"))
Write-Log "  - 终端命令行选装：python scripts\open_plugin_selector.py --cli"
if (Test-Path -LiteralPath $BackupRoot) {
    Write-Log ("  - 自动备份位置：{0}" -f $BackupRoot)
}

if ($OpenPortal) {
    $portal = Join-Path $RepoRoot "plugins-portal\index.html"
    if (Test-Path -LiteralPath $portal) {
        Start-Process -FilePath $portal
    }
}

if ($LogFile) {
    $Script:Logs.Add("[DONE]") | Out-Null
    Write-Utf8NoBomLf -Path $LogFile -Text ($Script:Logs -join "`n")
}
exit 0
