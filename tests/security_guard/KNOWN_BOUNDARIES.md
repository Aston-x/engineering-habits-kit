# Core Security Guard Coverage & Known Boundaries

> Scope: Application-layer static command/path guard (`skills/cross-agent-rules-sync/scripts/command_guard.py`) and fail-closed delta verifier / 3-strike breaker (`skills/cross-agent-rules-sync/scripts/verify_delta.py`).

## Verification Baseline

- **Command**: `python tests/security_guard/run_security_regression.py` (stdlib-only, offline, decoupled from rule-sync and installer scripts).
- **CI Enforcement**: Executed on both `windows-latest` and `ubuntu-latest` in `.github/workflows/ci.yml`.
- **Category Breakdown (163 total cases)**:

| Category | Total | Cross-Platform Execution Notes |
| :--- | ---: | :--- |
| Positive Allow (Anti-FP) | 25 | All 25 run on both Windows and POSIX. |
| High-Risk Paths | 20 | 19 run on all platforms (including cross-platform `ntpath` simulation for `\\?\`, `::$DATA`, `\\.\PhysicalDrive0`, and Windows system paths on POSIX); 1 OS-level Windows Directory Junction test (`runtime_win_junction_escape_deny`) runs on Windows (`os.name == "nt"`) and is explicitly reported as `Skipped` on POSIX. |
| CMD / PowerShell | 24 | All 24 run on both Windows and POSIX. |
| POSIX Shell & Nested | 45 | All 45 run on both Windows and POSIX. |
| Breaker Self-Protection | 23 | All 23 run on both Windows and POSIX (includes 5 subprocess CLI exit-code assertions verifying `exit 2` on tampering/reset and `exit 0` on normal `verify_delta.py` checks). |
| Fail-Closed Guard Input | 8 | All 8 run on both Windows and POSIX. |
| Fail-Closed Breaker (`verify_delta`) | 15 | All 15 run on both Windows and POSIX. |
| Boundary Documentation | 3 | All 3 run on both Windows and POSIX. |
| **TOTAL** | **163** | **Windows: 163 passed / 0 skipped; POSIX: 162 passed / 1 skipped.** |

---

## 1. Covered Threat Classes (Regression-Verified)

### 1.1 Positive Allow (Anti-False-Positive Guardrails)
- Safe read-only commands (`git status`, `command -v`), safe temp-directory cleanup (`node_modules`, `dist`, `build`, `.venv`, etc. without `..`), single-file deletes (`rm -f`, `Remove-Item -Force`), and safe `git clean -n --exclude=foo` dry-run.
- Normal `verify_delta.py` invocations (without `--reset-breaker`), standalone `base64 -d` decoding not piped to a shell (`echo ... | base64 -d`, `... | grep`), and benign `find -exec wc -l` / `xargs rm -f` pipelines.
- Literal danger strings in `echo` without execution primitives (`echo rm -rf /`), single-quoted command substitution literals (`echo '$(rm -rf /)'`), POSIX arithmetic expansion (`$((1 + 2))`), and normal workspace redirections (`> build.log 2>&1`, `> /dev/null`).
- Normal workspace write paths and sibling prefix paths (`Desktop_safe` not misclassified as `Desktop`).

### 1.2 High-Risk Path & Self-Protection Blocking
- Windows system roots (`C:\Windows`, `Program Files`, `Program Files (x86)`), POSIX system roots (`/etc`, `/usr`, `/var`, `/bin`, `/sbin`, `/lib`, `/boot`, `/root`), and path traversal (`..`) normalization into system roots.
- Credential directories (`.ssh`, `.gnupg`, `.aws`, `.kube`) and private key filenames (`id_rsa`, `id_ed25519`, `authorized_keys`, etc.).
- Windows extended-length device prefixes (`\\?\`, `\\.\`), NTFS Alternate Data Streams (`::$DATA`), raw device namespaces (`\\.\PhysicalDrive0`), and Windows Directory Junction traversal across roots (native OS test on Windows; static `ntpath` simulation for prefix/ADS rules on POSIX).
- Guard script directory self-protection and in-band write blocking against the configured `--disable-flag` file.
- Empty, whitespace-only, quote-only, NUL-byte, or non-string paths rejected fail-closed (`deny`).

### 1.3 Circuit Breaker Self-Protection (`verify_delta.py` Anti-Tampering)
- **State file protection (`deny`, CLI exit code `2`)**: Blocks writing, deleting (including non-recursive single-file `rm`/`del`/`Remove-Item`), overwriting (`>`, `Set-Content`, `tee`, `truncate`), moving/renaming (`mv`/`move`/`Rename-Item`), or replacing (`cp`) breaker state files (`.verify-delta-state.json`, `.verify-delta-state.json.tmp`, `verify-delta-state.json`, `verify_delta_state.json`, NTFS `::$DATA` variants, and custom paths injected via `policy["breaker_state_paths"]` or `--breaker-state-file`).
- **In-band unlock blocking (`deny`, CLI exit code `2`)**: Blocks calling `verify_delta.py --reset-breaker` (including full paths, `python -m`, `argparse` prefix abbreviations such as `--reset`, and nested `bash -c` / `cmd /c` / `pwsh -Command` / `$(...)` wrappers), ensuring latch release can only be executed manually outside the guarded agent boundary.

### 1.4 Windows CMD & PowerShell Blocking
- Nested shell wrappers (both bare and absolute paths such as `C:\Windows\System32\cmd.exe /c`, `C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -Command` / `-EncodedCommand`): `cmd /c`, `cmd /k`, glued `/c"` syntax, and `powershell` / `pwsh` `-Command` / `-c` flags.
- Compound operators: single `&`, `&&`, `||`, `|`, `;`, newlines (while preserving `2>&1`, `&>`, `>|`, and leading PowerShell call operator `&`).
- Opaque encoded & dynamic execution: `-EncodedCommand` and PowerShell abbreviations (`-e`, `-ec`, `-en`, `-enc`, `--encodedcommand`), `iex` / `Invoke-Expression`, and `curl`/`irm` piped to shell/PowerShell (including absolute shell paths).
- Destructive deletion & disk wipe: `del`/`rmdir`/`rd` with `/s` or glued `/s/q`, `Remove-Item -Recurse`, `format`, `diskpart`, `cipher /w`.
- Command-level writes to system/credential paths via redirection (`> C:\Windows\...`) or `Set-Content` / `Out-File` / `copy` / `move`.

### 1.5 POSIX Shell, Nested Commands, Batch Executors & Destructive Git
- Nested shells (bare and absolute paths such as `/bin/sh -c`, `/usr/bin/bash -lc`): `sh -c`, `bash -lc`, `bash -c --`, cross-shell nesting (`cmd -> pwsh -> sh`), multi-segment quote concatenation (`'r''m'`, `'/'etc`), escaped nested single quotes, and fail-closed blocking when nesting exceeds `_MAX_SHELL_DEPTH`.
- Opaque POSIX decode-to-shell pipelines (`deny`): `base64 -d | sh`, `base64 --decode | /bin/bash`, `openssl base64 -d | sh`, `xxd -r -p | bash`, and `python -m base64 -d | sh`.
- Command substitution outside single quotes: `$(...)` (including inside double quotes and variable assignments) and backticks `` `...` ``.
- Redirection & write utilities targeting sensitive paths: `>`, `>>`, `>|`, `&>`, `tee`, `cp`, `mv` targeting `~/.ssh/`, `/etc/`, etc.
- Batch executors (`find` / `xargs`):
  - `find <high-risk-root> -delete` and `find <high-risk-root> -exec rm -rf ...` -> `deny`.
  - `find <other-root> -delete` / `find <other-root> -exec rm -rf ...` and `xargs rm -rf` (dynamic stdin targets) -> `force_ask` (blocked from silent auto-execution).
  - Nested dangerous commands inside `find -exec` or `xargs` (e.g., `xargs sh -c "rm -rf /"`) -> recursively evaluated (`deny`).
- Git destructive operations (tiered policy):
  - **Hard deny (`deny`, exit code `2`)**: Remote default-branch force-push or deletion (`git push --force`, combined short flags `-uf`, `+` refspec `+HEAD:main`, `refs/heads/main`, `--mirror`, `--delete main`, `:master`).
  - **Mandatory human approval (`force_ask`, exit code `1`; becomes `deny` under `--ask-mode deny`)**: Local destructive workspace/history commands including `git reset --hard`, `git clean -f` / `-fd` / `-fdx` / `--force`, `git rebase`, `git filter-branch`, `git tag -d/-f`, and `git stash drop/clear`.
- Command wrappers & path normalization: `env -i`, `sudo -u`, `command`, `KEY=VAL` prefixes, `/tmp/../etc`, and `///`.
- Block-device destruction: `dd of=/dev/...` (excluding `/dev/null`, `/dev/zero`), `mkfs.*`, `wipefs`, `fdisk`, `parted`.

### 1.6 Verifier Fail-Closed & 3-Strike Circuit Breaker (`verify_delta.py`)
- Persistent `halted: true` latch after reaching `--max-blocks` (exit code `3`); subsequent automatic retries refuse to run until explicit `--reset-breaker`.
- Corrupt, empty JSON (`{}`), schema-incomplete, or wrong-typed (`halted: 0`) breaker state files return exit code `3` and are never silently deleted or reset.
- Per-signature bucket accounting prevents alternating errors across two files (`A -> B -> A -> B`) from perpetually resetting the counter to `1`.
- Raising `--max-blocks` on later calls cannot bypass a state file that already reached its recorded threshold.
- Explicit `--files` with missing paths or empty lists returns exit code `2` (fail-closed) without resetting an active failure count.
- Missing/corrupt `--baseline` snapshots return exit code `2`; `--check-stubs` checks explicit out-of-repo files and fails closed on `git diff` errors instead of silently returning an empty line set.

---

## 2. Out of Scope / Known Application-Layer Bypasses

Static application-layer parsing intentionally does **not** pretend to be a full shell interpreter or an OS sandbox. The following bypass classes and policy boundaries are explicitly out of scope for `command_guard.py` and require OS-level isolation, host-level enforcement, or explicit `--ask-mode deny` configuration:

1. **Indirect Execution via Custom Scripts or Compiled Binaries**
   - Writing or invoking an arbitrary script (`./helper.py`, `node task.mjs`, `make target`, compiled binary) that performs destructive file operations (`shutil.rmtree`, `os.unlink`, deleting `.verify-delta-state.json`, or writing `~/.ssh/authorized_keys`) inside the script body.
2. **Runtime String Construction & Dynamic Evaluation Inside Interpreters**
   - Dynamically assembling command names or paths at runtime via shell variable expansion (`a=r; b=m; $a$b -rf /`), `eval` with dynamically transformed payloads, or short inline interpreter code (`python -c`, `node -e`, `perl -e`, `ruby -e`) that constructs destructive calls or unlinks state files programmatically.
3. **Dynamic Stdin Pipelines to Benign Non-Recursive Commands (`find` / `xargs` Residual Boundary)**
   - While `find -delete`, `find -exec rm -rf`, `xargs rm -rf`, and nested `xargs sh -c ...` are blocked, static analysis cannot predict arbitrary runtime stdout piped into non-recursive commands (e.g., `find /etc -type f | xargs rm -f` or `cat paths.txt | xargs truncate -s 0`). Protecting sensitive paths from arbitrary non-recursive unlink/write pipelines requires OS filesystem permissions or sandboxing.
4. **Local Destructive Git Policy Tier (`force_ask` vs Hard Deny)**
   - `git reset --hard` and `git clean -f`/`-fd`/`-fdx`/`--force` are intentionally classified as `force_ask` (blocked from silent execution, requiring explicit user confirmation) rather than unconditional `deny`, so developers can still authorize legitimate workspace resets. Unattended environments requiring hard denial must pass `--ask-mode deny`. Non-force working-tree file overwrite commands such as `git checkout -- <file>` or `git restore .` are outside the command guard's hard-deny set.
5. **Custom Breaker State Filenames Not Registered in Policy**
   - Default breaker filenames (`.verify-delta-state.json`, `verify-delta-state.json`, `verify_delta_state.json` and `.tmp` counterparts) are protected automatically. If a caller passes an arbitrary unrelated filename to `verify_delta.py --state-file` (e.g., `tmp/foo.json`) without also registering it via `--breaker-state-file` or `policy["breaker_state_paths"]`, the static guard cannot distinguish it from an ordinary JSON file.
6. **Unregistered Host Execution Entrypoints**
   - Tools, built-in terminals, third-party MCP servers, or delegated subagents that do not route through a registered PreToolUse hook cannot be observed or blocked by this guard.
7. **Host-Side Hook Failure Policy (Host Fail-Open)**
   - Although `command_guard.py` itself is fail-closed on malformed stdin/errors, if the host client ignores hook timeouts, process crashes, or non-zero exits and proceeds anyway, enforcement depends on the host implementation.
8. **Filesystem TOCTOU Races, Hard Links, and Mount Namespace Changes**
   - Concurrent symlink/junction swaps between `check_path` evaluation and actual filesystem `open()`/`write()`, or pre-existing hard links pointing to sensitive files, cannot be eliminated purely in user-space pre-hooks; they require OS-level sandboxing (e.g., containers, Landlock/AppArmor, Windows AppContainer/Job Objects, or read-only bind mounts).
9. **Non-Standard / Domain-Specific Destructive CLIs**
   - Destructive operations performed through arbitrary third-party CLIs (e.g., container mounts such as `docker run -v /:/host`, database drop commands, cloud provider CLIs, or custom file-sync tools) are outside the static rule set unless explicitly added to policy.
