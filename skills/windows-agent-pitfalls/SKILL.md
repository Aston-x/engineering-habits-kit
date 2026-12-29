---
name: windows-agent-pitfalls
description: >-
  当在 Windows 环境下编写或运行 PowerShell/bat/cmd/Python 脚本、修改文本与配置文件、
  管理后台常驻进程或提权任务、处理目录联接（Junction）/虚拟环境迁移、执行安全删除、
  或读写 SQLite WAL 数据库时使用此技能。
  Use when authoring or debugging Windows scripts (.ps1/.bat/.cmd/Python), handling
  GBK/UTF-8/UTF-16 encoding traps, detached or elevated processes, ACL permissions,
  junctions/venvs, safe deletion, or SQLite WAL backups.
---

# Windows 编码、进程、文件与数据库避坑指南

Windows 下自动化代理最常发生「静默失败却返回退出码 0」或「编码与进程生命期隐蔽崩溃」。执行 Windows 相关脚本或系统修改前，先过以下四道防线。

## 四道核心防线

### 1. Shell、脚本编码与文本安全改写
- **PowerShell 5.1 别名与管道吞输出**：
  - `curl` 是 `Invoke-WebRequest` 的别名，`python` 有时受应用别名或 PATH 顺位误导，脚本内一律显式写 `curl.exe` 与 `python.exe`（或目标解释器全路径）。新版 Windows 11 已移除 `wmic.exe`，统一换用 `Get-CimInstance Win32_Process`。
  - 管道接 `Select-Object`（如 `Select-Object Name`、`-Skip N -First M`）可能整段丢输出或触发尾缓冲，改用 `ForEach-Object` 格式化或数组下标切片。
  - **超过三行的 Python 禁止塞进 `python -c`**（PowerShell 会误解析 f-string 花括号与冒号），一律落盘 `.py` 文件执行。
- **`.bat` / `.cmd` 与 `.ps1` 编码铁律**：
  - 无中文输出需求时，`.bat`/`.cmd` 坚持**纯 ASCII + CRLF**；若确需输出中文，必须用 **UTF-8 + 纯 CRLF + 行首 `chcp 65001 >nul 2>&1`**（如需还原用 `for /f "tokens=2 delims=:" %%a in ('chcp') do set OLD_CP=%%a`，绝不用 `%CD%`），或整份 GBK + `chcp 936`。
  - `.ps1` 给 PowerShell 5.1 运行时，**必须纯 ASCII 或带 BOM 的 UTF-8**（无 BOM UTF-8 含中文会报 `missing the terminator` 导致整文件零执行）。
  - 经由 stdio/管道通信的 Python（如 MCP 服务）必须设置 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`，并在脚本开头调用 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`；输出中避开 `✓`/`→` 等在 GBK 控制台会崩溃的符号。
- **文本与配置防损坏**：
  - 替换含 `#注释` 的配置行绝不开启正则 `re.S`（防止 `.*` 一路吞到文件尾）；禁止将内存对象直接整份覆盖配置，应重读磁盘 -> 局部精准修改 -> 校验解析 -> 原子替换；写 TOML 整型键防止误写成字符串。
  - 用 Python `re.sub` 替换文本时防 `\t`/`\b`/`\n` 被解析（改用 `str.replace` 或 lambda 替换串）；防普通字符串里路径 `\0` 变 NUL 字节破坏文档（加 `r` 前缀或按字节 `rb`/`wb` 读写）。
  - **交付前校验**：运行内置工具 [文本与脚本完整性检查器](./scripts/check_text_integrity.py) 检查 `.py` 编译、NUL/`U+FFFD` 损坏字符与脚本换行符/BOM 合规性。

### 2. 进程生命周期、提权与隐藏桌面陷阱
- **后台与常驻进程**：
  - 命令行工具直接起 GUI/后台服务会在命令结束瞬间被整棵回收，须采用脱离会话标志（`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`）；排查静默失败的 `.pyw` 时先切回 `python.exe` 看 stderr。
  - **父进程用管道接子进程 `stdout` 时，父死子必 `BrokenPipeError` 跟着死**；常驻子进程日志一律直接写文件，父子彻底解耦。
  - **Windows 杀父不杀子**：重启常驻脚本前须按命令行清理残留子进程树，防止两个消费进程抢同一个串行接口/GPU；状态探活用 PID 文件 + `msvcrt.locking` 文件锁自愈（勿用 `os.kill(pid, 0)`）。
- **提权与隐藏桌面限制**：
  - 写不进去先用 `icacls` 查目录 ACL（如安装目录属主为 `TrustedInstaller`），别一上来就盲目提权；修改已装桌面应用优先改用户数据目录。
  - `Start-Process -Verb RunAs` 需**单独发一条**（不能与删除语句拼在一行）；提权子进程生命周期可能绑在当前会话且拿不到 stdout，须加 `-Wait` 并写盘回读日志验证（或交付自提权 `.bat` 让用户双击）。
  - 若当前自动化 Agent 运行在隐藏桌面会话（非交互桌面），**严禁代用户启动带单实例互斥锁的桌面 GUI**（否则程序卡在隐藏桌面占死锁，用户双击打开会静默秒退）。

### 3. 目录联接（Junction）、虚拟环境与安全删除
- **Junction 与虚拟环境**：
  - 切勿在指向异盘的 Junction 层内执行解包或建目录（易报 `already exists` 假错误），更不要把自删重建型工具目录或编辑器扩展目录设为 Junction（Node 等递归删除会顺着 Junction 毁掉真实目标，用户数据路径变化亦会触发扩展清空）。
  - Python 解释器搬家后，只需修改 `.venv/pyvenv.cfg` 的 `home`/`executable` 行，无需重装重型包（如 CUDA/PyTorch）。
- **删除保护与禁区**：
  - 严禁递归清理 `%LOCALAPPDATA%\Packages` 下看似为空的运行时子目录（会破坏 MSIX/AppX 容器导致图片查看器等系统组件报 `0x80070002`）。
  - 注意部分受限会话会拦截 `Remove-Item` 命令或对大目录触发删除上限，而 `rm` 别名属于永久删除；优先走系统回收站 API 做可恢复删除，若遇目录被锁先查占用进程；清理应用残留须同时查 `.net` 单文件缓存、`Run` 键与用户数据目录。

### 4. SQLite WAL 模式读写与备份
- **严禁直接文件拷贝**：WAL 模式下新写入的数据尚在 `-wal` 日志里，直接 `Copy-Item` / `shutil.copy` 复制 `.db` 会悄悄丢失最近事务。
- 备份与只读排查线上库时，**必须调用 Python `sqlite3.Connection.backup()` API**（或先连同 `-wal`/`-shm` 完整冻结后操作）。

## 详细规范与自带检查脚本

- Shell 别名、编码口径、BOM 检测与文本防损详见：[Windows 编码与 Shell 规范](./references/encoding-and-shell-rules.md)
- 提权、ACL、常驻进程、Junction/venv 与 SQLite 细节详见：[进程、文件系统与 SQLite 规范](./references/process-fs-sqlite-rules.md)
- 一键跑批与文档完整性检查脚本：[check_text_integrity.py](./scripts/check_text_integrity.py)
  ```bash
  python skills/windows-agent-pitfalls/scripts/check_text_integrity.py <目标目录>
  ```
