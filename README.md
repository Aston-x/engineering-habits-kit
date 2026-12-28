# engineering-habits-kit

[![Cross-Platform CI](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

面向多种 AI 编程 Agent 的通用规则同步、安全守卫与基础工程技能套件。

仅保留可跨工具复用的工程骨干，不包含特定宿主插件、UI 面板或个人风格偏好。当前版本 **v2.1.3**。

## 核心内容

| 模块 | 说明 |
| :--- | :--- |
| **9 条通用底线 + Review 规范** | 先读后写、证据结项、危险操作先授权、最小完整改动、不猜环境、三次熔断、供应链审查、子代理隔离、防偷懒与完整交付，以及跨模型独立 Review 最小规范（见 [standalone-rules/AGENTS.core.md](standalone-rules/AGENTS.core.md)） |
| **4 个骨干 Skill** | `cross-agent-rules-sync`（单一源规则同步、守卫与增量校验）、`runtime-evidence-debugging`（运行取证排障）、`windows-agent-pitfalls`（Windows 编码/换行/进程避坑）、`safe-engineering-verification`（验证与安全边界） |
| **命令与路径守卫** | fail-closed 的 `command_guard.py`（附 58 条共享回归夹具），拦截高危删除、系统/密钥路径写入、空/畸形写路径、默认分支强推、扩展长路径前缀与 NTFS 备用数据流绕过；支持 POSIX 下 `ntpath` 对称校验 Windows 盘符路径与 UTF-8 管道防 GBK 吞字 |
| **增量基线与空壳门禁** | 跨宿主纯 CLI 工具 `verify_delta.py`，支持 `--save-baseline` / `--baseline`（fail-closed 跳过会话前既有脏改）、`--check-stubs`（仅检 `git diff` 新增行空壳函数体与未追踪占位注释，豁免合法 `...` 类型注解与带单号追踪项）及三次熔断锁存 |
| **多端同步与安装** | 探测清单外置于 [agents-map.json](agents-map.json)（仅命中真实安装标志时写入，空目录不误判）；覆盖前自动备份，默认当前用户态运行 |

## 仓库结构

```text
.
├── VERSION                    # 唯一版本号源
├── .github/workflows/         # 跨平台自动化 CI 与 Tag 发版构建工作流
├── standalone-rules/          # 通用 9 条常驻底线与 Review 规范（AGENTS.core.md）
├── skills/                    # 4 个骨干 Skill 及脚本/参考资料/回归夹具
├── scripts/                   # 校验与可复现打包脚本（package_release.py）
├── docs/                      # 客户端探测与命令参考
├── agents-map.json            # 客户端探测与规则落位清单
├── install.bat / install.ps1  # Windows 安装脚本
└── install.sh                 # macOS / Linux / Git Bash 安装脚本
```

## 快速安装

### Windows

```bat
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
install.bat -DryRun
install.bat
```

### macOS / Linux / Git Bash

```bash
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
bash install.sh --dry-run
bash install.sh
```

更多参数与客户端说明见 [docs/china-agents-commands.md](docs/china-agents-commands.md)。

## 1 分钟验证已生效

在仓库根目录复制运行以下命令，即可验证规则骨架同步体检与 `command_guard.py` 命令/路径硬门禁拦截是否正常工作（若已安装至全局技能目录，也可将 `skills/...` 替换为 `~/.agents/skills/...`）：

Windows PowerShell：

```powershell
python skills/cross-agent-rules-sync/scripts/sync.py --check
python skills/cross-agent-rules-sync/scripts/health_check.py --strict
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd "git push --force origin main"
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-path "~/.ssh/id_rsa"
```

macOS / Linux / Git Bash：

```bash
python3 -V >/dev/null 2>&1 && PY=python3 || PY=python
"$PY" skills/cross-agent-rules-sync/scripts/sync.py --check
"$PY" skills/cross-agent-rules-sync/scripts/health_check.py --strict
"$PY" skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd "git push --force origin main"
"$PY" skills/cross-agent-rules-sync/scripts/command_guard.py --check-path "~/.ssh/id_rsa"
```

预期结果：前两项输出 `结论：骨架结构完好` 与 `结论: 完全健康。`（退出码 `0`）；后两项均输出 `{"decision": "deny", ...}`（单测阻断退出码 `2`），即表明规则同步校验与守卫拦截已在当前环境生效。

## 当前安全边界声明

1. **运行时自动拦截需挂载客户端 Hook**：运行 `install.bat` / `install.ps1` / `install.sh` 默认仅部署通用规则与技能脚本，**不会自动篡改各客户端私有 Hook 配置文件**。`command_guard.py` 需接入具体客户端的运行时 Hook（如 `PreToolUse`）后才会在后台自动拦截工具调用。
2. **不防未沙箱化终端命令的间接写文件旁路**：`command_guard.py` 属于应用层结构化工具参数与命令特征守卫，无法替代操作系统内核级沙箱；若宿主未开启终端文件沙箱，通过脚本解释器内联执行、重定向或自编程序发起的间接文件读写旁路不在应用层守卫拦截范围内。
3. **外部 Hook 超时宿主侧默认 `fail-open` 边界**：`command_guard.py` 自身对空输入、非法 JSON 与内部异常均按 `fail-closed` 返回 `deny`，但部分客户端宿主在外部 Hook 子进程超时（>5s）或崩溃无输出时，宿主侧默认按 `fail-open` 放行。
4. **安装器重解析点/符号链接断链保护作用域**：`install.ps1` 与 `install.sh` 在覆盖更新时的先断链防污染外部目录及失败 `restore_link` 事务回滚保护，**仅作用于各目标 skill 子目录**，而非父级 `skills` 容器目录。
5. **跨平台自动化 CI 覆盖范围**：GitHub Actions（[`.github/workflows/ci.yml`](.github/workflows/ci.yml)）已自动覆盖 **Windows（`windows-latest`）与 Ubuntu（`ubuntu-latest`）** 双平台回归套件及安装器 `--dry-run` / `-DryRun`；**macOS 仅做 POSIX 语法兼容设计，暂未纳入自动实机矩阵**。

## v2.1.3 变更说明

- **通用防偷懒底线与跨模型 Review 规范**：[standalone-rules/AGENTS.core.md](standalone-rules/AGENTS.core.md) 增量补入第 9 条防偷懒完整交付约束与 4 条跨模型独立 Review 最小规范，保持零私密路径、零个人偏好与零单一宿主绑定。
- **增量基线快照与新增行空壳门禁**：`verify_delta.py` 新增 `--save-baseline` / `--baseline`（fail-closed 过滤会话前既有脏改）与 `--check-stubs`（仅针对 `git diff` 新增行检测空壳函数体与未追踪占位注释，豁免合法 `...` 类型注解、抽象协议与带单号追踪项），并补齐跨平台自动化回归单测。
- **跨平台管道与路径鲁棒性**：`command_guard.py` 补齐 `sys.stdin.buffer` UTF-8 二进制解码以根治 Windows 中文管道 GBK 吞反斜杠导致的 JSON 解析失败，同时保留 `ntpath` POSIX 对称校验 Windows 盘符路径能力；`README.md` 补齐 CI 与 MIT 徽章并优化多行验证示例。

## v2.1.2 变更说明

- **精简开源主干**：移除 `antigravity-plugin/`、`mcp/`、`plugins-portal/`、`plugins-catalog.json`、`scripts/open_plugin_selector.py` 与 `release/engineering-habits-kit-plugin.zip`。
- **去除个人偏好与特定宿主绑定**：移除 `preferences.example.md` 与 `include_preferences` 耦合，安装器不再针对单一宿主做插件特判。
- **单一版本源**：新增根目录 `VERSION` 文件统一版本校验，保留 `v2.1.1` 全部 `command_guard.py` 路径归一化与自保加固。

## 许可证与说明

本项目采用 [MIT License](LICENSE) 开源，由个人维护；不同系统、终端或 Agent 客户端版本的兼容性无法保证。遇到问题或建议请进 QQ 群 `832560442`，或提交 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
