---
name: cross-agent-rules-sync
description: >-
  当用户希望搭建「跨 AI 工具的单一权威规则源 + 核心红线统一注入 + 受控区块同步 +
  被动症状索引 + 综合健康体检 + 死引用审计 + 脱敏分发」骨干体系时使用此技能。
  Use when bootstrapping a cross-agent rules backbone with single source of truth,
  core snippet injection, marker-block syncing, backup rotation, symptom index
  templates, health checks, stale reference audits, or rule sanitization.
---

# 跨 AI 工具规则体系骨干与同步工具链

用于快速建立一套可维护、可审计、可随 Git 演进的 AI Agent 规则骨架，不包含具体业务项目或个人设备参数。

## 快速初始化

1. **初始化规则骨架**（不会覆盖已有文件）：
   ```bash
   python ./scripts/init_habits_repo.py --dest "<目标规则根目录>"
   ```
2. **填写本机配置与设备画像**（均不外发）：
   - 复制 `config.example.json` 为 `config.json`，填入 `rules_root`、`pointer_targets`、`summary_sources`、`marker_targets`、`max_backups`（默认 `4`）。
   - 复制 `设备画像模板.md` 为 `设备画像.md`，填写本机路径、硬件与代理信息。
   - 如需扩展垂直领域（前端、媒体、业务等），复制 `rules/special-topic.example.md` 挂载至 `rules/00-INDEX.md`。
   - 单项目专属规则迁回项目自己的 `文档/` 目录，仅在 `00-INDEX.md` 保留独立指针。
3. **同步与体检**：
   ```bash
   python "<目标规则根目录>/sync.py" --check
   python "<目标规则根目录>/sync.py"
   python "<目标规则根目录>/health_check.py"
   ```
   - `sync.py` 支持：`core_rules_snippet.md` 统一注入、`marker_targets` 受控区块同步（保留用户独有记忆）、前置引用审计、`max_backups` 轮转保留 + `last` 一键回退（`--restore`）。
   - `health_check.py` 支持：UTF-8 无 BOM + LF 检查、核心文档体积预算、红线 SHA-256 漂移检测、`SYMPTOM-INDEX.md` 锚点校验、死引用审计、`--save-baseline` / `--compare` / `--json` / `--strict`。
4. **外发脱敏门禁**：
   ```bash
   python ./scripts/distill_check.py "<待外发目录>" --words "<本地敏感词表.txt>"
   ```

## 随包文件

- 骨架与治理说明：[references/architecture-and-distillation.md](./references/architecture-and-distillation.md)
- 初始化脚本：[init_habits_repo.py](./scripts/init_habits_repo.py)
- 骨干脚本：[sync.py](./scripts/sync.py)、[health_check.py](./scripts/health_check.py)、[audit_refs.py](./scripts/audit_refs.py)、[livefacts.py](./scripts/livefacts.py)、[distill_check.py](./scripts/distill_check.py)
- 脱敏骨干模板：[resources/](./resources/)
