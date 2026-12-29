---
name: cross-agent-rules-sync
description: >-
  当用户希望搭建「跨 AI 工具单一权威规则源 + 精简预算骨架（35/10/80 行）+
  单一受控标记与跨体系互斥同步 + 金丝雀发布 + 外置备份轮转 + fail-closed 三态脱敏门禁 +
  双平台引用审计 + 增量熔断校验」骨干体系时使用此技能。
  Use when bootstrapping a v2.3.0 cross-agent rules backbone with single source of truth,
  strict budgets, canary sync, foreign-marker mutex, backup rotation, fail-closed
  sanitization, dual-platform ref audit, command guard, or incremental delta verification.
---

# 跨 AI 工具规则体系骨干与同步工具链（v2.3.0）

用于快速建立一套轻量、可验证、可随 Git 演进的 AI Agent 规则骨架，不含个人路径、业务参数或多余审美约束。

## 快速初始化

> 职责分工：若仅需将内置通用规则与 4 个 Skill 一键部署到本机 AI 客户端，请直接使用仓库根目录 `install.bat` / `install.ps1` / `install.sh`；下方 `init_habits_repo.py` 用于独立初始化或升级个人自管的多端规则同步仓。

1. **初始化 v2.3.0 规则骨架**（在仓库根目录执行；若已全局安装则将 `skills/...` 替换为 `~/.agents/skills/...`；已有实例仅升级核心脚本可传 `--upgrade-scripts`）：
   ```bash
   python skills/cross-agent-rules-sync/scripts/init_habits_repo.py --dest "<目标规则根目录>"
   python skills/cross-agent-rules-sync/scripts/init_habits_repo.py --dest "<已有规则根目录>" --upgrade-scripts
   ```
2. **填写本机配置**：
   - 复制 `config.example.json` 为 `config.json`，按需填写 `rules_root`、`backup_root`（建议指向非系统盘）、`canary_target`、`pointer_targets`、`summary_sources`、`marker_targets`、`foreign_markers`、`max_backups`（默认 `4`）。
   - 如需调整常驻核心底线，编辑 `core_rules.json` 后运行 `python "<目标规则根目录>/scripts/sync.py" --render-rules` 同步中英文受控片段；如需扩展垂直领域，复制 `rules/topic.example.md` 挂载至 `rules/00-INDEX.md`。
3. **自检、金丝雀同步与体检**：
   ```bash
   python "<目标规则根目录>/scripts/selftest.py"
   python "<目标规则根目录>/scripts/sync.py" --check
   python "<目标规则根目录>/scripts/sync.py" --canary
   python "<目标规则根目录>/scripts/sync.py"
   python "<目标规则根目录>/scripts/health_check.py" --strict
   ```
4. **增量校验、会话基线快照、命令硬门禁与外发脱敏门禁**：
   ```bash
   python "<目标规则根目录>/scripts/verify_delta.py" --save-baseline ".git/.verify-delta-baseline.json"
   python "<目标规则根目录>/scripts/verify_delta.py" --baseline ".git/.verify-delta-baseline.json" --check-stubs --state-file ".git/.verify-delta-state.json" --max-blocks 3
   python "<目标规则根目录>/scripts/command_guard.py" --check-cmd "git push --force origin main"
   python skills/cross-agent-rules-sync/scripts/distill_check.py "<待外发目录或.zip>" --words "<本地敏感词表.txt>" --git-commits 5
   ```
   - `command_guard.py` 默认已开启守卫脚本目录自保禁写与熔断器状态文件保护，如需开发调试请通过外部终端配合 `--disable-flag` 临时放行。
   - `distill_check.py` 严格三态：`CLEAN=0`、`FINDINGS=1`、`INCOMPLETE=2`（空目录、缺文件或解码失败均非零阻断）。

## 随包文件

- 骨架与治理说明：[references/architecture-and-distillation.md](./references/architecture-and-distillation.md)
- 初始化与升级脚本：[init_habits_repo.py](./scripts/init_habits_repo.py)（支持 `--upgrade-scripts`）
- 8 个核心脚本（部署至 `<目标规则根目录>/scripts/`）：[sync.py](./scripts/sync.py)、[health_check.py](./scripts/health_check.py)、[audit_refs.py](./scripts/audit_refs.py)、[distill_check.py](./scripts/distill_check.py)、[verify_delta.py](./scripts/verify_delta.py)、[command_guard.py](./scripts/command_guard.py)、[livefacts.py](./scripts/livefacts.py)、[selftest.py](./scripts/selftest.py)
- v2.3.0 通用骨架模板：[resources/](./resources/)（`core_rules.json`、`core_rules_snippet.md`、`core_rules_snippet.en.md`、`SYMPTOM-INDEX.md`、`HANDOFF.template.md`、`config.example.json`、`rules/{00-INDEX,A,B,C,D,topic.example}.md`、`evals/{E1-E5-rubric.md,guard_fixtures.json}`、`summaries/agent.example.md`、`archive/incidents/README.md`）
