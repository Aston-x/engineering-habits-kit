# engineering-habits-kit

English | [简体中文](README.zh-CN.md) | [Interactive Portal (GitHub Pages)](https://aston-x.github.io/engineering-habits-kit/) | [Hook Setup Guide](docs/hook-setup.md) | [Known Boundaries](tests/security_guard/KNOWN_BOUNDARIES.md)

[![Cross-Platform CI](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/ci.yml)
[![Pages Deploy](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/pages.yml/badge.svg)](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/pages.yml)
[![Release](https://img.shields.io/github/v/release/Aston-x/engineering-habits-kit?color=c99a4a)](https://github.com/Aston-x/engineering-habits-kit/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Verifiable execution constraints, fail-closed command/path guardrails, diff-scoped anti-stub verification, and single-source rule synchronization for AI coding agents.**

Current version: **v2.3.0** · Pure Python 3 standard library · Reusable cross-agent backbone only (no host-specific plugins or personal style rules).

> **5 questions this README answers in 30 seconds:**
> [1. Why agent rules fail](#1-why-agent-rules-fail) · [2. Why naive hooks aren't enough](#2-why-naive-hooks-arent-enough) · [3. How EH-kit enforces constraints](#3-how-eh-kit-enforces-constraints) · [4. Independent verification](#4-independent-verification) · [5. What remains unsolved](#5-what-remains-unsolved-honest-boundaries)

---

## 1. Why Agent Rules Fail

`AGENTS.md`, `GEMINI.md`, and system prompts are **advisory text**, not execution boundaries. In real coding sessions they break down predictably:

- **Attention decay over long contexts**: As logs, diffs, and tool outputs accumulate, baseline rules drift out of effective focus.
- **Stub and placeholder delivery**: Under complex tasks, models quietly pass off `pass` / `...` / `raise NotImplementedError` bodies or untracked `TODO` comments as completed work.
- **Circuit-breaker evasion**: When a verification check fails repeatedly, an agent can switch files to reset naive counters, ignore malformed state files, or retry blindly past a 3-strike limit.
- **Silent multi-tool drift**: Maintaining separate Markdown copies across Codex, Cursor, OpenCode, Windsurf, Antigravity, and other clients guarantees that English rules, Chinese rules, and synced snippets diverge over time.

## 2. Why Naive Hooks Aren't Enough

Attaching a quick keyword regex script to a tool hook leaves four structural gaps:

- **Cross-platform shell & path bypasses**: Simple pattern filters miss Windows `cmd /c` / single `&` chaining, PowerShell `-EncodedCommand` abbreviations (`-ec` / `-en`), POSIX `sh -c` / `$(...)` / backticks / quote concatenation (`'r''m'`), opaque decode pipes (`base64 -d | sh`), absolute shell paths (`/bin/sh`, `C:\Windows\System32\cmd.exe`), path traversal (`/tmp/../etc`), Windows `\\?\` prefixes, and NTFS `::$DATA` alternate data streams.
- **Command-only blind spot**: Blocking `rm -rf /` does nothing to catch incomplete stub implementations or broken syntax introduced in the current diff.
- **No self-protection**: Without explicit guardrails, an agent can delete or overwrite the circuit-breaker state file (`rm -f .git/.verify-delta-state.json`) or invoke `--reset-breaker` itself to unlock a halted session.
- **Host fail-open & configuration fragmentation**: External hooks can fail open when a host ignores timeouts or crashes, and ad-hoc scripts rarely survive across multiple agent clients without drift.

## 3. How EH-kit Enforces Constraints

EH-kit pairs advisory rules with **four coordinated, testable layers** built strictly on the Python standard library:

1. **Single-Source Rule Sync (Anti-Drift)**
   - [core_rules.json](skills/cross-agent-rules-sync/resources/core_rules.json) is the single structured source for **9 Core Rules** (`R01`–`R09`), a **4-point cross-model independent review** spec (`REV01`–`REV04`), and **4 Core Skills** (`cross-agent-rules-sync`, `runtime-evidence-debugging`, `windows-agent-pitfalls`, `safe-engineering-verification`).
   - `sync.py --render-rules` deterministically generates [AGENTS.core.en.md](standalone-rules/AGENTS.core.en.md), [AGENTS.core.md](standalone-rules/AGENTS.core.md), and bilingual controlled snippets (`core_rules_snippet.md` / `core_rules_snippet.en.md`). Multi-agent installers (`install.bat` / `install.ps1` / `install.sh` with `--lang auto|en|zh`) deploy from [agents-map.json](agents-map.json) with backup rotation (latest 4) and transactional rollback.
2. **Fail-Closed Command/Path Guard & Breaker Self-Protection (`command_guard.py`)**
   - Hard-denies (`deny`, CLI exit `2`) high-risk system/credential path writes, Windows `\\?\` / `\\.\` / `::$DATA` / Junction escapes, cross-platform nested shells, decode-to-shell pipes (`base64 -d | sh`), remote default-branch force-push/deletion (`+HEAD:main`, `-uf`, `--delete main`), and any attempt to tamper with breaker state files or invoke `verify_delta.py --reset-breaker`.
   - Applies tiered human-approval blocking (`force_ask`, CLI exit `1`) to local destructive Git commands (`git reset --hard`, `git clean -fdx`) and dynamic execution (`iex`, `-EncodedCommand`); pass `--ask-mode deny` in unattended runs to escalate to hard deny.
   - Fails closed (`deny`) on empty stdin, malformed JSON, non-object payloads, or empty/NUL write paths.
3. **Diff-Scoped Anti-Stub Gate & Persistent Bucketed Breaker (`verify_delta.py`)**
   - `--save-baseline` / `--baseline` filters pre-existing dirty files fail-closed; `--check-stubs` inspects only added `git diff` lines via AST and tokenizer (exempting legitimate typing `...`, `Protocol`/`@overload`, and tracked tags like `TODO(#123)`).
   - Tracks per-signature failure buckets plus a global cap (`total_blocks >= effective_limit * 3`) so alternating errors across files cannot perpetually reset the counter; corrupt, empty (`{}`), or schema-incomplete breaker state files latch fail-closed (`exit 3`) without deleting state.
4. **Full-Repository Consistency Gate (`scripts/check_consistency.py`)**
   - Enforces 6 automated invariants in CI across Windows and Ubuntu: `VERSION` alignment, single-source EN/ZH rule hashes & IDs, skill inventory & frontmatter, 13-agent manifest parity, test count / boundary doc accuracy & zero broken relative links, plus `health_check.py --strict`, `check_text_integrity.py`, and `distill_check.py` compatibility.

## 4. Independent Verification

You do not need to trust the README—run two standalone commands from the repository root (zero network calls, zero third-party dependencies, decoupled from installers):

```bash
python tests/security_guard/run_security_regression.py
python scripts/check_consistency.py
```

### Captured Output (Windows `win32`, Python 3.11.7)

![Core Security Guard Regression Summary (163/163 passed)](docs/assets/security-regression-terminal.png)

```text
Platform: win32 (os.name=nt, Python 3.11.7)
=== Core Security Guard Regression Summary ===
Category                              Total  Passed  Failed  Skipped
---------------------------------------------------------------------
Positive Allow (Anti-FP)                 25      25       0        0
High-Risk Paths                          20      20       0        0
CMD / PowerShell                         24      24       0        0
POSIX Shell & Nested                     45      45       0        0
Breaker Self-Protection                  23      23       0        0
Fail-Closed Guard Input                   8       8       0        0
Fail-Closed Breaker (verify_delta)       15      15       0        0
Boundary Documentation                    3       3       0        0
---------------------------------------------------------------------
TOTAL                                   163     163       0        0

SECURITY_REGRESSION_OK
```

```text
=== Full-Repository Consistency Gate ===
[PASS] 1. Version Consistency (VERSION=2.3.0)
[PASS] 2. Rules Consistency (EN/ZH Single Source) (9 core (R01-R09) + 4 review (REV01-REV04), sha16 zh=6d439f403f3bbef6 en=1bf4850dd54fefdb)
[PASS] 3. Skills Inventory & Links (4 skills: cross-agent-rules-sync, runtime-evidence-debugging, safe-engineering-verification, windows-agent-pitfalls)
[PASS] 4. Agent Manifest Sync (13 agents synced across map/site/README/installers)
[PASS] 5. Tests, Boundaries & Links (shared_fixtures=58, security_regression=163, relative_links=78)
[PASS] 6. Hygiene Gates Compatibility (health_check --strict + check_text_integrity + distill_check)

CONSISTENCY_GATE_OK (6/6 checks passed)
```

### Sample Direct Guard Checks (Exit Code `2` = Hard Deny)

![Breaker self-protection hard-deny output](docs/assets/breaker-self-protect-deny.png)

```bash
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd "git push --force origin main"
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd "python3 verify_delta.py --state-file .git/.verify-delta-state.json --reset-breaker"
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-path "~/.ssh/id_rsa"
```

```text
{"decision": "deny", "reasons": ["命中默认分支或未限定分支的 git push 强推/删分支硬拒线"]}
{"decision": "deny", "reasons": ["禁止 Agent 自行调用 verify_delta.py --reset-breaker 解除熔断锁存，须由人工在受控护栏之外显式执行"]}
{"decision": "deny", "reasons": ["禁止写入密钥目录 (.ssh): ~/.ssh/id_rsa", "禁止写入私钥/凭据文件 (id_rsa): ~/.ssh/id_rsa"]}
```

> **Test Suite Separation (Never Conflated):**
> - **Independent Security Regression Suite** ([tests/security_guard/](tests/security_guard/)): **163 independent** cases across 8 categories. On Windows all 163 run (`0` skipped); on POSIX CI (`ubuntu-latest`), 162 run (including cross-platform `ntpath` simulation for `\\?\`, `::$DATA`, and Windows system paths) and 1 Windows-only OS Directory Junction case is explicitly reported as `Skipped` (see [KNOWN_BOUNDARIES.md](tests/security_guard/KNOWN_BOUNDARIES.md)).
> - **Core Toolchain Self-Test** (`skills/cross-agent-rules-sync/scripts/selftest.py`): **58 shared** guard fixtures (`evals/guard_fixtures.json`) plus end-to-end tests for `sync.py`, `distill_check.py`, `audit_refs.py`, `health_check.py`, `verify_delta.py`, and `livefacts.py`.

### Quick Install & 1-Minute Verification

Use the [Interactive Install Command Builder](https://aston-x.github.io/engineering-habits-kit/#install) or run from a cloned repository (`-Lang en` / `--lang en` installs `AGENTS.core.en.md`; `zh` installs `AGENTS.core.md`; default `auto` follows system locale):

```bat
:: Windows (CMD / PowerShell)
git clone https://github.com/Aston-x/engineering-habits-kit.git && cd engineering-habits-kit
install.bat -DryRun -Lang en
install.bat -Lang en
```

```bash
# macOS / Linux / Git Bash
git clone https://github.com/Aston-x/engineering-habits-kit.git && cd engineering-habits-kit
bash install.sh --dry-run --lang en
bash install.sh --lang en
```

After cloning or installing, run the 1-minute verification:

```bash
python3 -V >/dev/null 2>&1 && PY=python3 || PY=python
"$PY" skills/cross-agent-rules-sync/scripts/sync.py --check
"$PY" skills/cross-agent-rules-sync/scripts/health_check.py --strict
"$PY" tests/security_guard/run_security_regression.py
```

Full installer parameters (`--agents`, `--home`, `--keep-sync-managed`, `-Elevate`) are documented in [docs/agents-commands.md](docs/agents-commands.md) ([中文版](docs/china-agents-commands.md)).

## 5. What Remains Unsolved (Honest Boundaries)

Static application-layer guardrails **do not replace an OS sandbox or host-level enforcement**. All 9 known application-layer boundaries are documented explicitly in [tests/security_guard/KNOWN_BOUNDARIES.md](tests/security_guard/KNOWN_BOUNDARIES.md):

| Boundary Category | What EH-kit Cannot Guarantee Alone | Required Mitigation |
| :--- | :--- | :--- |
| **OS Sandbox Bypass** | Destructive logic hidden inside custom scripts/binaries (`./helper.py`, `node task.mjs`), dynamic runtime string assembly (`a=r; b=m; $a$b -rf /`, inline `python -c` / `node -e`), dynamic stdin fed into non-recursive commands (`find /etc -type f \| xargs rm -f`), filesystem TOCTOU races/hard links, and unregistered destructive CLIs (`docker run -v /:/host`). | OS-level isolation (containers, AppContainer/Job Objects, Landlock/AppArmor, read-only bind mounts, least-privilege OS accounts). |
| **Host Hook Wiring & Fail-Open** | Installers **never edit private client hook configs by default**; tools, terminals, MCP servers, or subagents outside a registered PreToolUse hook are unobserved; if a host defaults to **fail-open** when an external hook times out or crashes, `command_guard.py` cannot override the host. | Wire hooks explicitly via [docs/hook-setup.md](docs/hook-setup.md), test host timeout/crash behavior, and use `--ask-mode deny` in unattended sessions. |
| **Policy Scope & Custom Names** | `git reset --hard` and `git clean -fdx` default to `force_ask` (human approval) rather than unconditional `deny`; non-force overwrites (`git checkout -- <file>`) are outside hard-deny; arbitrary custom `--state-file` filenames not registered via `--breaker-state-file` cannot be distinguished from normal JSON files. | Pass `--ask-mode deny` and `--breaker-state-file <path>` when strict enforcement is required. |
| **Installer & CI Scope** | Installer symlink/reparse-point rollback protects individual target skill subdirectories, not the parent `skills` container directory. GitHub Actions CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs automatically on **Windows (`windows-latest`) and Ubuntu (`ubuntu-latest`)**; macOS relies on POSIX-compatible shell design and is not in the automated CI matrix. | Verify parent directory permissions before install; run `tests/security_guard/run_security_regression.py` locally on macOS. |

---

## Supported Agents (`agents-map.json`)

Auto-detection requires at least one real marker file/non-empty directory (`probePaths`), executable on `PATH` (`probeCmds`), or non-empty config directory (`probeNonEmptyDir`)—empty directories never trigger false positives. Customize entries freely in [agents-map.json](agents-map.json).

| Agent ID | Name | Rule Mode | Rule Target | Skill Directory |
| :--- | :--- | :---: | :--- | :--- |
| `antigravity` | Antigravity | `marker` | `.gemini/GEMINI.md` | `.agents/skills` |
| `codex` | Codex | `marker` | `.codex/AGENTS.md` | `.codex/skills` |
| `opencode` | OpenCode | `marker` | `.config/opencode/AGENTS.md` | `.config/opencode/skills` |
| `kimi` | Kimi Code | `marker` | `.kimi-code/AGENTS.md` | `.kimi-code/skills` |
| `dsh` | DeepSeek Harness | `marker` | `$DSH_HOME/AGENTS.md` (`~/.dsh/`) | `$DSH_HOME/skills` |
| `qoder` | Qoder CN | `standalone` | `.qoder-cn/rules/00-engineering-habits.md` | `.qoder-cn/skills` |
| `workbuddy` | WorkBuddy | `marker` | `.workbuddy/MEMORY.md` | `.workbuddy/skills` |
| `doubao` | Doubao Desktop | `marker` | `Doubao/AGENTS.md` | `Doubao/skills` |
| `minimax` | MiniMax Code | `marker` | `.minimax/AGENTS.md` | `.minimax/skills` |
| `zcode` | ZCode | `marker` | `.zcode/AGENTS.md` | `.zcode/skills` |
| `trae` | Trae / Trae CN | `standalone` | `.trae-cn/rules/00-engineering-habits.md` | `.trae-cn/skills` |
| `cursor` | Cursor | `standalone` | `.cursor/rules/00-engineering-habits.mdc` | `.cursor/skills` |
| `windsurf` | Windsurf | `marker` | `.codeium/windsurf/memories/global_rules.md` | `.codeium/windsurf/skills` |

<details>
<summary><strong>Repository Structure &amp; Core Skill Inventory</strong></summary>

```text
.
├── VERSION                    # Single version source (2.3.0)
├── README.md / README.zh-CN.md # English primary & Simplified Chinese README
├── .github/workflows/         # Cross-platform CI, Tag Release, and GitHub Pages workflows
├── site/                      # Zero-build bilingual static portal (GitHub Pages)
├── standalone-rules/          # 9 core rules (R01-R09) & 4 review rules (REV01-REV04), rendered from core_rules.json
├── skills/                    # 4 core skills, CLI scripts, core_rules.json & 58 shared fixtures
├── tests/security_guard/      # Independent core security guard regression suite (163 cases) & KNOWN_BOUNDARIES.md
├── scripts/                   # Consistency gate (check_consistency.py) & reproducible packager (package_release.py)
├── docs/                      # Hook integration guide (hook-setup.md) & CLI/agent references (EN / ZH)
├── agents-map.json            # Externalized 13-agent probe & path manifest
├── install.bat / install.ps1  # Windows installers (-Lang auto|en|zh)
└── install.sh                 # macOS / Linux / Git Bash installer (--lang auto|en|zh)
```

- `cross-agent-rules-sync`: Single-source rules sync, controlled marker blocks, backup rotation, fail-closed sanitization gate, `command_guard.py`, `verify_delta.py`, and self-test suite.
- `runtime-evidence-debugging`: Service health forensics, network/proxy layered diagnostics, process liveness checks, and control-group verification.
- `windows-agent-pitfalls`: Windows encoding/line endings (BOM/CRLF/LF), shell alias/pipe pitfalls, Junction/venv handling, and SQLite WAL safety.
- `safe-engineering-verification`: Real exit-code verification, zero-pollution test isolation, path boundary validation, and multi-agent single-writer hygiene.

</details>

## Changelog

<details>
<summary><strong>View release history (v2.3.0 / v2.2.0 / v2.1.3 / v2.1.2)</strong></summary>

### v2.3.0

- **Hardened core guard & circuit breaker (`command_guard.py` / `verify_delta.py`)**: Closed fail-open breaker paths (corrupt/empty-object state files, missing `--files`, alternating-file counter resets, and out-of-repo `--check-stubs` skips), added cross-platform CMD/PowerShell/POSIX nested/decode-pipe/redirection/batch-executor blocking, and enforced breaker self-protection against state tampering and in-band `--reset-breaker`.
- **Independent security regression & honest boundaries**: Added standalone stdlib suite [tests/security_guard/](tests/security_guard/) (163 cases across 8 categories), documented 9 explicit application-layer boundaries in [KNOWN_BOUNDARIES.md](tests/security_guard/KNOWN_BOUNDARIES.md), and added generic hook integration guide [docs/hook-setup.md](docs/hook-setup.md).
- **Single-source bilingual rules & full-repo consistency gate**: Established `core_rules.json` (`R01`–`R09` + `REV01`–`REV04`) with deterministic `sync.py --render-rules` generation, cleaned legacy references, and added CI-enforced 6-pillar gate `scripts/check_consistency.py`.

### v2.2.0

- **Internationalized documentation & rules**: Promoted English [README.md](README.md) as primary with full Simplified Chinese [README.zh-CN.md](README.zh-CN.md), added English baseline rules ([standalone-rules/AGENTS.core.en.md](standalone-rules/AGENTS.core.en.md)) and English CLI guide ([docs/agents-commands.md](docs/agents-commands.md)).
- **Bilingual zero-build web portal**: Added [site/](site/) static frontend (EN / 简体中文 switcher, light/dark themes, interactive 13-agent install command builder, `command_guard.py` rule explorer, and security boundaries reference) with SHA-pinned GitHub Pages workflow ([`.github/workflows/pages.yml`](.github/workflows/pages.yml)).
- **Locale-aware bilingual installers**: Added `-Lang auto|en|zh` (`install.ps1`) and `--lang auto|en|zh` (`install.sh`) to switch both CLI output/help language and installed core rules (`AGENTS.core.en.md` vs `AGENTS.core.md`).
- **Pre-confirmation 3-line explanation rule**: Hardened rule `R03` to require explaining in 3 plain lines what will run, which paths are affected, and whether it is reversible before triggering any permission confirmation.

### v2.1.3

- Added rule #9 (anti-stub complete delivery) and a 4-point cross-model independent review spec in `standalone-rules/AGENTS.core.md`.
- Added `--save-baseline` / `--baseline` (fail-closed) and `--check-stubs` (diff added-lines AST/comment gate) to `verify_delta.py`.
- Switched `command_guard.py` stdin reading to binary UTF-8 decoding (`sys.stdin.buffer`) to prevent Windows GBK pipe corruption, while keeping `ntpath` POSIX symmetry for Windows drive paths.

### v2.1.2

- Trimmed non-core host-specific plugins/UI (`antigravity-plugin/`, `mcp/`, `plugins-portal/`, `plugins-catalog.json`, `scripts/open_plugin_selector.py`) and personal preference templates.
- Introduced root `VERSION` as the single version source while preserving all `v2.1.1` path normalization, NTFS ADS/Junction resolution, and guard self-protection fixes.

</details>

## License & Notes

Released under the [MIT License](LICENSE). Personally maintained; compatibility across all OS versions, terminals, and AI coding agent releases is not guaranteed. Please submit bug reports or suggestions via [GitHub Issues](https://github.com/Aston-x/engineering-habits-kit/issues).
