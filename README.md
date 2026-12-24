# engineering-habits-kit

给 AI 编程助手（Antigravity、Codex、Claude Code、OpenCode、Kimi Code、Cursor 等）用的轻量工程规则与技能套件，当前版本 **v2.0.2**。

## 主要功能

- **一处改规则，多工具同步**：只维护一份简洁的规则和技能源，自动同步到本机装过的各家 AI 客户端，换工具不用重配。
- **干活有底线，少踩常见坑**：内置 9 条常用底线（先读再改、凭结果汇报、高危操作先确认、小步改动、连续失败三次先停下等），并附带排障取证、验证与安全边界、Windows 避坑 3 个基础技能。
- **高危命令与外发防呆**：附带命令安全守卫，帮忙拦住误删系统目录、强推默认分支等危险操作；自带脱敏检查，分享或打包前先扫一遍密钥和本机路径。
- **好查错、易维护**：按报错关键词反查处理思路，自动检查规则编码、长度与失效路径；支持只升级工具脚本而保留你自己写过的规则。
- **好装好退**：提供 Windows 与 macOS/Linux 安装脚本，默认当前用户态运行，只写入本机确实装过的工具，覆盖前自动备份；也能通过内置面板或离线页按需选装常用插件。

## 拉取与安装

### Windows

```bat
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
install.bat
```

先预览会装到哪些工具，或走国内镜像加装选装插件：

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

更多参数与各客户端说明见 [docs/china-agents-commands.md](docs/china-agents-commands.md)。选装插件可在 Antigravity 面板、[plugins-portal/index.html](plugins-portal/index.html) 或运行 `python scripts/open_plugin_selector.py --cli` 查看。

## 许可证与说明

本项目采用 [MIT License](LICENSE) 开源，由个人维护；不同系统、终端或 Agent 客户端版本的兼容性无法保证。有问题或建议请提 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
