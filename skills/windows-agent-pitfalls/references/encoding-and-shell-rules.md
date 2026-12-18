# Windows 编码与 Shell 规范

## 1. PowerShell 5.1 常见静默失真与语法坑

| 误区写法 | 真实故障表现 | 安全替代写法 |
|---|---|---|
| `curl -sS -L -o a.bin <url>` | PowerShell 里 `curl` 是 `Invoke-WebRequest` 别名，参数解析异常导致 0 字节文件 | 明确调用 `curl.exe -sS -L -o a.bin <url>` |
| `Get-ChildItem ... \| Select-Object Name` | 某些宿主管道中 `Select-Object` 格式化输出整段空白，误判为空目录 | 改用 `ForEach-Object { $_.Name }` 或 `( ... \| Measure-Object).Count` |
| `Get-Content big.txt \| Select-Object -Skip N -First M` | 大文件管道切片时可能整段无输出 | `$lines = Get-Content big.txt; for ($i=$N; $i -lt $N+$M; $i++) { $lines[$i] }` |
| `Select-Object -Last N` 跟踪长任务 | 阻塞缓冲直到流结束才吐出，全程看不到中间进度 | 去除 `Select-Object` 或先落盘后轮询尾部 |
| `python -c "f'{x}: ...'"` | PS 解析器把 `{...}`、`&&`、`:` 当 ScriptBlock 拆错 | 超过 3 行一律写入 `.py` 文件执行；短内联用单引号外包且避开 f-string 与冒号 |
| `cmd > out.json` 后直接用 UTF-8 读 | PowerShell 5.1 `>` / `>>` 默认写 **UTF-16LE** | 读前先探 BOM（`ff fe` / `fe ff` / `ef bb bf`），或改用 `Out-File -Encoding utf8` |

## 2. `.bat` / `.cmd` 与 `.ps1` 文件编码权威口径

### `.bat` / `.cmd` 批处理文件
- **无需中文输出时**：全文件**纯 ASCII 字节 + CRLF 换行**（包括所有注释，因为 `cmd.exe` 在中文系统 936 代码页下会把 UTF-8 注释里的 CJK 字节拆碎，若凑巧含括号或 `&` 会直接破坏 `if/for` 块解析）。中文说明写到同名 `.md` 文档。
- **确需在控制台输出中文提示时**（仅两种合法组合，严禁混搭）：
  1. **UTF-8 路线**：文件存为 UTF-8（有无 BOM 均可）+ **纯 CRLF** + 文件首行切页 `chcp 65001 >nul 2>&1`。若不能污染外部终端代码页，退出前用以下写法还原（禁止错写 `%CD%`）：
     ```bat
     @echo off
     for /f "tokens=2 delims=:" %%a in ('chcp') do set "OLD_CP=%%a"
     chcp 65001 >nul 2>&1
     echo 正在执行任务...
     chcp %OLD_CP% >nul 2>&1
     ```
  2. **GBK 路线**：文件整份存为 GBK (cp936) + 纯 CRLF + 首行 `chcp 936 >nul`。
- **Write 工具默认落地 pitfalls**：多数现代编辑器工具新建 `.bat` 时落地是 `UTF-8 + LF`。对 `.bat` 来说 **LF 会导致 `goto`、`call` 标签与括号块随机错乱**，写完必须将换行符转为 CRLF。

### `.ps1` PowerShell 脚本
- 给 PowerShell 5.1 运行的 `.ps1` 若出现任何非 ASCII 字符且未带 BOM，会被按 ANSI(936) 解码导致引号失配，整份脚本报 `missing the terminator` 一行都不跑（提权运行且没输出日志时，90% 是这个原因而不是 UAC 失败）。
- **规则**：临时自动化 `.ps1` 一律**纯 ASCII**；含中文的长期 `.ps1` 必须保存为 **UTF-8 带 BOM**；且正则拆分用单引号（`-split '\r?\n'`），别在双引号里写容易吞引号的反引号转义。

## 3. Python 标准流、正则与文本改写防护

1. **进程间通信与日志输出防崩溃**：
   - 作为子进程或 MCP Server 运行时，在启动器或环境变量强制设置 `PYTHONUTF8=1` 与 `PYTHONIOENCODING=utf-8`。
   - 控制台重定向到文件时默认编码仍可能是 GBK，在日志中打印特殊 Unicode 符号（如 `✓`、`⇒`、`→`）会在程序结束或异常分支抛 `UnicodeEncodeError` 导致进程直接崩掉。脚本首部统一加：
     ```python
     import sys
     if hasattr(sys.stdout, "reconfigure"):
         sys.stdout.reconfigure(encoding="utf-8", errors="replace")
     if hasattr(sys.stderr, "reconfigure"):
         sys.stderr.reconfigure(encoding="utf-8", errors="replace")
     ```
2. **配置文件局部改写铁律**：
   - 绝不对包含 `# 注释` 的单行替换开启 `re.S`（`.` 匹配换行后 `.*` 会从当前行一路吞到 EOF，甚至先覆写再校验导致校验的是残骸）。
   - 修改 TOML/JSON/INI 配置：改前保留干净副本 -> 局部行替换（注意整型值别被通用 helper 序列化成带引号字符串）-> 写盘前先做解析器合法性校验（如 `tomllib.loads` / `json.loads`）-> 写盘后断言行数未异常缩水。
3. **Python 文本替换两大隐蔽损毁**：
   - `re.sub` 的**替换字符串**会解析 `\t`、`\n`、`\b`、`\f`、`\v` 等转义序列，导致正文里的英文词被吃掉首字母（例如路径后跟 `\two` 变成 `<TAB>wo`）。纯字面量替换用 `str.replace()`，必须用正则时将 `repl` 写成 `lambda m: ...`。
   - 普通字符串字面量中路径片段 `\0`（例如 `rules\00-INDEX.md`）会被当成八进制转义写入 `NUL`（`\x00`）字节，使纯文本变成二进制文件。写路径一律用 raw string、正斜杠或 `\\`；批量修改规则 Markdown 文档按字节模式（`rb`/`wb`）读写，写后核对无 `\x00`、无 `U+FFFD`（替换符）及预期行尾格式。
4. **改完 `.py` 必跑编译检查**：
   - 批量代码替换易发生字符静默丢失或“函数定义连同自身调用被一起替换成无限递归”。改完必须使用 `compile(src, path, "exec")`（读源文件用 `utf-8-sig` 避免 BOM 假阳性）并实跑核心路径校验函数签名一致性。
5. **64 位 Win32 `ctypes` 指针截断**：
   - 在 64 位 Python 下调 `user32`/`kernel32` 涉及 `HANDLE`、`HWND`、`LPVOID` 返回值（如 `GetClipboardData`、`GlobalLock`）时，若不显式声明 `restype = ctypes.c_void_p` 与 `argtypes`，默认 `c_int` 会把 64 位指针截断成 0 且不报错。
6. **开源或跨平台脚本与 `.gitattributes`**：
   - 仓库内显式配置 `*.sh text eol=lf`、`*.cmd text eol=crlf`、`*.ps1 text eol=crlf`；Windows 下 `git` 会丢失 `.sh` 可执行位，需执行 `git update-index --chmod=+x <file>` 记录索引权限，且 README 说明用 `bash install.sh` 兜底兼容 zip 解压。
