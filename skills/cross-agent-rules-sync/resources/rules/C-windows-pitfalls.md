# 模块 C：Windows 避坑

> 触发场景：在 Windows 上编写或运行脚本、修改配置、管理常驻进程、处理 Junction/venv 或 SQLite。

## 解释器与 Shell 别名 {#shell-and-aliases}

- **显式命令名**：PowerShell 下必须显式调用 `curl.exe`（裸 `curl` 指向 `Invoke-WebRequest`）与目标解释器全路径（避免命中商店占位 `python3` 或非目标 venv）；使用 `pwsh.exe` 替代默认 `powershell.exe`（32 位 WOW64 模块枚举例外）。
- **替代移除工具**：新版 Windows 11 已移除 `wmic.exe`，统一使用 `Get-CimInstance Win32_Process`。
- **管道吞输出与内联 `-c`**：PowerShell 管道带 `Select-Object` 格式化或 `-Skip` 可能丢输出，改用 `ForEach-Object` 拼串或数组下标；超 3 行或含 `{}`/`:` 的 Python 必须写 `.py` 文件执行，勿塞内联 `-c`。
- **区分 `bash` 来源**：`PATH` 上 `bash` 可能指向 WSL 而非 Git Bash，调用跨平台脚本时确认真实来源与路径格式。

## 编码、行尾与脚本规范 {#encoding-and-scripts}

- **三类文件铁律**：规则与源码默认 UTF-8 无 BOM + 纯 LF；`.bat`/`.cmd` 纯 ASCII + 纯 CRLF（若须输出中文，用 UTF-8 无 BOM + CRLF + `chcp 65001 >nul 2>&1`，或 GBK + `chcp 936`，仅需不污染调用方控制台时还原 `OLD_CP`）；含非 ASCII 的 `.ps1` 须 UTF-8 带 BOM + CRLF；`.sh` 必须纯 LF 且 Git 索引记录 `100755`。
- **批处理薄壳透传**：`.bat` 入口禁用 `EnableDelayedExpansion`（会吞路径中的 `!`），禁用 `%1` 循环（逗号会被拆分为多个参数），统一用 `%*` 原样转发给核心脚本。
- **控制台与 stdio 编码**：走管道/stdio 的 Python（如 MCP）设 `PYTHONUTF8=1` 与 `PYTHONIOENCODING=utf-8`；重定向日志时启动即 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`（stderr 同），防 GBK 遇中文标点崩溃。
- **写文本防损坏**：配置类文件局部精准修改并原子替换，禁止在含注释行正则上加 `re.S`；`re.sub` 替换串警惕转义，优先 `str.replace` 或 lambda；Python 路径字符串防 `\0` 八进制变 NUL（用 `r` 前缀或双反斜杠，批改规则按字节 `rb`/`wb` 校验零 CRLF/BOM/NUL/U+FFFD）。

## 进程、提权与桌面 {#processes-and-desktop}

- **常驻脱离与解耦管道**：长驻/GUI 进程须脱离调用会话启动，stdout/stderr 直接写文件（禁接父子管道，防父退后 `BrokenPipeError`）；后台探测命令加 `CREATE_NO_WINDOW` 防黑窗闪烁；PID 存活判定优先文件锁与 Win32 API。
- **杀父不杀子**：Windows 不自动清理进程树，重启前必须查清并清理残留子进程。
- **提权与隐藏桌面**：提权命令须单独成条（勿与删除类复合拼装），写日志回读核实；在隐藏桌面沙箱会话中禁止替用户启动带单实例互斥锁的桌面 GUI；写不进安装目录先用 `icacls` 查是否 `TrustedInstaller` 锁死。

## 文件系统、venv 与 SQLite {#fs-venv-sqlite}

- **Junction 与删除安全**：删除或覆盖目录前必须识别 ReparsePoint（symlink/junction），禁止递归穿透删进目标；勿把工具用户数据或扩展目录随意迁入机械盘 junction 层。
- **系统禁区与 venv 迁移**：严禁删除 `%LOCALAPPDATA%\Packages` 下的运行空目录（会致 AppX 报 `0x80070002`）；解释器迁址后必须同步更新所有 venv 的 `pyvenv.cfg`。
- **最小 env 与 SQLite WAL**：Windows OpenSSH 缺 `ProgramData` 会静默 exit `255` 且输出双空；备份 SQLite 必须使用 `sqlite3.backup()` API，禁止仅拷贝 `.db` 主文件（会丢失 `-wal` 未落盘事务）。
