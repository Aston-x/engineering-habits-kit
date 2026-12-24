# engineering-habits-kit

自用的 AI Agent 规则体系骨干仓库（当前版本 **v2.0.2**），提供精简预算规则骨架、单一源同步与平滑接管、命令硬门禁守卫、三次熔断停止转人工、fail-closed 脱敏门禁、双平台引用审计与多终端安装脚本。

## v2.0.2 包含内容

- **规则体系骨干**（`skills/cross-agent-rules-sync/`）：
  - **精简预算骨架**（`resources/`）：`core_rules_snippet.md`（≤35 行）、`preferences.example.md`（偏好与底线解耦）、`rules/00-INDEX.md`（≤10 行路由）、模块 `A–D`（单模块 ≤80 行）、`topic.example.md`、`SYMPTOM-INDEX.md`、`HANDOFF.template.md`、`evals/E1-E5-rubric.md`、`archive/incidents/`。
  - **8 个工具脚本**（`scripts/`）：
    - `sync.py`：单一标记 + `adopt_markers` 平滑接管 + `foreign_markers` 跨体系互斥、`--canary` 金丝雀、毫秒级外置 `backup_root` 轮转与新建回滚、自动生成 `INDEX-DIGEST.md` 与 `ENV-TOOLS.txt`
    - `command_guard.py`：跨宿主运行时命令硬门禁守卫（覆盖 `run_command` 与 MCP 命令通道，三级判定 `allow` / `force_ask` / `deny`）
    - `health_check.py`：UTF-8 无 BOM + LF、35/10/80 行预算（含偏好合并预算）、红线 SHA-256 与派生生成物漂移、真实 Markdown 标题锚点校验
    - `distill_check.py`：fail-closed 三态脱敏门禁（`CLEAN=0` / `FINDINGS=1` / `INCOMPLETE=2`），覆盖私钥/二进制容器、GitBash/WSL 路径、大小写不敏感敏感词、`.zip` 产物成员扫描与 `--git-commits` 历史扫描
    - `audit_refs.py`：Windows（含正斜杠）/ `%ENV%` 通用展开 / POSIX / 仓库内相对路径审计（防截断、缺目标返回 `2`）
    - `verify_delta.py`：独立增量校验器（覆盖未跟踪新文件与空仓，按文件指纹桶追踪连续失败，达 3 次即锁存 `exit 3` 停止重试并转入人工判断）
    - `livefacts.py`：跨平台活事实采集（自动读取 `ProxyServer` 识别假在线，非 Windows 显式 `UNSUPPORTED`）
    - `selftest.py`：隔离临时目录全量回归自检（stdlib，净增量为 0）；`init_habits_repo.py` 支持 `--upgrade-scripts` 仅升级脚本不覆盖定制规则
- **常驻底线规则**（`standalone-rules/AGENTS.core.md`）：9 条核心工程底线 + 4 个骨干 Skill 路由，默认不绑定个人风格偏好。
- **其余 3 个通用基础 Skill**（`skills/`）：
  - `runtime-evidence-debugging`：按运行状态与命令输出排障、四态查网络与对照组核验
  - `windows-agent-pitfalls`：Windows 编码（BOM/CRLF/LF）、别名/管道、提权/桌面与文件系统常见坑
  - `safe-engineering-verification`：真实退出码校验、隔离测试、白名单边界、清理三层校验与多代理单一写者
- **安装器与选装插件面板**（`install.bat` / `install.ps1` / `install.sh` + `mcp/server.mjs` + `plugins-catalog.json` + `agents-map.json`）：
  - 仓库严格保持单一源：不在 `antigravity-plugin/engineering-habits-kit/` 提交重复的 `skills/`、`mcp/server.mjs`、`plugins-catalog.json`、`agents-map.json` 副本，由安装器与打包脚本从根目录唯一源组装；
  - 覆写已有 Skill/插件目录前先备份并校验非空，复制失败自动回滚，自动轮转保留最近 4 份；
  - 选装 Git 插件与 `npx` 配置均锁定显式版本与 commit SHA，克隆后校验 `HEAD`（失败自动清理残留目录，镜像拉取校验后自动还原官方 `origin`）；
  - 仅在命中 Antigravity 时创建 `.gemini/config/plugins/`；`install.sh` 仅在 Windows Git Bash 下附加 `http.sslBackend=openssl`。

## 拉取与安装

### Windows

```bat
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
install.bat
```

预览探测结果或国内镜像拉取选装插件：

```bat
install.bat -DryRun
install.bat -Mirror gh-proxy -Plugins agy-fast,usage-monitor
```

### macOS / Linux / Git Bash

```bash
git clone https://gh-proxy.com/https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
bash install.sh --mirror gh-proxy
```

更多参数与各 Agent 路径说明见 [docs/china-agents-commands.md](docs/china-agents-commands.md)。选装插件可在 Antigravity 面板或 [plugins-portal/index.html](plugins-portal/index.html) / `python scripts/open_plugin_selector.py --cli` 查看。

## 许可证与说明

本项目采用 [MIT License](LICENSE) 开源，由个人维护；不同系统、终端或 Agent 客户端版本的兼容性无法保证。有问题或建议请提 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
