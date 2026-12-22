# engineering-habits-kit

自用的 AI Agent 规则体系骨干仓库，提供规则同步、核心红线注入、健康体检、脱敏模板与多终端安装脚本，方便按提交记录快速搭建自己的规则体系。

## 包含内容

- **规则体系骨干**（`skills/cross-agent-rules-sync/`）：
  - `sync.py`：参数化同步（`core_rules_snippet.md` 注入、`marker_targets` 受控区块、备份自动轮转、前置引用审计）
  - `health_check.py`：编码与换行、核心体积预算、红线哈希漂移、`SYMPTOM-INDEX.md` 锚点与死引用体检
  - `audit_refs.py` / `livefacts.py` / `distill_check.py` / `init_habits_repo.py`
  - `resources/`：精简通用骨架（`00-INDEX`、`01-纪律`、`02-硬约束`、`15-维护`、`16-蒸馏规则`、`core_rules_snippet.md`、`SYMPTOM-INDEX.md` 模板、`special-topic.example.md`）
- **常驻底线规则**（`standalone-rules/AGENTS.core.md`）：先读后写、改后回读、危险操作前守卫、最小改动、新鲜验证与 3 次失败熔断、报错先查症状索引。
- **其余 3 个通用基础 Skill**（`skills/`）：
  - `runtime-evidence-debugging`：按运行状态与命令输出排障、对照组校验
  - `windows-agent-pitfalls`：Windows 编码（BOM/CRLF/LF）、别名与文件路径常见坑，附文本检查脚本
  - `safe-engineering-verification`：修改校验、白名单边界、最小改动与临时文件清理约定
- **Antigravity 插件与安装脚本**（`install.bat` / `install.ps1` / `install.sh` + `agents-map.json`）：按标志文件/命令/非空目录严格探测已装 Agent（支持 `--dry-run` 预览，未装 Antigravity 不创建 `.gemini/`），支持 `gh-proxy.com` / `ghproxy.net` 拉取加速。

## 拉取与安装

### Windows

```bat
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
install.bat
```

国内镜像加速并额外安装开源选装插件：

```bat
install.bat -Mirror gh-proxy -Plugins agy-fast,usage-monitor
```

### macOS / Linux / Git Bash

```bash
git clone https://gh-proxy.com/https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
bash install.sh --mirror gh-proxy
```

更多参数与各 Agent 路径说明见 [docs/china-agents-commands.md](docs/china-agents-commands.md)。选装插件可在 Antigravity 面板或 [plugins-portal/index.html](plugins-portal/index.html) / `python scripts/open_plugin_selector.py --cli` 查看。

## 说明

本项目由个人维护，仅提供通用规则体系骨干，不照搬个人具体业务参数；不同系统、终端或 Agent 客户端版本的兼容性无法保证。有问题或建议请提 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
