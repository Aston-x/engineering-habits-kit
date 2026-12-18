---
name: cross-agent-rules-sync
description: >-
  当用户希望把个人或团队工程规则统一同步到多个 AI 编程工具（如 Antigravity、Codex、
  Claude Code、OpenCode、Kimi 等），搭建「单一权威规则源 + 路由索引 + 活事实快照注入 +
  死引用审计」，或者将包含本机路径与个人隐私的规则体系脱敏蒸馏以便对外分享时使用此技能。
  Use when bootstrapping a cross-agent single source of truth for rules, syncing
  AGENTS.md/GEMINI.md/MEMORY.md targets with live snapshot injection, auditing stale
  path references, or distilling/sanitizing local rules for public release.
---

# 跨 AI 工具规则单一源搭建与脱敏蒸馏

用于把多 AI 工具规则集中到同一目录，并完成跨工具同步、失效路径检查与脱敏整理。

> 注：若只是在当前编码或排障任务中遵循工程纪律，无需触发本技能；本技能专用于**搭建、同步、审计或脱敏分发**规则库。

## 快速上手流程

### 场景 A：在新机器/团队目录初始化一套规则同步库
1. **选择存放规则的根目录**（例如 `<数据盘>/ai-habits`），运行一键初始化脚本（不会覆盖已有文件）：
   ```bash
   python ./scripts/init_habits_repo.py --dest "<目标规则根目录>"
   ```
2. **填写环境与配置**：
   - 将目标目录下的 `config.example.json` 复制为 `config.json`，填入真实的 `rules_root` 与各 AI 工具规则路径（`pointer_targets` 推荐用于大多数工具；需要实时环境快照的 CLI 工具配置 `summary_sources`）。
   - 将 `设备画像模板.md` 复制为 `设备画像.md`，按模板填入本机硬件、磁盘用途、端口与代理当前实际状态（此文件仅本机使用，切勿外发）。
3. **自检并执行首轮同步**：
   ```bash
   python "<目标规则根目录>/sync.py" --check
   python "<目标规则根目录>/sync.py"
   ```
   - 同步前自动先备份被覆盖的目标文件至 `_backup/last/` 并运行引用审计。若误覆盖，执行 `python "<目标规则根目录>/sync.py" --restore` 一键回退。

### 场景 B：日常维护与解决失效引用（`--audit`）
1. **单一源原则**：任何规则修改只改 `rules/` 对应分块文档并同步更新 `RULES.md` 速查表，严禁直接修改工具目录里自动生成的 `AGENTS.md` / `GEMINI.md`（且严禁在文末追加新章节，应就地归位）。
2. **定期审计死引用**：
   ```bash
   python "<目标规则根目录>/sync.py" --audit
   ```
   - 失效条目多来自用户手工卸载或搬家；发现真实失效直接删掉该条目，不留「已失效」空壳。
   - **沙箱环境变量坑排查**：若在受限沙箱里运行审计且失效列表清一色是 `%APPDATA%` / `%LOCALAPPDATA%` 路径，先在当前终端补齐对应环境变量后重跑一次作为对照组；对照组通过后再带环境变量执行同步，不要盲目加 `--no-audit`。

### 场景 C：将含本机隐私的规则脱敏后外发（蒸馏）
1. **对照三问判定（Q1/Q2/Q3）**：保留「方法论、流程、机制与同步架构」，剥离或用 `<占位符>` 替换所有个人盘符路径、用户名、硬件型号、端口与私人项目名。
2. **执行外发安检门禁**：
   ```bash
   python ./scripts/distill_check.py "<待外发目录>" --words "<本地敏感词表.txt>"
   ```
   - 敏感词表放在外发目录之外（不随产物打包），必须扫描出 `命中 0 条` 才允许分享或开源。

## 架构说明与随包资源

- 架构设计、三种同步模式选型、维护细则 `O1~O8` 与蒸馏规则全解：[规则治理与脱敏架构手册](./references/architecture-and-distillation.md)
- 一键初始化脚本：[init_habits_repo.py](./scripts/init_habits_repo.py)
- 同步主脚本 / 引用审计 / 活事实采集 / 脱敏校验：[sync.py](./scripts/sync.py)、[audit_refs.py](./scripts/audit_refs.py)、[livefacts.py](./scripts/livefacts.py)、[distill_check.py](./scripts/distill_check.py)
- 脱敏规则与配置模板集：[resources/](./resources/)
