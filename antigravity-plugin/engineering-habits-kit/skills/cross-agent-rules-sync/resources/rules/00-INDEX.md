# 00 触发路由表（唯一入口）

> 命中对应症状或场景再加载目标模块，勿通读全组。常驻底线见 `core_rules_snippet.md`。

| 症状 / 场景 | 加载模块 |
| :--- | :--- |
| 报错原文、编码乱码、代理异常、反直觉现象 | `SYMPTOM-INDEX.md`（首查） |
| 服务起不来、连不上、进程活着无界面、SPA 抓空、否定性结论 | `rules/A-runtime-debugging.md` |
| 写测试、白名单/权限/清理逻辑、视觉基线、多代理并行写 | `rules/B-verification-safety.md` |
| Windows 脚本/编码、别名、常驻进程、Junction/venv、SQLite | `rules/C-windows-pitfalls.md` |
| 规则同步、死引用审计、脱敏门禁、装插件、打包分发 | `rules/D-governance-distill.md` |
| 专项领域（前端 / 媒体 / 业务 / 项目独有规则） | 复制 `rules/topic.example.md` 按需挂载 |

## 维护与派生

- 唯一权威源：`core_rules_snippet.md` + `rules/*.md`（派生表 `INDEX-DIGEST.md` 与 `ENV-TOOLS.txt` 由 `scripts/sync.py` 自动生成）。
- 事故经过外移至 `archive/incidents/`，正文只留 ≤3 行判据。
- 体检命令：`python scripts/health_check.py`；同步命令：`python scripts/sync.py`（建议先 `--canary`）。
