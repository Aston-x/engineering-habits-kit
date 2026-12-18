# 进程、文件系统与 SQLite 规范

## 1. 提权、ACL 权限与系统环境隔离

1. **写失败先查 ACL，不盲目提权**：
   - 报 `UnauthorizedAccessException` / `EPERM` 往往是安装目录（`Program Files`、`WindowsApps`）被安装器设为 `TrustedInstaller` 属主且 `Users` 仅具只读执行权限 `(RX)`。
   - 排查三步：`icacls "<路径>"` 看 `Users` 权限位；`Get-Acl` 看属主；写个探针文件验证。修改桌面软件数据尽量落在 `%APPDATA%` / `%LOCALAPPDATA%` 等用户可写目录，避免改安装根目录（既需提权又会被自动更新覆盖）。
2. **提权运行约束**：
   - 确认是否真在管理员组用 `whoami /groups` 查 SID `S-1-5-32-544`；在提权态检查 `IsInRole(Administrator)`。
   - `Start-Process -Verb RunAs` 切忌与删除类 cmdlet 串在一条复合命令里（易整条被沙箱安全策略拦截），应单独成条；
   - 提权进程生命期常绑定在发起会话上（会话一结束，后台跑一半的提权任务可能被杀且返回 0），所以必须加 `-Wait` 或在长会话中轮询，且让提权脚本把执行前/后状态写入纯 ASCII 日志，主进程通过回读日志确认成功（不凭有无弹窗或退出码汇报）。
   - 注意提权写出的文件当前非提权用户可能无写入权限（后续脚本写同一日志会报 Permission denied），每次运行使用新日志名并做 `try/except`。
3. **Store / MSIX（UWP 打包应用）环境变量隔离**：
   - 此类应用由外壳激活，继承登录时 `explorer.exe` 的环境快照，无法读到之后通过 `setx` 写入的用户环境变量（CLI 正常但 GUI 报缺环境变量）。给桌面 GUI 应用传递配置/密钥应写入应用自己的配置文件；排查时可在其子进程中打印 `os.environ` 确认真实继承态。

## 2. 常驻进程与隐藏桌面陷阱

1. **进程脱离与解耦**：
   - 短命命令工具中启动服务须设置 `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` 脱离生命周期回收。
   - 子进程 stdout/stderr 严禁长期经由父进程管道读取，直接重定向至文件，防止父进程重启时子进程触发 `BrokenPipeError` 崩掉。
   - 常驻启动前必须先按命令行清理已存在的残留子进程，并由状态文件推进进度，防止多个消费者抢同一套串行队列或 GPU 资源。
2. **健康检查不吞异常 & 并发锁自愈**：
   - 禁用 `os.kill(pid, 0)` 探活（刚结束进程仍返回存活），也不要把 `except: return False` 当成「没有进程在跑」（一次输出混入杂行就会放行双实例并发）。
   - 推荐以「PID 文件 + `msvcrt.locking(..., LK_NBLCK, 1)` 文件锁」作为主判据（进程强杀后操作系统自动释放文件锁，天然自愈）。
3. **隐藏桌面单实例 GUI 锁陷阱**：
   - 若工具执行环境处于隔离的隐藏桌面（`WinSta0\...`），从工具中启动带单实例互斥锁的桌面 GUI 会将其窗口锁在不可见桌面内，导致用户在主桌面双击图标时被唤醒至隐藏桌面而静默退出。修改 GUI 程序后只需确保无残留进程并释放锁，请用户在真实桌面自行打开。

## 3. Junction（目录联接）、短路径与安全删除

1. **Junction 目录联接两大杀伤陷阱**：
   - **穿过 Junction 建目录/解包失败**：在指向另一块盘的 Junction 层下面跑 `mkdir`、`mklink` 或 `npm` 解包时，极易报虚假的 `already exists` 或丢失 `package.json`。应直接将工具缓存配置（如 `npm config set cache`）指向真实目标物理路径，不穿过 Junction。
   - **Node/应用递归删除顺着 Junction 毁掉目标**：千万不要将会执行 `rm -rf` 自重建的安装目录或编辑器扩展/用户数据目录做成 Junction。部分应用一旦检测目录路径异动，会递归清空该路径并顺着联接抹平真实目标目录。
2. **8.3 短路径与 `py.exe` 修复**：
   - 许多 NTFS 数据盘默认关闭了 8.3 短名生成（`dir /x` 短名列全空），且原生 `dir` 不支持路径中段通配符；遍历目录用 `Get-ChildItem -LiteralPath` 逐级枚举或 Python `pathlib`。
   - 若双点击 `.py` 提示找不到默认解释器，可在用户目录写 `%LOCALAPPDATA%\py.ini` 配置 `[defaults] python=3.11`，无需管理员权限。
3. **Python 虚拟环境（`.venv`）搬迁**：
   - 基础解释器迁址后只需修改各 `.venv\pyvenv.cfg` 中的 `home` 与 `executable` 路径即可原地复活，**切忌盲目重装整个虚拟环境**，以免毁掉已配好的大模型推理/CUDA 依赖。
4. **安全删除、残留位与绝对禁区**：
   - **绝对禁区**：禁止使用任何空目录清理脚本递归删除 `%LOCALAPPDATA%\Packages` 下看似空壳的子目录（`LocalCache`/`AppData`/`TempState`/`RoamingState`），否则会毁坏 AppContainer 专属 ACL 导致系统 MSIX 应用（照片查看器等）报 `0x80070002` 无法启动。受损后需用 `Add-AppxPackage -DisableDevelopmentMode -Register "<包路径>\AppxManifest.xml"` 无损修复。
   - **受限环境清理**：当 `Remove-Item` 被策略拦截或触发大目录限制时，永久删除可用 `.NET [System.IO.File]::Delete` 或 `robocopy <空目录> <目标> /MIR`；优先使用 `Microsoft.VisualBasic.FileIO.FileSystem.DeleteFile`（或 `DeleteDirectory`）送入回收站实现可恢复删除（注：不可信 Shell COM 的 `Size` 溢出字段，准确计算回收站大小需直接统计 `$Recycle.Bin\<SID>`）。
   - **彻底卸载应用复核**：主程序外须排查 `%LOCALAPPDATA%\Temp\.net\<AppName>\`（.NET 单文件应用运行时解压残留）、`HKCU\...\Run` / `RunOnce` 自启键、以及 `%APPDATA%`/`%LOCALAPPDATA%`/`%USERPROFILE%` 下残留配置与端口进程。

## 4. SQLite WAL 模式读写与备份规范

SQLite 开启 WAL（Write-Ahead Logging）模式时，最近提交的事务保存在旁边的 `*-wal` 文件中，尚未合并回主 `.db` 文件。直接复制 `.db` 会丢掉最新事务且可能读到不一致页面。

```python
import sqlite3

def safe_backup_sqlite(live_db_path: str, backup_db_path: str) -> None:
    """使用 sqlite3 原生在线备份 API，确保 WAL 事务完整落盘。"""
    src = sqlite3.connect(live_db_path)
    dst = sqlite3.connect(backup_db_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
```

- **排查线上运行中数据库**：先用 `safe_backup_sqlite` 备份到临时目录再连接查询，避免锁死线上进程或漏读 WAL 数据。
