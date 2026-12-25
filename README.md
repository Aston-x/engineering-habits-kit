# engineering-habits-kit

面向多种 AI 编程 Agent 的工程行为规范与安全防护工具包

它将工程纪律、操作流程和基础安全约束集中维护，再适配到不同 Agent 客户端，让不同工具在执行软件工程任务时，尽可能遵循相同的基本标准

当前版本 **v2.1.1**。

## 主要功能

- **一处改规则，多工具同步**：只维护一份简洁的规则和技能源，自动同步到本机装过的各家 AI 客户端，换工具不用重配。
- **干活有底线，少踩常见坑**：内置 11 条常用底线（先读再改、凭结果汇报、高危操作先确认、小步改动、连续失败三次停下、产物落位与临时产物必清、显式解释器与命令、冲突取严等），并附带排障取证、验证与安全边界、Windows 避坑 3 个基础技能。
- **高危命令与路径防呆**：附带 fail-closed 命令与路径安全守卫（附 43 条共享回归夹具），帮忙拦住误删系统目录、写入密钥/系统路径、强推默认分支等危险操作；脱敏门禁仅扫外发产物与压缩包。
- **好装好退，不留双份旧规则**：提供 Windows 与 macOS/Linux 安装脚本，默认先备份再扫出所有旧标记/重复块与同目录旧规则文件并完全覆盖（可加参数跳过外部 `sync.py` 托管文件），避免新旧规则并存冲突；默认当前用户态运行，只写入本机装过的工具。

### v2.1.1 安全补丁说明

- **路径边界与重解析点加固**：修复 Windows 扩展长路径前缀（`\\?\` / `\\.\`）、NTFS 备用数据流（`::$DATA`）/尾点变体以及通过目录联接点（Junction）写入尚不存在的新子目录/新文件时的路径归一化绕过，并直接拦截底层设备命名空间访问。
- **守卫自保提示**：默认已开启守卫脚本目录（及 `--disable-flag` 开关目标路径）自保禁写，如需开发调试请通过外部终端配合 `--disable-flag` 临时放行。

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

本项目采用 [MIT License](LICENSE) 开源，由个人维护；不同系统、终端或 Agent 客户端版本的兼容性无法保证。有问题或建议请联进QQ群 [832560442] ,或者提 [Issue](https://github.com/Aston-x/engineering-habits-kit/issues)。
