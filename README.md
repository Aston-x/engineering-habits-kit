# engineering-habits-kit

面向多种 AI 编程 Agent 的工程规则、技能与安全守卫套件。

将常驻工程底线、排障与验证技能以及命令/路径安全守卫集中在单一源维护，按客户端配置同步到本机已安装的多种 Agent 工具，避免多端规则重复或漂移。当前版本 **v2.1.1**。

## 核心内容

| 模块 | 说明 |
| :--- | :--- |
| **11 条常驻底线** | 涵盖先读后写、证据结项、高危操作先授权、最小完整改动、不猜环境、三次熔断、供应链双审查、子代理隔离、触发路由、产物落位与必清、显式解释器与命令，以及冲突取严原则（见 [standalone-rules/AGENTS.core.md](standalone-rules/AGENTS.core.md)） |
| **4 个骨干 Skill** | `cross-agent-rules-sync`（规则同步与守卫）、`runtime-evidence-debugging`（运行取证排障）、`windows-agent-pitfalls`（Windows 编码/换行/进程避坑）、`safe-engineering-verification`（验证与安全边界） |
| **命令与路径守卫** | fail-closed 的 `command_guard.py`（附 43 条共享回归夹具），拦截高危删除、系统/密钥路径写入、默认分支强推等操作；脱敏门禁仅扫描外发产物与压缩包 |
| **多端同步与安装** | 探测清单外置于 [agents-map.json](agents-map.json)（预设 14 个常见客户端，仅命中安装标志时写入，空目录不误判）；覆盖前自动备份，默认当前用户态运行，可跳过外部托管文件 |

## 仓库结构

```text
.
├── standalone-rules/          # 核心常驻底线（AGENTS.core.md）
├── skills/                    # 4 个骨干 Skill 及脚本/参考资料/回归夹具
├── antigravity-plugin/        # Antigravity 插件骨架（安装或打包时从根目录组装）
├── scripts/                   # 选装插件 CLI 与发版打包脚本
├── plugins-portal/            # 离线选装插件页（静态 HTML）
├── docs/                      # 参数与客户端命令参考
├── agents-map.json            # 客户端探测与规则落位清单
├── plugins-catalog.json       # 选装插件清单（锁定 ref 与 commit SHA）
├── install.bat / install.ps1  # Windows 安装脚本
└── install.sh                 # macOS / Linux / Git Bash 安装脚本
```

## 快速安装

### Windows

```bat
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
install.bat
```

常用参数（先预览命中目标，或通过国内镜像加装选装插件）：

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

更多参数、备份与接管说明见 [docs/china-agents-commands.md](docs/china-agents-commands.md)。选装插件也可通过 [plugins-portal/index.html](plugins-portal/index.html) 或运行 `python scripts/open_plugin_selector.py --cli` 查看。

## v2.1.1 安全补丁说明

- **路径边界与重解析点加固**：修复 Windows 扩展长路径前缀（`\\?\` / `\\.\`）、NTFS 备用数据流（`::$DATA`）/ 尾点变体，以及通过目录联接点（Junction）写入尚不存在的新子目录/新文件时的路径归一化绕过，并直接拦截底层设备命名空间访问。
- **守卫自保提示**：默认开启守卫脚本目录（及 `--disable-flag` 开关目标路径）自保禁写；如需开发调试，请在外部终端配合 `--disable-flag` 临时放行。

## 许可证与说明

本项目采用 [MIT License](LICENSE) 开源，由个人维护；不同系统、终端或 Agent 客户端版本的兼容性无法保证。遇到问题或建议请进 QQ 群 `832560442`，或提交 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
