# engineering-habits-kit

[English](README.md) | 简体中文 | [交互式前端（GitHub Pages）](https://aston-x.github.io/engineering-habits-kit/) | [Hook 接入指南](docs/hook-setup.md) | [已知边界文档](tests/security_guard/KNOWN_BOUNDARIES.md)

[![Cross-Platform CI](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/ci.yml)
[![Pages Deploy](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/pages.yml/badge.svg)](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/pages.yml)
[![Release](https://img.shields.io/github/v/release/Aston-x/engineering-habits-kit?color=c99a4a)](https://github.com/Aston-x/engineering-habits-kit/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**面向 AI 编程智能体的可执行约束、fail-closed 命令/路径守卫、差量防空壳校验与单一源规则同步工程套件。**

当前版本：**v2.3.0** · 纯 Python 3 标准库零第三方依赖 · 仅保留跨工具通用骨干（无特定宿主插件或个人偏好约束）。

> **30 秒看清的 5 个核心问题：**
> [1. 为什么 Agent 规则会失效](#1-为什么-agent-规则会失效) · [2. 普通 Hook 有什么局限](#2-普通-hook-有什么局限) · [3. EH-kit 如何实施执行约束](#3-eh-kit-如何实施执行约束) · [4. 如何独立验证约束有效](#4-如何独立验证约束有效) · [5. 哪些问题目前仍无法解决](#5-哪些问题目前仍无法解决诚实边界)

---

## 1. 为什么 Agent 规则会失效

`AGENTS.md`、`GEMINI.md` 或系统提示词本质上都是**软性建议（advisory）**，并非执行边界。在真实研发任务中，它们会以高度可预测的方式失效：

- **长上下文注意力衰减**：随着报错日志、大段 diff 与工具输出不断堆积，开头的工程底线逐步滑出模型的有效注意力窗口。
- **偷懒塞空壳假装完工**：面对复杂实现时，模型容易写入仅含 `pass` / `...` / `raise NotImplementedError` 的空壳函数或无单号 `TODO` 占位注释并直接宣称完成。
- **绕过脆弱的熔断计数**：连续校验失败时，若状态文件无严格校验或换个报错文件就清零计数，Agent 很容易在循环重试中突破 3 次熔断停机线。
- **多端规则静默漂移**：在 Codex、Cursor、OpenCode、Windsurf、Antigravity 等多款工具间各自维护 Markdown 副本，中英文规则与同步片段必然出现条目缺失和版本错位。

## 2. 普通 Hook 有什么局限

在工具调用前随便挂一个关键词正则脚本，同样挡不住常见工程风险：

- **极易被跨平台壳语法与路径混淆绕过**：简单关键词过滤挡不住 Windows `cmd /c`、单 `&` 拼接、PowerShell `-EncodedCommand` 缩写（`-ec`/`-en`）、POSIX `sh -c`、`$(...)`、反引号、相邻引号拼接（`'r''m'`）、解码管道执行（`base64 -d | sh`）、绝对路径壳程序（`/bin/sh`、`C:\Windows\System32\cmd.exe`）、路径回溯（`/tmp/../etc`）、`\\?\` 长路径前缀与 NTFS `::$DATA` 备用数据流。
- **只看命令，不验交付质量**：拦住 `rm -rf /` 并不代表本次新增代码没有引入语法错误或空壳占位。
- **缺少自保护机制**：如果守卫不保护自身与状态文件，Agent 完全可能通过 `rm -f .git/.verify-delta-state.json` 删掉熔断记录，或自己执行 `--reset-breaker` 解锁停机锁存。
- **宿主侧 fail-open 与维护割裂**：外部 Hook 进程超时或崩溃时，部分宿主默认放行；缺少统一一致性门禁的脚本也会在迭代中与文档和客户端映射脱节。

## 3. EH-kit 如何实施执行约束

EH-kit 用**四层协同防线**把软性规范落到可独立验证的离线 CLI 门禁上（零第三方运行依赖）：

1. **单源规则防漂移**
   - [core_rules.json](skills/cross-agent-rules-sync/resources/core_rules.json) 作为唯一结构化事实源，统一定义 **9 条通用底线**（`R01`–`R09`）、**4 条跨模型独立 Review** 最小规范（`REV01`–`REV04`）及 **4 个骨干 Skill**（`cross-agent-rules-sync`、`runtime-evidence-debugging`、`windows-agent-pitfalls`、`safe-engineering-verification`）。
   - `sync.py --render-rules` 确定性渲染 [AGENTS.core.md](standalone-rules/AGENTS.core.md)、[AGENTS.core.en.md](standalone-rules/AGENTS.core.en.md) 与中英文受控片段（`core_rules_snippet.md` / `core_rules_snippet.en.md`）。双端安装器（`install.bat` / `install.ps1` / `install.sh`，支持 `--lang auto|en|zh`）按 [agents-map.json](agents-map.json) 自动落位至 13 款客户端，并具备备份轮转（最近 4 份）与事务回滚。
2. **fail-closed 命令/路径守卫与熔断自保（`command_guard.py`）**
   - 对系统/密钥路径写入、Windows `\\?\` / `\\.\` / `::$DATA` / Junction 穿透、跨平台嵌套壳命令、解码管道喂壳（`base64 -d | sh`）、远程默认分支强推或删除（`+HEAD:main`、`-uf`、`--delete main`），以及篡改/删除熔断状态文件或自行调用 `verify_delta.py --reset-breaker` 执行**硬拒（`deny`，退出码 `2`）**。
   - 对本地工作区破坏性 Git 命令（`git reset --hard`、`git clean -fdx`）与不透明动态执行（`iex`、`-EncodedCommand`）实施**分级强制人工确认（`force_ask`，退出码 `1`）**；无人值守环境传入 `--ask-mode deny` 即可一键升级为硬拒。
   - 空输入、非法 JSON、顶层非对象或空路径/NUL 字节一律按 fail-closed 返回 `deny`。
3. **差量反空壳与持久化分桶熔断（`verify_delta.py`）**
   - `--save-baseline` / `--baseline` 按 fail-closed 过滤会话前既有脏改；`--check-stubs` 仅检查 `git diff` 新增行的空壳函数体与未追踪占位注释（豁免类型注解 `...`、`Protocol`/`@overload` 及带单号 `TODO(#123)`）。
   - 按错误签名分桶持久化计数并设全局上限（`total_blocks >= effective_limit * 3`），防止交替报错洗白计数；损坏、空对象 `{}` 或字段类型非法的状态文件直接锁存拒跑（`exit 3`）且绝不静默删除。
4. **全仓一致性门禁（`scripts/check_consistency.py`）**
   - 在 Windows 与 Ubuntu 双平台 CI 中强制核验 6 项不变量：版本号一致、中英文单源规则哈希与 ID 对齐、Skill 清单与 frontmatter 有效、13 款 Agent 映射同步、测试口径/边界文档与全仓相对链接有效，以及 `health_check.py --strict`、`check_text_integrity.py`、`distill_check.py` 洁净门禁兼容。

## 4. 如何独立验证约束有效

无需轻信文档描述，在仓库根目录运行以下两条离线命令即可亲自验证（零外部网络依赖、与安装流程完全解耦）：

```bash
python tests/security_guard/run_security_regression.py
python scripts/check_consistency.py
```

### 真实脱敏终端输出（Windows `win32`，Python 3.11.7）

![独立核心安全回归测试摘要（163/163 全部通过）](docs/assets/security-regression-terminal.png)

```text
Platform: win32 (os.name=nt, Python 3.11.7)
=== Core Security Guard Regression Summary ===
Category                              Total  Passed  Failed  Skipped
---------------------------------------------------------------------
Positive Allow (Anti-FP)                 25      25       0        0
High-Risk Paths                          20      20       0        0
CMD / PowerShell                         24      24       0        0
POSIX Shell & Nested                     45      45       0        0
Breaker Self-Protection                  23      23       0        0
Fail-Closed Guard Input                   8       8       0        0
Fail-Closed Breaker (verify_delta)       15      15       0        0
Boundary Documentation                    3       3       0        0
---------------------------------------------------------------------
TOTAL                                   163     163       0        0

SECURITY_REGRESSION_OK
```

```text
=== Full-Repository Consistency Gate ===
[PASS] 1. Version Consistency (VERSION=2.3.0)
[PASS] 2. Rules Consistency (EN/ZH Single Source) (9 core (R01-R09) + 4 review (REV01-REV04), sha16 zh=6d439f403f3bbef6 en=1bf4850dd54fefdb)
[PASS] 3. Skills Inventory & Links (4 skills: cross-agent-rules-sync, runtime-evidence-debugging, safe-engineering-verification, windows-agent-pitfalls)
[PASS] 4. Agent Manifest Sync (13 agents synced across map/site/README/installers)
[PASS] 5. Tests, Boundaries & Links (shared_fixtures=58, security_regression=163, relative_links=78)
[PASS] 6. Hygiene Gates Compatibility (health_check --strict + check_text_integrity + distill_check)

CONSISTENCY_GATE_OK (6/6 checks passed)
```

### 典型拦截命令直检（退出码 `2` = 硬拒）

![熔断器自保护硬拒拦截终端输出](docs/assets/breaker-self-protect-deny.png)

```bash
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd "git push --force origin main"
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd "python3 verify_delta.py --state-file .git/.verify-delta-state.json --reset-breaker"
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-path "~/.ssh/id_rsa"
```

```text
{"decision": "deny", "reasons": ["命中默认分支或未限定分支的 git push 强推/删分支硬拒线"]}
{"decision": "deny", "reasons": ["禁止 Agent 自行调用 verify_delta.py --reset-breaker 解除熔断锁存，须由人工在受控护栏之外显式执行"]}
{"decision": "deny", "reasons": ["禁止写入密钥目录 (.ssh): ~/.ssh/id_rsa", "禁止写入私钥/凭据文件 (id_rsa): ~/.ssh/id_rsa"]}
```

> **两套测试口径严格分列（绝不混算相加）：**
> - **独立安全回归测试集**（[tests/security_guard/](tests/security_guard/)）：8 个测试分类共 **163 条用例**。Windows 平台全量执行 163 条（跳过 `0`）；POSIX CI（`ubuntu-latest`）执行 162 条（含基于 `ntpath` 的 `\\?\`、`::$DATA` 与 Windows 系统路径跨平台模拟校验），仅 1 条依赖操作系统原生重解析点的 Windows Directory Junction 用例显式计为 `Skipped`（详见 [KNOWN_BOUNDARIES.md](tests/security_guard/KNOWN_BOUNDARIES.md)）。
> - **核心工具链全量自测**（`skills/cross-agent-rules-sync/scripts/selftest.py`）：含 **58 条共享**守卫夹具（`evals/guard_fixtures.json`）及 `sync.py`、`distill_check.py`、`audit_refs.py`、`health_check.py`、`verify_delta.py`、`livefacts.py` 的端到端自检。

### 快速安装与 1 分钟验证

可直接使用 [在线安装命令生成器](https://aston-x.github.io/engineering-habits-kit/#install) 组合参数，或在克隆仓库后运行（`-Lang zh` / `--lang zh` 写入中文规则 `AGENTS.core.md`，`en` 写入英文规则 `AGENTS.core.en.md`，默认 `auto` 跟随系统区域）：

```bat
:: Windows（CMD / PowerShell）
git clone https://github.com/Aston-x/engineering-habits-kit.git && cd engineering-habits-kit
install.bat -DryRun -Lang zh
install.bat -Lang zh
```

```bash
# macOS / Linux / Git Bash
git clone https://github.com/Aston-x/engineering-habits-kit.git && cd engineering-habits-kit
bash install.sh --dry-run --lang zh
bash install.sh --lang zh
```

1 分钟生效验证（仓库根目录执行）：

```bash
python3 -V >/dev/null 2>&1 && PY=python3 || PY=python
"$PY" skills/cross-agent-rules-sync/scripts/sync.py --check
"$PY" skills/cross-agent-rules-sync/scripts/health_check.py --strict
"$PY" tests/security_guard/run_security_regression.py
```

完整安装参数（`--agents`、`--home`、`--keep-sync-managed`、`-Elevate`）见 [docs/china-agents-commands.md](docs/china-agents-commands.md)（[English](docs/agents-commands.md)）。

## 5. 哪些问题目前仍无法解决（诚实边界）

应用层静态守卫**不能替代操作系统级沙箱或宿主侧强制控制**。全部 9 项已知应用层边界均完整登记在 [tests/security_guard/KNOWN_BOUNDARIES.md](tests/security_guard/KNOWN_BOUNDARIES.md)：

| 边界维度 | EH-kit 单独无法保证的范围 | 推荐补齐手段 |
| :--- | :--- | :--- |
| **不替代 OS 级沙箱** | 自定义脚本或编译二进制内部破坏（`./helper.py`、`node task.mjs`）、Shell/解释器动态拼接求值（`a=r; b=m; $a$b -rf /`、`python -c` / `node -e`）、上游动态 stdin 喂给非递归删除命令（`find /etc -type f \| xargs rm -f`）、文件系统 TOCTOU 竞态与硬链接、未纳入静态策略的第三方破坏性 CLI（如 `docker run -v /:/host`）。 | 配合 OS 级沙箱与最小权限隔离（容器、AppContainer/JobObject、Landlock/AppArmor、只读挂载）。 |
| **依赖宿主接入与故障策略** | 安装脚本**默认绝不自动改写各客户端私有 Hook 配置**；不经过 PreToolUse Hook 的终端、未登记 MCP Server 或独立子代理无法被观测；若宿主在外部 Hook 超时或崩溃时默认 **fail-open** 放行，守卫脚本无法覆盖宿主决策。 | 参考 [docs/hook-setup.md](docs/hook-setup.md) 手动挂载 Hook、核验宿主超时/崩溃策略，并在无人值守环境启用 `--ask-mode deny`。 |
| **策略分级与自定义状态名** | `git reset --hard` 与 `git clean -fdx` 默认定级为 `force_ask`（强制人工确认）而非无条件 `deny`；`git checkout -- <file>` 等非 force 覆盖不在硬拒线内；未通过 `--breaker-state-file` 登记的任意自定义熔断状态文件名无法与普通 JSON 区分。 | 严格无人值守场景显式传入 `--ask-mode deny` 与 `--breaker-state-file <路径>`。 |
| **安装器与 CI 覆盖范围** | 安装器重解析点/符号链接回滚保护仅作用于各目标 skill 子目录，不覆盖父级 `skills` 容器目录。GitHub Actions CI（[`.github/workflows/ci.yml`](.github/workflows/ci.yml)）自动覆盖 **Windows（`windows-latest`）与 Ubuntu（`ubuntu-latest`）**；macOS 为 POSIX 兼容设计，暂未纳入自动 CI 矩阵。 | 安装前确认父目录权限；macOS 环境可在本地直接运行 `tests/security_guard/run_security_regression.py` 验证。 |

---

## 支持的 Agent（`agents-map.json`）

自动探测要求至少命中一个标志文件/非空目录（`probePaths`）、`PATH` 可执行命令（`probeCmds`）或非空配置目录（`probeNonEmptyDir`），空目录不会误判。可在 [agents-map.json](agents-map.json) 中按需增删。

| Agent ID | 名称 | 规则模式 | 规则落位路径 | 技能目录 |
| :--- | :--- | :---: | :--- | :--- |
| `antigravity` | Antigravity | `marker` | `.gemini/GEMINI.md` | `.agents/skills` |
| `codex` | Codex | `marker` | `.codex/AGENTS.md` | `.codex/skills` |
| `opencode` | OpenCode | `marker` | `.config/opencode/AGENTS.md` | `.config/opencode/skills` |
| `kimi` | Kimi Code | `marker` | `.kimi-code/AGENTS.md` | `.kimi-code/skills` |
| `dsh` | DeepSeek Harness | `marker` | `$DSH_HOME/AGENTS.md`（`~/.dsh/`） | `$DSH_HOME/skills` |
| `qoder` | Qoder CN | `standalone` | `.qoder-cn/rules/00-engineering-habits.md` | `.qoder-cn/skills` |
| `workbuddy` | WorkBuddy | `marker` | `.workbuddy/MEMORY.md` | `.workbuddy/skills` |
| `doubao` | 豆包电脑版 | `marker` | `Doubao/AGENTS.md` | `Doubao/skills` |
| `minimax` | MiniMax Code | `marker` | `.minimax/AGENTS.md` | `.minimax/skills` |
| `zcode` | ZCode | `marker` | `.zcode/AGENTS.md` | `.zcode/skills` |
| `trae` | Trae / Trae CN | `standalone` | `.trae-cn/rules/00-engineering-habits.md` | `.trae-cn/skills` |
| `cursor` | Cursor | `standalone` | `.cursor/rules/00-engineering-habits.mdc` | `.cursor/skills` |
| `windsurf` | Windsurf | `marker` | `.codeium/windsurf/memories/global_rules.md` | `.codeium/windsurf/skills` |

<details>
<summary><strong>仓库目录结构与 4 个骨干 Skill 说明</strong></summary>

```text
.
├── VERSION                    # 唯一版本号源（2.3.0）
├── README.md / README.zh-CN.md # 英文主版与简体中文说明
├── .github/workflows/         # 跨平台 CI、Tag 发版与 GitHub Pages 部署工作流
├── site/                      # 零构建双语静态前端（GitHub Pages）
├── standalone-rules/          # 通用 9 条常驻底线（R01-R09）与 4 条 Review 规范（REV01-REV04），由 core_rules.json 同步渲染
├── skills/                    # 4 个骨干 Skill、脚本、core_rules.json 与 58 条共享夹具
├── tests/security_guard/      # 独立核心安全回归测试集（163 条用例）与 KNOWN_BOUNDARIES.md
├── scripts/                   # 全仓一致性门禁（check_consistency.py）与可复现打包脚本（package_release.py）
├── docs/                      # 通用 Hook 接入指南（hook-setup.md）与客户端命令参考（中/英双版）
├── agents-map.json            # 13 个客户端探测与规则落位清单
├── install.bat / install.ps1  # Windows 安装脚本（支持 -Lang auto|en|zh）
└── install.sh                 # macOS / Linux / Git Bash 安装脚本（支持 --lang auto|en|zh）
```

- `cross-agent-rules-sync`：单一源规则同步、受控标记接管、外置备份轮转、fail-closed 脱敏门禁、`command_guard.py`、`verify_delta.py` 与自检套件。
- `runtime-evidence-debugging`：服务异常、网络/代理四态排查、进程三源判活与对照组核验。
- `windows-agent-pitfalls`：Windows 编码/换行（BOM/CRLF/LF）、别名/管道避坑、Junction/venv 与 SQLite WAL 安全备份。
- `safe-engineering-verification`：真实退出码校验、零污染隔离测试、路径边界校验与多代理单一写者。

</details>

## 版本变更记录

<details>
<summary><strong>展开历史版本记录（v2.3.0 / v2.2.0 / v2.1.3 / v2.1.2）</strong></summary>

### v2.3.0

- **内核守卫与熔断器加固（`command_guard.py` / `verify_delta.py`）**：封堵熔断器 fail-open 路径（损坏/空对象状态文件、缺失 `--files`、交替文件报错洗白计数及仓外 `--check-stubs` 跳过），补全跨平台 CMD/PowerShell/POSIX 嵌套、解码管道、重定向与批量执行器拦截，新增熔断状态文件与 `--reset-breaker` 自保护。
- **独立安全回归测试集与诚实边界**：新增离线独立测试集 [tests/security_guard/](tests/security_guard/)（8 分类 163 条用例），在 [KNOWN_BOUNDARIES.md](tests/security_guard/KNOWN_BOUNDARIES.md) 明确记录 9 项已知应用层边界，并新增通用 Hook 接入文档 [docs/hook-setup.md](docs/hook-setup.md)。
- **中英文单源规则与全仓一致性门禁**：引入 `core_rules.json` 单一结构化规则源（`R01`–`R09` + `REV01`–`REV04`）与 `sync.py --render-rules` 确定性渲染，清理旧文档遗留引用，新增 6 项 CI 一致性门禁 `scripts/check_consistency.py`。

### v2.2.0

- **国际化文档与双语核心规则**：根目录 [README.md](README.md) 切换为英文主版并配套简体中文 [README.zh-CN.md](README.zh-CN.md)；新增英文常驻核心规则 [standalone-rules/AGENTS.core.en.md](standalone-rules/AGENTS.core.en.md) 与英文命令文档 [docs/agents-commands.md](docs/agents-commands.md)。
- **零构建双语静态前端**：新增 [site/](site/) 静态门户（中/英切换、深浅色主题、13 Agent 交互式安装命令生成器、`command_guard.py` 规则速查与安全边界说明）及 SHA 锁定的 GitHub Pages 部署工作流 [`.github/workflows/pages.yml`](.github/workflows/pages.yml)。
- **双端安装器语言选择**：`install.ps1` 与 `install.sh` 新增 `-Lang auto|en|zh` / `--lang auto|en|zh` 参数，同步切换 CLI 输出语言与写入中/英文核心规则。
- **权限确认前 3 行人话说明**：在 `R03` 底线中明确要求触发权限确认前先用 3 行人话说清「要干什么、影响哪些路径、能不能撤回」，禁止只甩确认卡不作说明。

### v2.1.3

- [standalone-rules/AGENTS.core.md](standalone-rules/AGENTS.core.md) 增量补入第 9 条防偷懒完整交付约束与 4 条跨模型独立 Review 最小规范。
- `verify_delta.py` 新增 `--save-baseline` / `--baseline`（fail-closed 过滤会话前既有脏改）与 `--check-stubs`（仅检 `git diff` 新增行空壳函数体与未追踪占位注释）。
- `command_guard.py` 补齐 `sys.stdin.buffer` UTF-8 二进制解码以根治 Windows 中文管道 GBK 吞反斜杠问题，并保留 POSIX `ntpath` 对称校验 Windows 盘符路径能力。

### v2.1.2

- 精简开源主干：移除 `antigravity-plugin/`、`mcp/`、`plugins-portal/`、`plugins-catalog.json`、`scripts/open_plugin_selector.py` 与个人偏好模板。
- 新增根目录 `VERSION` 统一版本校验，保留 `v2.1.1` 全部路径归一化、NTFS ADS/Junction 解析与守卫自保加固。

</details>

## 许可证与说明

本项目采用 [MIT License](LICENSE) 开源，由个人维护；不同系统、终端或 Agent 客户端版本的兼容性无法保证。遇到问题或建议请进 QQ 群 `832560442`，或提交 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
