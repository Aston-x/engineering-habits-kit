# 被动症状索引（纯原始模板）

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
