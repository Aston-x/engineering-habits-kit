# 中国 Agent 与常用终端命令参考

仓库地址：`https://github.com/Aston-x/engineering-habits-kit.git`

## 1. 国内拉取镜像（仅拉取用）

| 路线 | 参数 | 说明 |
| :--- | :--- | :--- |
| 官方直连 | `direct` | 默认 |
| gh-proxy.com | `gh-proxy` | 前缀 `https://gh-proxy.com/`（只拉不推） |
| ghproxy.net | `ghproxy-net` | 前缀 `https://ghproxy.net/`（只拉不推） |

若通过镜像克隆且后续需保留官方远端：

```bash
git clone https://gh-proxy.com/https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
git remote set-url origin https://github.com/Aston-x/engineering-habits-kit.git
```

## 2. 终端安装命令

Windows CMD：

```bat
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd /d engineering-habits-kit
install.bat
```

Windows PowerShell（建议显式使用 `python.exe`、`curl.exe`、`git.exe`）：

```powershell
git.exe clone https://github.com/Aston-x/engineering-habits-kit.git
Set-Location engineering-habits-kit
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Mirror gh-proxy
```

Git Bash / macOS / Linux：

```bash
git clone https://gh-proxy.com/https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
bash install.sh --mirror gh-proxy
```

常用参数示例：

```bat
install.bat -Mirror gh-proxy -Plugins agy-fast,usage-monitor
install.bat -NoElevate -Agents kimi,qoder,trae
```

```bash
bash install.sh --agents dsh,opencode --mirror ghproxy-net
```

## 3. Agent 规则与 Skill 路径适配表

安装器自动探测以下目录，存在旧文件时先备份至 `~/.ai-habits-kit/backup/<时间戳>/`；含 `ai-habits sync.py` 托管标识的文件自动跳过；合并型入口采用 `<!-- BEGIN: engineering-habits-core -->` 标记块更新（不改动 WorkBuddy `user-*-personal/MEMORY.md`）。

| Agent ID | 名称 | 探测目录 | 规则落位 | Skill 目录 |
| :--- | :--- | :--- | :--- | :--- |
| `antigravity` | Antigravity | `.gemini` | `.gemini/GEMINI.md`（标记块） | `.gemini/config/skills` |
| `claude-code` | Claude Code | `.claude` | `.claude/CLAUDE.md`（标记块） | `.claude/skills` |
| `codex` | Codex CLI | `.codex` | `.codex/AGENTS.md`（标记块） | `.codex/skills` |
| `opencode` | OpenCode | `.config/opencode` | `.config/opencode/AGENTS.md`（标记块） | `.config/opencode/skills` |
| `kimi` | Kimi Code | `.kimi-code` | `.kimi-code/AGENTS.md`（标记块） | `.kimi-code/skills` |
| `dsh` | DeepSeek Harness | `$DSH_HOME` / `.dsh` | `$DSH_HOME/AGENTS.md`（标记块） | `$DSH_HOME/skills` |
| `qoder` | Qoder CN | `.qoder-cn` | `.qoder-cn/rules/00-engineering-habits.md` | `.qoder-cn/skills` |
| `workbuddy` | WorkBuddy | `.workbuddy` | `.workbuddy/rules/00-engineering-habits.md` | `.workbuddy/skills` |
| `doubao` | 豆包电脑版 | `Doubao` | `Doubao/AGENTS.md`（标记块） | `Doubao/skills` |
| `minimax` | MiniMax Code | `.minimax` | `.minimax/AGENTS.md`（标记块） | `.minimax/skills` |
| `zcode` | ZCode | `.zcode` | `.zcode/AGENTS.md`（标记块） | `.zcode/skills` |
| `trae` | Trae / Trae CN | `.trae-cn` | `.trae-cn/rules/00-engineering-habits.md` | `.trae-cn/skills` |

全量安装还会额外同步一份 Skill 至 `~/.agents/skills/`。

## 4. 选装插件管理

- Antigravity 内在对话发送「打开插件选装管理面板」或从侧栏进入；
- 其他客户端打开离线页 [plugins-portal/index.html](../plugins-portal/index.html) 或终端执行：

```bash
python scripts/open_plugin_selector.py --cli
python scripts/open_plugin_selector.py --cli --install agy-fast usage-monitor --mirror gh-proxy
```

## 说明

由个人维护，不同平台、终端和客户端版本的兼容性无法保证，遇到问题请提 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
