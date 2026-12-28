# Agent Detection & Installer Command Reference

English | [简体中文](china-agents-commands.md)

Repository: `https://github.com/Aston-x/engineering-habits-kit.git`

## 1. Terminal Preview & Install Commands

Run a read-only dry-run first to inspect detected agents and target paths before modifying files:

Windows CMD:

```bat
install.bat -DryRun -Lang en
install.bat -Lang en
```

Windows PowerShell:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -DryRun -Lang en
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Lang en
```

Git Bash / macOS / Linux:

```bash
bash install.sh --dry-run --lang en
bash install.sh --lang en
```

## 2. Common Parameters

Both installers accept `-DryRun` / `--dry-run`, `-Agents` / `--agents`, `-Lang` / `--lang`, `-HomeOverride` / `--home`, and `-KeepSyncManaged` / `--keep-sync-managed`:

| Parameter | Values | Behavior |
| :--- | :--- | :--- |
| `-Lang` / `--lang` | `auto` (default), `en`, `zh` | Selects installer CLI language and baseline rules file (`AGENTS.core.en.md` for `en`, `AGENTS.core.md` for `zh`). `auto` detects system locale (`zh*` -> `zh`, otherwise `en`). |
| `-DryRun` / `--dry-run` | flag | Preview detected agents, target paths, and legacy cleanup candidates without modifying files. |
| `-Agents` / `--agents` | `auto` (default), `all`, or comma-separated IDs (e.g., `codex,opencode,cursor`) | Restrict installation to specific agents defined in `agents-map.json`. |
| `-HomeOverride` / `--home` | `<path>` | Override target user home directory (useful for isolated or sandboxed tests). |
| `-KeepSyncManaged` / `--keep-sync-managed` | flag | Skip rule files containing `CORE-RULES-SYNC-BEGIN` or legacy sync markers instead of replacing managed blocks. |
| `-Elevate` / `--elevate` | flag (Windows only) | Explicitly request UAC elevation; default runs in standard current-user mode. |

Target specific agents:

```bat
install.bat -Agents codex,opencode -Lang en
```

```bash
bash install.sh --agents codex,opencode --lang en
```

## 3. Agent Detection Rules (Externalized Config)

- All 13 agent definitions live in [agents-map.json](../agents-map.json) and can be customized freely.
- Auto-detection requires at least one matching marker file/non-empty directory (`probePaths`), executable command on `PATH` (`probeCmds`), or non-empty config directory (`probeNonEmptyDir`). **An empty directory alone never triggers a false positive.**
- Before overwriting existing rule files or skill directories, backups are written to `~/.ai-habits-kit/backup/<timestamp>/` (rotating to keep the latest 4 snapshots). Failures during installation roll back automatically, including symlink/reparse-point restoration for target skill subdirectories.

## Notes

Personally maintained under the MIT License. Compatibility across all OS versions, terminals, and AI coding agent releases is not guaranteed. Please report issues or suggestions via [GitHub Issues](https://github.com/Aston-x/engineering-habits-kit/issues).
