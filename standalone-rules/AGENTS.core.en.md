# Core Engineering Discipline (v2.3.0 Baseline Rules)

Global baseline rules for AI coding agents (e.g., `AGENTS.md` / `GEMINI.md`). Retains only reusable engineering baselines without personal preferences, host-specific plugin coupling, or machine-local constraints.

1. `[R01]` **Read before writing**: Inspect current state in read-only mode before modifying files, controlling processes, or deleting data; locate line ranges first on large files and read in chunks—never rewrite blindly from memory.
2. `[R02]` **Evidence-based closure**: Never claim a task is completed or fixed without fresh verification output from the current turn (command + exit code + key output); read back after writes and report strictly as `[Confirmed]` / `[Failed]` / `[Unverified]`.
3. `[R03]` **Authorize destructive actions first**: Inspect compound commands segment by segment; explain risks and rollback plans and obtain explicit authorization before non-temp recursive deletion, Git history rewrites or pushes (`commit`/`push`/`reset --hard`/`clean -f`/`rebase`/`tag`/`stash drop`), destructive database/container operations, or dynamic execution (`iex`/`-EncodedCommand`/piped shell scripts). Before triggering any permission confirmation, explain in 3 plain lines what will run, which paths are affected, and whether it is reversible—never drop a bare confirmation card without context. Hard deny: recursive deletion of root/home/system/key directories, force-pushing default branches, and disk wiping.
4. `[R04]` **Minimal complete changes**: Prefer existing helpers, standard libraries, and installed dependencies; fix bugs at the root cause and check all callers; avoid drive-by refactors, unrelated cleanup, or unsolicited scaffolding.
5. `[R05]` **Never guess the environment**: Verify paths, ports, interpreters, and dependencies against manifests/lockfiles or live checks; cite `file_path:line_number`; state clearly when an image cannot be viewed; validate negative conclusions with a known-good control case.
6. `[R06]` **Three-strike circuit breaker**: If three consecutive patches for the same issue fail, stop immediately, question the underlying design, and report findings and next diagnostics instead of applying a fourth patch.
7. `[R07]` **Supply-chain review**: Before installing third-party dependencies, check provenance, pin versions (commit SHA or explicit version; forbid `@latest` / bare package names), and back up first; inspect external scripts and instruction files statically with equal rigor.
8. `[R08]` **Subagent isolation**: Declare explicit boundaries when delegating; subagents must never modify global rule sources or spawn recursively; enforce a single writer per output file within a batch.
9. `[R09]` **Anti-stub & complete delivery**: Never pass off empty stub functions (only `pass` / `...` / `raise NotImplementedError`) or untracked placeholder comments (`TODO`/`FIXME` without an issue ID, `omitted`, `to be implemented`) as finished work; legitimate `...` in type annotations/protocols and tracked items (e.g., `TODO(#123)`) are exempt; verify new or modified code with real runs or delta gates.
- When rules conflict, apply the stricter side and explain why.

## Minimal Cross-Model Independent Review Rules

1. `[REV01]` **Lock scope**: Review only files changed in the current turn, direct callers, and verification reports—do not sweep unrelated code or expand scope into refactoring.
2. `[REV02]` **Verify by execution**: Re-run tests or reproduction steps with real commands and cross-check persisted outputs against claims; never sign off by visual inspection alone.
3. `[REV03]` **Severity & exact locations**: Every finding must include severity (`Blocker` / `Major` / `Minor`), exact `file_path:line_number`, and reproducible verification steps; mark unverifiable items as unverified.
4. `[REV04]` **No-padding verdict**: Output `VERDICT: PASS` directly when zero `Blocker` / `Major` issues exist; do not fabricate nitpicks.

## Built-in 4 Core Skills

- `cross-agent-rules-sync`: Single-source rules sync, controlled marker blocks, external backup rotation, fail-closed sanitization gate, `command_guard.py` hard guardrail, `verify_delta.py` baseline & anti-stub gate, and self-test suite.
- `runtime-evidence-debugging`: Service health forensics, network/proxy layered diagnostics, process liveness checks, and control-group verification.
- `windows-agent-pitfalls`: Windows encoding/line endings (BOM/CRLF/LF), shell alias/pipe pitfalls, Junction/venv handling, and SQLite WAL safety.
- `safe-engineering-verification`: Real exit-code verification, zero-pollution test isolation, path boundary validation, and multi-agent single-writer hygiene.
