# engineering-habits-kit

自用的 AI Agent 工程纪律规则、Skill 集与多终端安装脚本打包仓库，供有需要的朋友直接拉取使用。

## 包含内容

- **常驻基础规则**（`standalone-rules/AGENTS.core.md`）：先读后写、改后回读、危险操作前守卫清单、最小改动、新鲜验证与 3 次失败熔断、去套话输出、报错先查症状索引。
- **7 个按需 Skill**（`skills/`）：
  - `frontend-design-rules`：前端场景风格路由、去模板化、动效/对比度、图表与信息图设计、单文件 HTML 工具规则
  - `video-image-craft`：生图五段式/JSON 结构化与放大选型、代码化动效视频矢量转场、AI 视频镜头词序与音乐 MV 流程骨架
  - `prompt-optimization-rules`：用户 prompt 润色、system prompt 结构、Agent 文档分层、静态配置安全审查、A/B 对比与营销文案改稿
  - `runtime-evidence-debugging`：按运行状态与命令输出排查报错、网络和进程问题，附高频症状速查表
  - `windows-agent-pitfalls`：Windows 编码（BOM/CRLF/LF）、命令行别名、文件路径与进程常见坑处理，附文本检查脚本
  - `safe-engineering-verification`：修改校验、危险操作守卫、最小改动、白名单边界检查与临时文件清理约定
  - `cross-agent-rules-sync`：多 AI 工具共享单一规则目录、核心红线块注入与症状索引的同步脚本模板（按需使用）
- **Antigravity 插件**（`antigravity-plugin/engineering-habits-kit`）：随安装脚本默认部署，包含上述规则、全部 7 个 Skill 及选装插件管理面板。
- **安装脚本**（`install.bat` / `install.ps1` / `install.sh`）：写入基础规则与全部 Skill，适配主流国内外 AI Agent 配置路径，支持 `gh-proxy.com` / `ghproxy.net` 拉取加速；其余第三方插件可后续选装。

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

安装完成后，可在 Antigravity 中呼出选装插件面板，或通过 [plugins-portal/index.html](plugins-portal/index.html) / `python scripts/open_plugin_selector.py --cli` 查看和安装其他选装插件。更多参数与各 Agent 路径说明见 [docs/china-agents-commands.md](docs/china-agents-commands.md)。

## 说明

本项目由个人维护，不同系统、终端或 Agent 客户端版本之间的兼容性无法保证。使用遇到问题或有建议，欢迎提交 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
