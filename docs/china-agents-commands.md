# 中国 Agent 与常用终端命令参考

仓库地址：`https://github.com/Aston-x/engineering-habits-kit.git`

## 1. 国内拉取镜像（仅拉取用）

| 路线 | 参数 | 说明 |
| :--- | :--- | :--- |
| 官方直连 | `direct` | 默认 |
| gh-proxy.com | `gh-proxy` | 前缀 `https://gh-proxy.com/`（只拉不推） |
| ghproxy.net | `ghproxy-net` | 前缀 `https://ghproxy.net/`（只拉不推） |

## 2. 终端安装与预览命令

建议先预览探测命中的目标 Agent 及判定依据，再执行安装：

Windows CMD：

```bat
install.bat -DryRun
install.bat
```

Windows PowerShell（建议显式使用 `python.exe`、`curl.exe`、`git.exe`）：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -DryRun
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Mirror gh-proxy
```

Git Bash / macOS / Linux：

```bash
bash install.sh --dry-run
bash install.sh --mirror gh-proxy
```

显式指定目标 Agent 示例（Windows 默认当前用户态安装，如需管理员提权请显式传 `-Elevate` / `--elevate`）：

```bat
install.bat -Agents doubao
install.bat -Elevate -Agents doubao
install.bat -Mirror gh-proxy -Plugins agy-fast,usage-monitor
```

```bash
bash install.sh --agents codex,opencode --mirror ghproxy-net
```

## 3. Agent 探测规则（外置配置）

- 所有 Agent 探测与落位规则统一定义在仓库根目录 [agents-map.json](../agents-map.json)，可按自身环境自由增删。
- 自动探测要求至少命中一个标志文件/子目录（`probePaths`）、PATH 可执行命令（`probeCmds`）或非空配置目录（`probeNonEmptyDir`）；**单纯空目录不会判定为已安装**。
- 仅当目标确实包含 `antigravity` 时才会部署 `.gemini/config/plugins/engineering-habits-kit/`，未装 Antigravity 的环境不会创建 `.gemini/` 目录。
- 修改已有文件与覆盖已有 Skill/插件目录前先备份至 `~/.ai-habits-kit/backup/<时间戳>/`（自动轮转保留最近 4 份，校验备份非空后再写入）；若文件已含外部受控同步托管标记（含 `CORE-RULES-SYNC-BEGIN`）则自动跳过，避免覆盖。
- 目录清单 `plugins-catalog.json` 中可直装的选装插件均已锁定 `ref` 与 `commit` SHA（安装时自动校验 `HEAD`，失败自动清理残留目录；镜像拉取校验后自动还原官方 `origin`；已有仓库不盲目 `pull` 漂移）。

## 4. 选装插件管理

- Antigravity 内在对话发送「打开插件选装管理面板」或从侧栏进入；
- 其他客户端打开离线页 [plugins-portal/index.html](../plugins-portal/index.html) 或终端执行：

```bash
python scripts/open_plugin_selector.py --cli
python scripts/open_plugin_selector.py --cli --install agy-fast usage-monitor --mirror gh-proxy
```

## 说明

由个人维护，不同平台、终端和客户端版本的兼容性无法保证，遇到问题请提 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
