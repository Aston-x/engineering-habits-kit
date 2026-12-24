# 被动症状索引

> 与 `rules/00-INDEX.md`（主动按任务路由）互补。按「看到的报错原文或异常现象」反向定位根因与处理模块，不拼入 `ENV-TOOLS.txt`。

## 使用方式

1. 遇到报错原文、编码乱码、代理异常或反直觉现象时，先检索本表关键词。
2. 命中后按「位置」打开对应文档与标题锚点读取完整判据，勿只凭一行摘要动手。
3. 位置列格式：`<文件名>#<真实标题锚点>`（`health_check.py` 会核验文件与 Markdown 标题是否真实存在）。

## 症状速查表

| 信号（可搜索的原样关键词） | 一句话根因 | 位置 | 快速处置 |
| :--- | :--- | :--- | :--- |
| `missing the terminator` / 无日志 | PowerShell 5.1 按本地代码页读无 BOM 中文 `.ps1` | `C-windows-pitfalls.md#encoding-and-scripts` | 纯 ASCII 或 UTF-8 带 BOM + CRLF |
| `curl` 下载 0 字节 | PowerShell 下 `curl` 为 `Invoke-WebRequest` 别名 | `C-windows-pitfalls.md#shell-and-aliases` | 显式调用 `curl.exe` |
| `No module named`（已装却找不到） | 解释器选错（PATH 占位或迁移后 venv 失效） | `C-windows-pitfalls.md#shell-and-aliases` | 使用目标解释器全路径并核对 `pyvenv.cfg` |
| `curl` 200 但浏览器打不开 | curl 与浏览器差 Cookie、QUIC、DoH 与扩展 | `A-runtime-debugging.md#network-layering` | 无痕窗口排查并索要浏览器报错原文 |
| 进程活着但无界面 | 可能自旋阻塞或起在隐藏桌面 | `A-runtime-debugging.md#process-liveness` | 三源判活（PID 命令行/端口/窗口枚举） |
| 更新失败却误报已确认 | 外部进程未检查退出码，仅凭目录存在判定 | `B-verification-safety.md#verification-gates` | 检查真实退出码并保留 stderr 原文 |
| `startswith` 放行相似前缀目录 | 字符串前缀比对缺少分隔符边界 | `B-verification-safety.md#security-boundaries` | 改用 `commonpath` / `is_relative_to` + 表驱动测试 |
| 扫描空目录却返回干净退出码 0 | 门禁缺少 `INCOMPLETE` 三态 | `D-governance-distill.md#distill-gate` | 空扫/缺失/异常一律返回非零 `INCOMPLETE` |
| `Select-Object` / `-Skip` 打印空白 | PowerShell 管道格式化输出整段丢失 | `C-windows-pitfalls.md#shell-and-aliases` | 改用 `ForEach-Object` 拼串或数组下标切片 |
| `wmic` 不识别 | 新版 Windows 11 已移除该命令 | `C-windows-pitfalls.md#shell-and-aliases` | 改用 `Get-CimInstance Win32_Process` |
| `ParserError` / `ScriptBlock`（内联 `python -c`） | PowerShell 解析器误吞引号与花括号 | `C-windows-pitfalls.md#shell-and-aliases` | 超 3 行或含 `{}`/`:` 一律写 `.py` 文件执行 |
| `UnicodeEncodeError: 'gbk'` / 特殊符号崩在末行 | 控制台/重定向日志使用 GBK 遇中文标点或符号 | `C-windows-pitfalls.md#encoding-and-scripts` | 启动即 `reconfigure(encoding="utf-8", errors="replace")` |
| `SCRIPT ERROR` / `.cmd` 吞 `!` 或乱码 | `.cmd` 含非 ASCII 或开了延迟展开 | `C-windows-pitfalls.md#encoding-and-scripts` | `.cmd` 纯 ASCII + CRLF，禁 `EnableDelayedExpansion` |
| `re.sub` 吃掉首字母 / 路径 `\0` 变 NUL 字节 | 替换串转义或 Python 八进制转义 | `C-windows-pitfalls.md#encoding-and-scripts` | 用 `str.replace` / lambda 与 `r` 前缀，批改走字节校验 |
| `bad interpreter`（`bash^M`）/ `100644` | `.sh` 写成 CRLF 或 Git 索引丢失可执行位 | `C-windows-pitfalls.md#encoding-and-scripts` | `.sh` 强制纯 LF，Git 索引设 `100755` |
| `uv trampoline failed` / 解释器迁址 venv 全坏 | venv 基座仍指向旧路径或失效 junction | `C-windows-pitfalls.md#fs-venv-sqlite` | 核对并同步更新 `pyvenv.cfg` 基座路径 |
| `0x80070002` / 双击图片视频打不开 | 误删 `Packages` 下的运行空目录 | `C-windows-pitfalls.md#fs-venv-sqlite` | 严禁删 AppX 空目录，按包重新注册修复 |
| 杀父进程后 GPU 仍占 / 残留子进程 | Windows 不自动清理进程树 | `C-windows-pitfalls.md#processes-and-desktop` | 重启前按命令行查清并清理残留子进程 |
| 提权任务退出码 `0` 但日志空/未生效 | 提权子进程未等完成或未实际批准 | `A-runtime-debugging.md#process-liveness` | 脚本把前后状态写入日志并回读核实 |
| `WinError 10054` / TLS 握手超时 | TCP 通但 TLS 遭 SNI 干扰 | `A-runtime-debugging.md#network-layering` | 分层测 `TCP -> TLS -> HTTP`，确认域名是否需走代理 |
| `Permission denied (publickey)` / `gh auth login` | 密钥口令或 CLI 未登录，非断网 | `A-runtime-debugging.md#network-layering` | 区分未授权与网络故障，先补授权 |
| `UnauthorizedAccessException` / 安装目录写不进 | 目录属 `TrustedInstaller` 非提权不可写 | `C-windows-pitfalls.md#processes-and-desktop` | 先用 `icacls` 查 ACL，勿放工作区到系统锁死目录 |
