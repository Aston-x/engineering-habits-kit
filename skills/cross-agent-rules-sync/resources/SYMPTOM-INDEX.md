# 高频症状速查索引（被动查表）

看到报错原文、异常现象或反直觉结果时，先按关键词查本表定位根因与处理方向，再结合同目录手册排查。

## 一、命令、脚本与编码

| 症状信号 | 常见根因 | 快速处置 |
| :--- | :--- | :--- |
| `ParserError: The string is missing the terminator: "` | 无 BOM UTF-8 的 `.ps1` 被 PS 5.1 按 GBK 读取，或双引号内反引号吃引号 | `.ps1` 改纯 ASCII 或 UTF-8 带 BOM；正则改单引号 `-split '\r?\n'` |
| `ScriptBlock should only be specified as a value` | PowerShell 解析内联 `python -c` 中的花括号/冒号失败 | 超过 3 行或含 `{}`/`:` 的 Python 写入 `.py` 文件执行 |
| `Select-Object` 输出空白或 `-Skip` 丢段 | 管道格式化在部分终端吞掉输出 | 改 `ForEach-Object` 拼字符串或先 `Measure-Object` 计数，切片用数组下标 |
| `curl` 下载 0 字节 | PS 5.1 中 `curl` 是 `Invoke-WebRequest` 别名 | 一律显式调用 `curl.exe` 与 `python.exe` 全路径 |
| `wmic` 不被识别 | 新版 Windows 11 已移除 `wmic.exe` | 改用 `Get-CimInstance Win32_Process` |
| `UnicodeEncodeError: 'gbk' codec can't encode` | 重定向日志或 GBK 控制台打印了特殊符号（`✓`/`→`） | 仅输出中文+ASCII，或启动即 `reconfigure(encoding="utf-8", errors="replace")` |
| JSON / 日志整段乱码 | PS 5.1 `>`/`>>` 默认写 UTF-16LE | 先探 BOM 并指定 `-Encoding utf8` 或按字节解码 |
| `.bat` / `.cmd` 中文乱码或块解析崩溃 | 编码与控制台代码页不一致，或非 ASCII 破坏括号块 | 无中文需求坚持纯 ASCII + CRLF；需中文则 UTF-8 + CRLF + `chcp 65001` |
| `bad interpreter: /usr/bin/env bash^M` | `.sh` 含 CRLF 换行 | `.gitattributes` 写死 `*.sh text eol=lf` |
| `git ls-files -s` 显示 `100644` 而非 `100755` | Windows 下 reset/checkout 冲掉索引可执行位 | `git update-index --chmod=+x`；文档内统一写 `bash install.sh` |
| `Cannot find module`（npm 装包后） | 残留 `*.DELETE.<hex>` 墓碑文件 | 查找并移除 `.DELETE.*` 后缀或清理缓存重装 |
| `No module named ...` | PATH 命中错误顺位的 Python / venv 解释器 | 显式使用目标环境 `python.exe` 全路径 |
| 中文文档出现 `U+FFFD` 或 NUL（`\x00`） | 写入路径损坏或 `\0` 转义为八进制 NUL | 运行 `windows-agent-pitfalls/scripts/check_text_integrity.py` 扫描；用 `r` 前缀与 `rb`/`wb` |

## 二、进程、权限、文件与路径

| 症状信号 | 常见根因 | 快速处置 |
| :--- | :--- | :--- |
| 报出 PID 后秒退、日志为空 | Bash/命令行直启长驻/GUI 进程随会话被回收 | 改为脱离会话 `DETACHED_PROCESS \| CREATE_NEW_PROCESS_GROUP` |
| `BrokenPipeError`（常驻子进程崩溃） | 父进程用管道接子进程 stdout，父退导致管道断裂 | 子进程 stdout/stderr 直接写日志文件 |
| 提权任务做一半退出且退出码为 0 | `Start-Process -Verb RunAs` 随调用会话回收或无 `-Wait` | 单独调用加 `-Wait`，让脚本写盘并回读确认日志 |
| `blocked by policy` / 删除被拦截 | 命令文本策略过滤或 safe-delete 触发上限 | 移至系统回收站做可恢复删除；不与删除串同一复合提权命令 |
| `0x80070002`（系统应用打不开） | 误删 `%LOCALAPPDATA%\Packages` 下运行时空目录 | 用 `Add-AppxPackage -DisableDevelopmentMode -Register` 重建容器 ACL |
| `already exists`（异盘 Junction 层建目录/解包） | 在指向异盘的 Junction 层操作 | 路径直指真实目标盘符，勿穿过 Junction |
| `No Python at "...\python.exe"`（venv 启动） | 解释器基座已搬家，venv `pyvenv.cfg` 未更新 | 修正 `pyvenv.cfg` 中的 `home` / `executable` 行 |
| `WinError 740` | 目标程序带 UAC manifest，需提权启动 | 单独提权启动或用 `ShellExecuteW` |
| GUI 启动后不可见、双击静默退出 | 隐藏桌面会话启动占死了单实例互斥锁 | 先结束残留进程，交由用户在真实可见桌面打开 |
| SQLite 备份后丢失最近事务 | WAL 模式下直接拷贝 `.db` 文件忽略了 `-wal` | 改用 `sqlite3.Connection.backup()` |

## 三、网络、代理与浏览器

| 症状信号 | 常见根因 | 快速处置 |
| :--- | :--- | :--- |
| `APIConnectionError` / 回环 `502` | 环境变量代理指到未监听端口或拦截了 `127.0.0.1` | 查代理四态；直连服务清空代理变量并设 `NO_PROXY=*` 后重启 |
| `WinError 10054` / TLS 握手超时 | 运营商 SNI-DPI 按域名重置 | 先分层查 TCP/TLS；确认代理与镜像前缀（镜像仅用于拉取） |
| 证书报错 / 不受信任 | 安全软件 MITM 或系统时间/CA 问题 | 先查证书 `issuer` 判断是否安全软件根证书 |
| 明文 HTTP 返 `302` 异常页 | 运营商拦截跳转页 | 核查 `Location` 域名，勿当成服务正常 |
| `curl` 200 但浏览器打不开 | Cookie/登录态、HTTP/3 QUIC、DoH 或扩展差异 | 无痕窗口做对照组；未观测浏览器 UI 只报告到 HTTP 层 |
| 接口返 404 / 搜索无结果 | 参数形状错、SPA 前缀缺失或搜索窗口截断 | 先跑已知为真的对照组；先统计截断前总数再定向查路径 |
| `Permission denied (publickey)` / `gh auth login` | SSH 口令或 CLI 未登录授权，非断网 | 检查密钥代理或完成登录授权 |

## 四、工具、配置与前端/媒体

| 症状信号 | 常见根因 | 快速处置 |
| :--- | :--- | :--- |
| `invalid type: string ..., expected a map/int` | 配置 helper 把数值或对象写成了字符串 | 按目标 schema 校正数据类型并用应用启动核验 |
| 插件已安装启用但完全无反应 | 漏配清单组件声明（静默失效） | 用框架发现/注册 API 扫描清单确认已加载 |
| 样式改了页面无变化 | 行内 `inline style` 残留或旧守护进程未重启 | 刷新页面清残留，必要时重启服务后重新检查 |
| 半透明/毛玻璃显示纯黑 | 内层大面积元素或 `html` 兜底设了不透明底色 | 排查内层 `alpha >= 0.9` 低亮度遮挡元素 |
| 生成人像发灰/发蜡像 | 过重 `duotone` + 暗角 + 颗粒压平局部对比 | 下调调色参数并做 1:1 局部裁切对比 |
| 图生视频采样器报 shape 错 | 分辨率不满足模型步长倍数（如 32 倍数） | 对齐宽高为要求步长倍数且保持首尾帧等比 |
| 歌词/字幕把当前行顶出视口 | 使用 `flex` 纵向堆叠全部字幕 cue | 改用固定高度容器与绝对定位显示当前句 |
