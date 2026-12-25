# engineering-habits-kit

面向多种 AI 编程 Agent 的通用规则同步、安全守卫与基础工程技能套件。

仅保留可跨工具复用的工程骨干，不包含特定宿主插件、UI 面板或个人风格偏好。当前版本 **v2.1.2**。

## 核心内容

| 模块 | 说明 |
| :--- | :--- |
| **8 条通用底线** | 先读后写、证据结项、危险操作先授权、最小完整改动、不猜环境、三次熔断、供应链审查、子代理隔离，以及冲突取严原则（见 [standalone-rules/AGENTS.core.md](standalone-rules/AGENTS.core.md)） |
| **4 个骨干 Skill** | `cross-agent-rules-sync`（单一源规则同步与守卫）、`runtime-evidence-debugging`（运行取证排障）、`windows-agent-pitfalls`（Windows 编码/换行/进程避坑）、`safe-engineering-verification`（验证与安全边界） |
| **命令与路径守卫** | fail-closed 的 `command_guard.py`（附 43 条共享回归夹具），拦截高危删除、系统/密钥路径写入、默认分支强推、扩展长路径前缀与 NTFS 备用数据流绕过 |
| **多端同步与安装** | 探测清单外置于 [agents-map.json](agents-map.json)（仅命中真实安装标志时写入，空目录不误判）；覆盖前自动备份，默认当前用户态运行 |

## 仓库结构

```text
.
├── VERSION                    # 唯一版本号源
├── standalone-rules/          # 通用 8 条常驻底线（AGENTS.core.md）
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

## v2.1.2 变更说明

- **精简开源主干**：移除 `antigravity-plugin/`、`mcp/`、`plugins-portal/`、`plugins-catalog.json`、`scripts/open_plugin_selector.py` 与 `release/engineering-habits-kit-plugin.zip`。
- **去除个人偏好与特定宿主绑定**：移除 `preferences.example.md` 与 `include_preferences` 耦合，常驻底线收敛为 8 条通用工程规则；安装器不再针对单一宿主做插件特判。
- **单一版本源**：新增根目录 `VERSION` 文件统一版本校验，保留 `v2.1.1` 全部 `command_guard.py` 路径归一化与自保加固。

## 许可证与说明

本项目采用 [MIT License](LICENSE) 开源，由个人维护；不同系统、终端或 Agent 客户端版本的兼容性无法保证。遇到问题或建议请进 QQ 群 `832560442`，或提交 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
