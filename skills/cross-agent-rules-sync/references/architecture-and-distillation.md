# 规则治理与脱敏架构手册（v2.3.0）

## 1. 单一权威源与精简预算架构

为避免长规则文件挤占上下文、触发截断或出现条号撞车，v2.3.0 采用严格分层、单一结构化底线源与行预算：

| 层级 | 文件 / 目录 | 默认预算 / 约束 | 维护方式 |
| :--- | :--- | :--- | :--- |
| **结构化底线源** | `core_rules.json` | 9 条核心底线（`R01`–`R09`）+ 4 条 Review（`REV01`–`REV04`） | 手工维护（中英文唯一事实源） |
| **常驻底线片段** | `core_rules_snippet.md` / `core_rules_snippet.en.md` | ≤ 35 行，与 `standalone-rules/AGENTS.core(.en).md` 强绑定 | 由 `scripts/sync.py --render-rules` 生成 |
| **主动路由** | `rules/00-INDEX.md` | ≤ 10 行数据行 | 手工维护 |
| **通用模块** | `rules/{A,B,C,D}-*.md` | 单模块 ≤ 80 行 | 手工维护（事故外移归档） |
| **被动索引** | `SYMPTOM-INDEX.md` | 按报错原文反查真标题锚点 | 手工维护 |
| **交接与回归** | `HANDOFF.template.md` / `evals/E1-E5-rubric.md` / `evals/guard_fixtures.json` | 客观盘面 + 固定 5 题对照 + 58 条共享守卫夹具 | 按需复用 |
| **自动生成物** | `INDEX-DIGEST.md` / `ENV-TOOLS.txt` / 宿主入口 | 禁止手改 | 由 `scripts/sync.py` 原子生成 |

## 2. 受控标记、互斥与安全同步

- **单一标记**：体系内部统一使用 `<!-- CORE-RULES-SYNC-BEGIN -->` 与 `<!-- CORE-RULES-SYNC-END -->`。
- **跨体系互斥**：`config.json` 的 `foreign_markers` 列出外部托管标记；命中时 `sync.py` 与 `health_check.py` 同步跳过，避免误覆盖原有记忆。
- **金丝雀与外置备份**：先跑 `scripts/sync.py --canary` 写入 `canary_target` 核验无误，再跑全量；`backup_root` 可指向非系统盘并按 `max_backups` 轮转，保留 `last/` 一键 `--restore`。
- **增量熔断锁存校验**：`scripts/verify_delta.py` 仅校验变更文件；连续失败达到 `--max-blocks 3` 时写入持久 `halted: true` 锁存状态并返回 `exit 3`，立即停止自动重试并转入人工判断（绝不清零计数或自动放行）；人工排查后需显式传 `--reset-breaker` 解锁。可挂载 Stop Hook 或 `pre-commit`。

## 3. fail-closed 脱敏门禁与引用审计

- **`distill_check.py` 三态判定**：`CLEAN`（exit `0`）/ `FINDINGS`（exit `1`）/ `INCOMPLETE`（exit `2`）。目标缺失、扫描 0 文件、任一文件不可读或解码失败一律返回 `INCOMPLETE`。
- **边界与覆盖**：路径白名单采用分隔符边界判定（禁止裸 `startswith`）；不跳过注释行、不整文件豁免 `README.md`；覆盖常见凭据（`sk-`、`ghp_`、`github_pat_`、`AKIA`、`PRIVATE KEY`、`Bearer`）、Windows/Unix 主目录及 `.zip` 压缩包内部条目。
- **`audit_refs.py` 双平台审计**：识别 Windows 盘符、`%ENV%` 展开与 POSIX 路径，按词法窗口跳过示例标记，保留带点目录名；找不到规则目标时返回 exit `2`。

## 4. 维护与回归约定

- 文档统一 `UTF-8 无 BOM + 纯 LF`；`.bat`/`.cmd` 纯 CRLF；含非 ASCII 的 `.ps1` 须 UTF-8 带 BOM + CRLF；`.sh` 纯 LF 且 Git 索引保持 `100755`。
- 变更规则正文或核心脚本后，依次跑 `scripts/check_consistency.py`（公开仓全仓一致性门禁）、`tests/security_guard/run_security_regression.py`（独立核心安全回归测试集）、`skills/cross-agent-rules-sync/scripts/selftest.py`（含 58 条共享夹具）、`skills/cross-agent-rules-sync/scripts/health_check.py --strict`、`skills/cross-agent-rules-sync/scripts/distill_check.py <目标> --words <敏感词表>`，再按 `evals/E1-E5-rubric.md` 复核关键行为。
- 事故长篇复盘外移至 `archive/incidents/`，正文只留 ≤ 3 行可操作判据。
