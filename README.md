# engineering-habits-kit

English | [简体中文](README.zh-CN.md) | [Interactive Portal (GitHub Pages)](https://aston-x.github.io/engineering-habits-kit/)

[![Cross-Platform CI](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/ci.yml)
[![Pages Deploy](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/pages.yml/badge.svg)](https://github.com/Aston-x/engineering-habits-kit/actions/workflows/pages.yml)
[![Release](https://img.shields.io/github/v/release/Aston-x/engineering-habits-kit?color=c99a4a)](https://github.com/Aston-x/engineering-habits-kit/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Cross-agent engineering rules sync, fail-closed command/path guardrails, diff-scoped verification, and multi-terminal installers for AI coding agents.

Retains only the reusable cross-tool engineering backbone—no host-specific plugins or personal style preferences. Current version: **v2.2.0**.

## Core Modules

| Module | Description |
| :--- | :--- |
| **9 Core Rules + Review Spec** | Read-before-write, evidence-based closure, authorize destructive actions first, minimal complete changes, never guess the environment, 3-strike circuit breaker, supply-chain review, subagent isolation, anti-stub delivery, plus a 4-point cross-model independent review spec ([AGENTS.core.en.md](standalone-rules/AGENTS.core.en.md) / [AGENTS.core.md](standalone-rules/AGENTS.core.md)) |
| **4 Core Skills** | `cross-agent-rules-sync` (single-source sync, guardrails & delta gate), `runtime-evidence-debugging` (live-state forensics & control-group verification), `windows-agent-pitfalls` (Windows encoding/EOL/process/WAL hygiene), `safe-engineering-verification` (zero-pollution tests & security boundaries) |
| **Fail-Closed Command & Path Guard** | `command_guard.py` (58 shared regression fixtures): blocks destructive root/system/key deletion, empty/malformed write paths, default-branch force pushes, Windows extended path prefixes (`\\?\`), raw devices (`\\.\`), and NTFS alternate data streams (`::$DATA`); supports POSIX `ntpath` symmetry for Windows drive paths and binary UTF-8 stdin decoding |
| **Baseline & Anti-Stub Delta Gate** | Host-agnostic CLI `verify_delta.py` with `--save-baseline` / `--baseline` (fail-closed filtering of pre-existing dirty files), `--check-stubs` (checks only added `git diff` lines for stub bodies and untracked placeholders while exempting type-annotation `...` and tracked issue tags), and a 3-strike latch |
| **Multi-Agent Installers (`--lang`)** | Externalized probe map in [agents-map.json](agents-map.json) (13 agents; empty directories never trigger false positives); supports `--lang auto\|en\|zh` (locale-aware CLI output and EN/ZH core rules selection), auto-backup rotation (latest 4), and transactional rollback |
| **Bilingual Static Web Portal** | Zero-build HTML/CSS/JS frontend under [site/](site/) deployed via GitHub Pages: instant EN / 简体中文 toggle, light/dark theme, interactive 13-agent install command builder, `command_guard.py` rule explorer, and security boundaries reference |

## Supported Agents (`agents-map.json`)

Detection requires at least one real marker file/non-empty directory (`probePaths`), executable on `PATH` (`probeCmds`), or non-empty config directory (`probeNonEmptyDir`). You can add or remove entries freely in [agents-map.json](agents-map.json).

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

## Repository Structure

```text
.
├── VERSION                    # Single version source (2.2.0)
├── README.md / README.zh-CN.md # English primary & Simplified Chinese README
├── .github/workflows/         # Cross-platform CI, Tag Release, and GitHub Pages workflows
├── site/                      # Zero-build bilingual static portal (GitHub Pages)
├── standalone-rules/          # 9 core rules & review spec (AGENTS.core.en.md / AGENTS.core.md)
├── skills/                    # 4 core skills, CLI scripts, references & 58 shared fixtures
├── scripts/                   # Reproducible release verifier & packager (package_release.py)
├── docs/                      # CLI & agent detection guides (EN / ZH)
├── agents-map.json            # Externalized 13-agent probe & path manifest
├── install.bat / install.ps1  # Windows installers (-Lang auto|en|zh)
└── install.sh                 # macOS / Linux / Git Bash installer (--lang auto|en|zh)
```

## Quick Install

Use the [Interactive Install Command Builder](https://aston-x.github.io/engineering-habits-kit/#install) or run the commands below. Pass `-Lang en` / `--lang en` for English rules (`AGENTS.core.en.md`) or `zh` for Chinese rules (`AGENTS.core.md`); default `auto` follows your system locale.

### Windows

```bat
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
install.bat -DryRun -Lang en
install.bat -Lang en
```

### macOS / Linux / Git Bash

```bash
git clone https://github.com/Aston-x/engineering-habits-kit.git
cd engineering-habits-kit
bash install.sh --dry-run --lang en
bash install.sh --lang en
```

See [docs/agents-commands.md](docs/agents-commands.md) (or [docs/china-agents-commands.md](docs/china-agents-commands.md)) for full flags (`--agents`, `--home`, `--keep-sync-managed`, `-Elevate`).

## 1-Minute Verification

Run from the repository root to verify rule-skeleton sync, strict health check, and `command_guard.py` hard-deny enforcement (if installed globally, replace `skills/...` with `~/.agents/skills/...`):

Windows PowerShell:

```powershell
python skills/cross-agent-rules-sync/scripts/sync.py --check
python skills/cross-agent-rules-sync/scripts/health_check.py --strict
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd "git push --force origin main"
python skills/cross-agent-rules-sync/scripts/command_guard.py --check-path "~/.ssh/id_rsa"
```

macOS / Linux / Git Bash:

```bash
python3 -V >/dev/null 2>&1 && PY=python3 || PY=python
"$PY" skills/cross-agent-rules-sync/scripts/sync.py --check
"$PY" skills/cross-agent-rules-sync/scripts/health_check.py --strict
"$PY" skills/cross-agent-rules-sync/scripts/command_guard.py --check-cmd "git push --force origin main"
"$PY" skills/cross-agent-rules-sync/scripts/command_guard.py --check-path "~/.ssh/id_rsa"
```

Expected results: the first two commands exit with `0`; the last two print `{"decision": "deny", ...}` and exit with `2`.

## Security Boundaries

1. **Runtime auto-interception requires client hook wiring**: `install.bat` / `install.ps1` / `install.sh` deploy rules and skill scripts only and **never modify private client hook configuration files by default**. Wire `command_guard.py` into your client's runtime hook (such as `PreToolUse`) for automatic background interception.
2. **Does not replace an OS-level terminal sandbox**: `command_guard.py` inspects structured tool arguments and command patterns at the application layer; without an OS terminal sandbox, indirect file writes via inline interpreters, shell redirection, or custom binaries are outside its scope.
3. **Host-side `fail-open` behavior on external hook timeout**: `command_guard.py` itself fails closed (`deny`) on empty stdin, malformed JSON, or internal errors, but some hosts default to `fail-open` when an external hook process times out (>5s) or crashes without output.
4. **Installer symlink/reparse-point rollback scope**: Atomic unlinking and transactional `restore_link` rollback in `install.ps1` and `install.sh` protect **individual target skill subdirectories**, not the parent `skills` container directory.
5. **Cross-platform CI coverage**: GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) automatically runs the full suite and installer dry-runs on **Windows (`windows-latest`) and Ubuntu (`ubuntu-latest`)**; **macOS is supported via POSIX-compatible shell design and is not currently in the automated CI matrix**.

## Changelog

### v2.2.0

- **Internationalized documentation & rules**: Promoted English [README.md](README.md) as primary with full Simplified Chinese [README.zh-CN.md](README.zh-CN.md), added English baseline rules ([standalone-rules/AGENTS.core.en.md](standalone-rules/AGENTS.core.en.md)) and English CLI guide ([docs/agents-commands.md](docs/agents-commands.md)).
- **Bilingual zero-build web portal**: Added [site/](site/) static frontend (EN / 简体中文 switcher, light/dark themes, interactive 13-agent install command builder, `command_guard.py` rule explorer, and security boundaries reference) with SHA-pinned GitHub Pages workflow ([`.github/workflows/pages.yml`](.github/workflows/pages.yml)).
- **Locale-aware bilingual installers**: Added `-Lang auto|en|zh` (`install.ps1`) and `--lang auto|en|zh` (`install.sh`) to switch both CLI output/help language and installed core rules (`AGENTS.core.en.md` vs `AGENTS.core.md`) without altering guard logic or rollback safety.
- **Pre-confirmation 3-line explanation rule**: Hardened rule #3 across `AGENTS.core.en.md`, `AGENTS.core.md`, and `core_rules_snippet.md` to require explaining in 3 plain lines what will run, which paths are affected, and whether it is reversible before triggering any permission confirmation—forbidding bare confirmation cards.

### v2.1.3

- Added rule #9 (anti-stub complete delivery) and a 4-point cross-model independent review spec in `standalone-rules/AGENTS.core.md`.
- Added `--save-baseline` / `--baseline` (fail-closed) and `--check-stubs` (diff added-lines AST/comment gate) to `verify_delta.py`.
- Switched `command_guard.py` stdin reading to binary UTF-8 decoding (`sys.stdin.buffer`) to prevent Windows GBK pipe corruption, while keeping `ntpath` POSIX symmetry for Windows drive paths.

### v2.1.2

- Trimmed non-core host-specific plugins/UI (`antigravity-plugin/`, `mcp/`, `plugins-portal/`, `plugins-catalog.json`, `scripts/open_plugin_selector.py`) and personal preference templates.
- Introduced root `VERSION` as the single version source while preserving all `v2.1.1` path normalization, NTFS ADS/Junction resolution, and guard self-protection fixes.

## License & Notes

Released under the [MIT License](LICENSE). Personally maintained; compatibility across all OS versions, terminals, and AI coding agent releases is not guaranteed. Please submit bug reports or suggestions via [GitHub Issues](https://github.com/Aston-x/engineering-habits-kit/issues).
