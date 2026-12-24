# 模块 D：规则治理、脱敏门禁与分发

> 触发场景：规则同步、死引用审计、脱敏外发、打包发布、安装第三方插件或维护公开仓。

## 单一源与受控区块同步 {#sync-and-markers}

- **一核多适配**：`core_rules_snippet.md` 与 `rules/` 为唯一权威源，各宿主入口与派生速查表 `INDEX-DIGEST.md` 由 `scripts/sync.py` 生成，禁止手改生成物。
- **同体系单标记与跨体系互斥**：本体系内部统一使用 `<!-- CORE-RULES-SYNC-BEGIN -->` / `<!-- CORE-RULES-SYNC-END -->`；通过 `adopt_markers` 平滑接管自家安装器写入的初始块（`BEGIN: engineering-habits-core`），同时保留 `foreign_markers` 互斥跳过外部托管块。
- **原子写、金丝雀与备份轮转**：写入一律走临时文件 + `os.replace`；支持 `--canary` 先同步单个主力宿主核验无误再推其余；备份目录支持外置重定向（保护紧缺系统盘），按 `max_backups` 轮转并保留 `last` 一键回退。
- **安装覆盖只移不删**：更新已有技能或插件目录前，先将旧目录移动至备份目录并校验非空，再写入新内容；失败时保留备份并打印恢复命令，禁止无备份 `rm -rf`。

## 脱敏发布门禁 {#distill-gate}

- **三态 fail-closed**：`distill_check.py` 严格区分 `CLEAN`（exit `0`）/ `FINDINGS`（exit `1`）/ `INCOMPLETE`（exit `2`）；目标不存在、扫描文件数为 0、任一文件不可读或解码失败一律返回 `INCOMPLETE`。
- **零宽松豁免**：禁止跳过全部注释行、禁止整文件豁免 `README.md`、禁止同行含尖括号就整段跳过；仅精确豁免已知占位符 token；路径白名单必须使用 `commonpath` / `is_relative_to` 边界校验。
- **全范围覆盖**：密钥正则须覆盖 `ghp_`、`github_pat_`、`AKIA`、`AIza`、`PRIVATE KEY` 等常见凭据及 Windows/Unix/GitBash 主目录；扩展名覆盖 `.js/.ts/.env/.ini/.cfg/.xml/.pem/.key` 并拦截二进制密钥与数据库容器；发布前同时扫描打包产物（如 `.zip` 包内条目）与待发布 Git 历史（`distill_check.py --git-commits <N>`）。

## 引用审计与体检 {#audit-and-health}

- **双平台引用审计**：`audit_refs.py` 须同时识别 Windows 盘符、`%ENV%` 展开路径与 POSIX 路径；按词法区间跳过示例（非整行跳过）；不得截断带点目录名；找不到规则目标时必须报错，禁止静默报「0 条正常」。
- **体检硬门禁**：`health_check.py` 检查 UTF-8 无 BOM + 纯 LF、零 NUL/U+FFFD、35/10/80 行预算、红线空白归一化哈希、真实 Markdown 标题锚点与引用有效性。

## 供应链与双端同源 {#supply-chain}

- **单一数据源**：安装脚本（`.ps1` / `.sh`）与 MCP 服务端共用同一份 JSON 目录清单，禁止双端硬编码镜像前缀或插件 URL。
- **分级锁定与镜像边界**：`npx` 锁精确版本，高风险/补丁类 Git 插件锁 commit SHA 并在安装后核对 `HEAD`，高频辅助插件可锁 tag 或提供显式升级开关；第三方镜像仅作只拉不推的中转信任边界，默认走官方直连。
- **本地服务纵深防御**：MCP 工具入口须校验参数类型、`path.relative()` 目录边界、限制外部覆盖环境变量、汇总真实成功/失败数，并返回协议规定的错误码（如 JSON-RPC `-32700`）。
