# 客户端探测与安装命令参考

[English](agents-commands.md) | 简体中文

仓库地址：`https://github.com/Aston-x/engineering-habits-kit.git`

## 1. 终端安装与预览命令

建议先预览探测命中的目标 Agent 及判定依据，再执行安装：

Windows CMD：

```bat
install.bat -DryRun
install.bat
```

Windows PowerShell：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -DryRun
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

Git Bash / macOS / Linux：

```bash
bash install.sh --dry-run
bash install.sh
```

显式指定目标 Agent 与规则语言（`-Lang` / `--lang` 支持 `auto` / `en` / `zh`，默认按系统区域自动选择，并同时切换 CLI 输出与写入 `AGENTS.core.en.md` / `AGENTS.core.md`；Windows 默认当前用户态安装，如需管理员提权请显式传 `-Elevate` / `--elevate`）：

```bat
install.bat -Agents codex,opencode -Lang zh
```

```bash
bash install.sh --agents codex,opencode --lang zh
```

## 2. Agent 探测规则（外置配置）

- 所有 Agent 探测与落位规则统一定义在仓库根目录 [agents-map.json](../agents-map.json)，可按自身环境自由增删。
- 自动探测要求至少命中一个标志文件/子目录（`probePaths`）、PATH 可执行命令（`probeCmds`）或非空配置目录（`probeNonEmptyDir`）；**单纯空目录不会判定为已安装**。
- 修改已有文件与覆盖已有 Skill 目录前先备份至 `~/.ai-habits-kit/backup/<时间戳>/`（自动轮转保留最近 4 份）；传 `--keep-sync-managed` / `-KeepSyncManaged` 可跳过含 `CORE-RULES-SYNC-BEGIN` 托管标记的文件。

## 说明

由个人维护，不同平台、终端和客户端版本的兼容性无法保证，遇到问题请提 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
