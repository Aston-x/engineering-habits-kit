---
name: cross-agent-rules-sync
description: >-
  当用户希望搭建「跨 AI 工具单一权威规则源 + 精简预算骨架（35/10/80 行）+
  单一受控标记与跨体系互斥同步 + 金丝雀发布 + 外置备份轮转 + fail-closed 三态脱敏门禁 +
  双平台引用审计 + 增量熔断校验」骨干体系时使用此技能。
  Use when bootstrapping a v2.0.1 cross-agent rules backbone with single source of truth,
  strict budgets, canary sync, foreign-marker mutex, backup rotation, fail-closed
  sanitization, dual-platform ref audit, or incremental delta verification.
---

# 跨 AI 工具规则体系骨干与同步工具链（v2.0.1）

用于快速建立一套轻量、可验证、可随 Git 演进的 AI Agent 规则骨架，不含个人路径、业务参数或多余审美约束。

## 快速初始化

1. **初始化 v2.0.1 规则骨架**（不覆盖已有文件）：
   ```bash
   python ./scripts/init_habits_repo.py --dest "<目标规则根目录>"
   ```
2. **填写本机配置（可选偏好解耦）**：
   - 复制 `config.example.json` 为 `config.json`，按需填写 `rules_root`、`backup_root`（建议指向非系统盘）、`canary_target`、`pointer_targets`、`summary_sources`、`marker_targets`、`foreign_markers`、`max_backups`（默认 `4`）。
   - 如需个人语言或风格偏好，复制 `preferences.example.md` 为 `preferences.md` 并在 `config.json` 中设 `"include_preferences": true`（偏好块会注入受控标记内部，与工程底线解耦）。
   - 如需扩展垂直领域，复制 `rules/topic.example.md` 挂载至 `rules/00-INDEX.md`。
3. **自检、金丝雀同步与体检**：
   ```bash
   python "<目标规则根目录>/scripts/selftest.py"
   python "<目标规则根目录>/scripts/sync.py" --check
   python "<目标规则根目录>/scripts/sync.py" --canary
   python "<目标规则根目录>/scripts/sync.py"
   python "<目标规则根目录>/scripts/health_check.py" --strict
   ```
4. **增量校验与外发脱敏门禁**：
   ```bash
   python "<目标规则根目录>/scripts/verify_delta.py" --staged --state-file ".git/.verify-delta-state.json" --max-blocks 3
   python ./scripts/distill_check.py "<待外发目录或.zip>" --words "<本地敏感词表.txt>"
   ```
   - `distill_check.py` 严格三态：`CLEAN=0`、`FINDINGS=1`、`INCOMPLETE=2`（空目录、缺文件或解码失败均非零阻断）。

## 随包文件

- 骨架与治理说明：[references/architecture-and-distillation.md](./references/architecture-and-distillation.md)
- 初始化脚本：[init_habits_repo.py](./scripts/init_habits_repo.py)
- 7 个核心脚本（部署至 `<目标规则根目录>/scripts/`）：[sync.py](./scripts/sync.py)、[health_check.py](./scripts/health_check.py)、[audit_refs.py](./scripts/audit_refs.py)、[distill_check.py](./scripts/distill_check.py)、[verify_delta.py](./scripts/verify_delta.py)、[livefacts.py](./scripts/livefacts.py)、[selftest.py](./scripts/selftest.py)
- v2.0.1 通用骨架模板：[resources/](./resources/)（`core_rules_snippet.md`、`preferences.example.md`、`SYMPTOM-INDEX.md`、`HANDOFF.template.md`、`config.example.json`、`rules/{00-INDEX,A,B,C,D,topic.example}.md`、`evals/E1-E5-rubric.md`、`archive/incidents/README.md`）
