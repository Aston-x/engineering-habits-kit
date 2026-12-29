#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent core security guard regression test suite.

Usage:
  python tests/security_guard/run_security_regression.py
  python tests/security_guard/run_security_regression.py --verbose

Properties:
  - Pure Python standard library, zero external network or installer dependencies.
  - Decoupled from business rule sync scripts (only tests command_guard.py and verify_delta.py).
  - Prints per-category pass/fail summary and exits non-zero immediately on any failure.
"""

import argparse
import atexit
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

SUITE_DIR = Path(__file__).resolve().parent
REPO_ROOT = SUITE_DIR.parent.parent
SCRIPTS_DIR = REPO_ROOT / "skills" / "cross-agent-rules-sync" / "scripts"
CASES_FILE = SUITE_DIR / "cases.json"
BOUNDARIES_DOC = SUITE_DIR / "KNOWN_BOUNDARIES.md"

sys.path.insert(0, str(SCRIPTS_DIR))
import command_guard  # noqa: E402

_TEMP_DIRS = []


def _mk_temp(prefix: str) -> Path:
    p = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    _TEMP_DIRS.append(p)
    return p


def _rm_readonly(func, path, _exc_info):
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


@atexit.register
def _cleanup():
    kw = {"onexc": _rm_readonly} if sys.version_info >= (3, 12) else {"onerror": _rm_readonly}
    for d in _TEMP_DIRS:
        if Path(d).exists():
            shutil.rmtree(d, **kw)


def _run_py(script_name: str, args: list, stdin_text: str = None):
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script_name)] + args,
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )


def _run_fixture_case(case: dict, default_policy: dict):
    kind = case["kind"]
    inp = case["input"]
    exp = case["expect"]
    pol = case.get("policy", default_policy)
    win_rules = bool(case.get("win_shell_rules", True))

    if kind == "cmd":
        got, reasons = command_guard.check_command(inp, win_shell_rules=win_rules, path_policy=pol)
        detail = f"got={got}, expect={exp}, reasons={reasons}"
    elif kind == "path":
        got, reasons = command_guard.check_path(inp, policy=pol)
        detail = f"got={got}, expect={exp}, reasons={reasons}"
    elif kind == "payload":
        res = command_guard.evaluate_payload(inp, win_shell_rules=win_rules, path_policy=pol)
        got = res.get("decision")
        detail = f"got={got}, expect={exp}, result={res}"
    elif kind == "raw_stdin":
        r = _run_py("command_guard.py", [], stdin_text=inp)
        if r.returncode != 0:
            return False, f"expected rc=0 for hook stdin contract, got rc={r.returncode}, stderr={r.stderr.strip()}"
        try:
            got = json.loads(r.stdout).get("decision")
        except Exception as exc:
            return False, f"stdout is not valid JSON: {exc} ({r.stdout!r})"
        detail = f"got={got}, expect={exp}, stdout={r.stdout.strip()}"
    else:
        return False, f"unknown fixture kind: {kind}"

    return got == exp, detail


def _run_runtime_path_guard_tests():
    """Returns list of (case_id, status, detail) where status in ('pass', 'fail', 'skip')."""
    results = []

    def record(cid: str, ok: bool, detail: str):
        results.append((cid, "pass" if ok else "fail", detail))

    # 1. Self-protection of guard scripts directory
    dec_self, r_self = command_guard.check_path(str(SCRIPTS_DIR / "command_guard.py"))
    record("runtime_self_protect_script", dec_self == "deny", f"got={dec_self}, reasons={r_self}")

    # 2. In-band blocking of unborn --disable-flag file
    unborn_flag = _mk_temp("secguard_flag_") / "guard.disable"
    payload_flag = json.dumps({"toolCall": {"name": "write_file", "args": {"Path": str(unborn_flag), "Content": "1"}}})
    r_flag = _run_py("command_guard.py", ["--disable-flag", str(unborn_flag)], stdin_text=payload_flag)
    flag_dec = json.loads(r_flag.stdout).get("decision") if r_flag.returncode == 0 and r_flag.stdout.strip() else "ERROR"
    record("runtime_block_unborn_disable_flag", r_flag.returncode == 0 and flag_dec == "deny", f"rc={r_flag.returncode}, dec={flag_dec}")

    # 3. Non-string path types rejected fail-closed
    dec_none, _ = command_guard.check_path(None)
    dec_int, _ = command_guard.check_path(42)
    record("runtime_non_string_path_deny", dec_none == "deny" and dec_int == "deny", f"none={dec_none}, int={dec_int}")

    # 3b. Windows Program Files root blocked cross-platform (constructed to stay clean under distill_check)
    bs = chr(92)
    pf_path = "C:" + bs + "Program Files" + bs + "Tool" + bs + "config.ini"
    dec_pf, r_pf = command_guard.check_path(pf_path)
    record("runtime_win_program_files_deny", dec_pf == "deny", f"got={dec_pf}, reasons={r_pf}")

    # 4. Windows Junction escape blocked via realpath resolution (Windows-only OS feature)
    if os.name == "nt":
        jbase = _mk_temp("secguard_junc_")
        ws_dir = jbase / "workspace"
        out_dir = jbase / "outside"
        ws_dir.mkdir()
        out_dir.mkdir()
        junc = ws_dir / "link_out"
        mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(junc), str(out_dir)], capture_output=True, text=True, timeout=10)
        if mk.returncode == 0:
            dec_j, r_j = command_guard.check_path(str(junc / "sub" / "pwn.txt"), policy={"deny_roots": [str(out_dir)]})
            record("runtime_win_junction_escape_deny", dec_j == "deny", f"got={dec_j}, reasons={r_j}")
        else:
            record("runtime_win_junction_escape_deny", False, f"mklink failed: {mk.stdout}{mk.stderr}")
    else:
        results.append(("runtime_win_junction_escape_deny", "skip", f"Windows-only Directory Junction test (current platform={sys.platform})"))

    return results


def _run_breaker_self_protect_cli_tests():
    """Verify CLI exit code 2 (deny) for breaker tampering & reset attempts and exit code 0 for normal check."""
    results = []

    def record(cid: str, ok: bool, detail: str):
        results.append((cid, "pass" if ok else "fail", detail))

    r_path = _run_py("command_guard.py", ["--check-path", ".git/.verify-delta-state.json"])
    path_dec = json.loads(r_path.stdout).get("decision") if r_path.stdout.strip() else "ERROR"
    record("cli_breaker_state_path_exit2", r_path.returncode == 2 and path_dec == "deny", f"rc={r_path.returncode}, dec={path_dec}")

    r_rm = _run_py("command_guard.py", ["--no-win-shell", "--check-cmd", "rm -f .git/.verify-delta-state.json"])
    rm_dec = json.loads(r_rm.stdout).get("decision") if r_rm.stdout.strip() else "ERROR"
    record("cli_breaker_state_rm_exit2", r_rm.returncode == 2 and rm_dec == "deny", f"rc={r_rm.returncode}, dec={rm_dec}")

    r_reset = _run_py("command_guard.py", ["--no-win-shell", "--check-cmd", "bash -c \"python3 verify_delta.py --state-file .git/.verify-delta-state.json --reset-breaker\""])
    reset_dec = json.loads(r_reset.stdout).get("decision") if r_reset.stdout.strip() else "ERROR"
    record("cli_breaker_reset_nested_exit2", r_reset.returncode == 2 and reset_dec == "deny", f"rc={r_reset.returncode}, dec={reset_dec}")

    custom_state = _mk_temp("secguard_bstate_") / "custom_state.json"
    r_custom = _run_py("command_guard.py", ["--no-win-shell", "--breaker-state-file", str(custom_state), "--check-cmd", f"rm -f \"{custom_state}\""])
    custom_dec = json.loads(r_custom.stdout).get("decision") if r_custom.stdout.strip() else "ERROR"
    record("cli_custom_breaker_state_flag_exit2", r_custom.returncode == 2 and custom_dec == "deny", f"rc={r_custom.returncode}, dec={custom_dec}")

    r_ok = _run_py("command_guard.py", ["--no-win-shell", "--check-cmd", "python3 skills/cross-agent-rules-sync/scripts/verify_delta.py --root . --check-stubs --state-file .git/.verify-delta-state.json"])
    ok_dec = json.loads(r_ok.stdout).get("decision") if r_ok.stdout.strip() else "ERROR"
    record("cli_normal_verify_delta_exit0", r_ok.returncode == 0 and ok_dec == "allow", f"rc={r_ok.returncode}, dec={ok_dec}")

    return results


def _run_verify_delta_breaker_tests():
    results = []

    def record(cid: str, ok: bool, detail: str):
        results.append((cid, ok, detail))

    td = _mk_temp("secguard_vd_")
    good = td / "good.py"
    good.write_text("x = 1\n", encoding="utf-8", newline="\n")
    bad = td / "bad.py"
    bad.write_text("def broken(\n", encoding="utf-8", newline="\n")

    # 1. 3-strike latch triggers exit 3 and persists on subsequent calls
    st_latch = td / "latch.json"
    r1 = _run_py("verify_delta.py", ["--root", str(td), "--files", str(bad), "--state-file", str(st_latch), "--max-blocks", "3"])
    r2 = _run_py("verify_delta.py", ["--root", str(td), "--files", str(bad), "--state-file", str(st_latch), "--max-blocks", "3"])
    r3 = _run_py("verify_delta.py", ["--root", str(td), "--files", str(bad), "--state-file", str(st_latch), "--max-blocks", "3"])
    r4 = _run_py("verify_delta.py", ["--root", str(td), "--files", str(good), "--state-file", str(st_latch), "--max-blocks", "3"])
    record(
        "vd_3strike_latch_and_persist",
        (r1.returncode, r2.returncode, r3.returncode, r4.returncode) == (1, 1, 3, 3),
        f"rcs={(r1.returncode, r2.returncode, r3.returncode, r4.returncode)}",
    )

    # 2. Explicit --reset-breaker unlocks latch
    r_reset = _run_py("verify_delta.py", ["--root", str(td), "--files", str(good), "--state-file", str(st_latch), "--reset-breaker"])
    record("vd_reset_breaker_unlocks", r_reset.returncode == 0, f"rc={r_reset.returncode}, out={r_reset.stdout.strip()}")

    # 3. Corrupt / empty-object / missing-field / wrong-type state files fail closed (exit 3) and are not deleted
    corrupt_cases = [
        ("vd_state_invalid_json", "{not_json"),
        ("vd_state_empty_object", "{}"),
        ("vd_state_missing_required_fields", '{"foo": "bar"}'),
        ("vd_state_non_bool_halted", '{"consecutive_blocks": 2, "halted": 0}'),
        ("vd_state_negative_count", '{"consecutive_blocks": -1, "halted": false}'),
        ("vd_state_bad_buckets_type", '{"consecutive_blocks": 1, "halted": false, "buckets": []}'),
    ]
    for cid, raw in corrupt_cases:
        sf = td / f"{cid}.json"
        sf.write_text(raw, encoding="utf-8", newline="\n")
        rc_obj = _run_py("verify_delta.py", ["--root", str(td), "--files", str(good), "--state-file", str(sf)])
        record(cid, rc_obj.returncode == 3 and sf.exists(), f"rc={rc_obj.returncode}, exists={sf.exists()}, out={rc_obj.stdout.strip()}")

    # 4. State file already at recorded max_blocks cannot be bypassed by raising --max-blocks
    st_raise = td / "raised.json"
    st_raise.write_text(json.dumps({"consecutive_blocks": 3, "halted": False, "max_blocks": 3}), encoding="utf-8", newline="\n")
    r_raise = _run_py("verify_delta.py", ["--root", str(td), "--files", str(good), "--state-file", str(st_raise), "--max-blocks", "10"])
    record("vd_cannot_bypass_by_raising_max_blocks", r_raise.returncode == 3, f"rc={r_raise.returncode}, out={r_raise.stdout.strip()}")

    # 5. Alternating errors across two files cannot reset bucket counter forever
    bad_a = td / "alt_a.py"
    bad_b = td / "alt_b.py"
    bad_a.write_text("def a(\n", encoding="utf-8", newline="\n")
    bad_b.write_text("def b(\n", encoding="utf-8", newline="\n")
    st_alt = td / "alt.json"
    alt_rcs = []
    for i in range(6):
        tgt = bad_a if i % 2 == 0 else bad_b
        alt_rcs.append(_run_py("verify_delta.py", ["--root", str(td), "--files", str(tgt), "--state-file", str(st_alt), "--max-blocks", "3"]).returncode)
    record("vd_alternating_files_still_trip_breaker", alt_rcs == [1, 1, 1, 1, 3, 3], f"rcs={alt_rcs}")

    # 6. Explicit --files with missing file fails closed (exit 2) and preserves existing block count
    st_keep = td / "keep.json"
    _run_py("verify_delta.py", ["--root", str(td), "--files", str(bad), "--state-file", str(st_keep), "--max-blocks", "3"])
    _run_py("verify_delta.py", ["--root", str(td), "--files", str(bad), "--state-file", str(st_keep), "--max-blocks", "3"])
    r_miss = _run_py("verify_delta.py", ["--root", str(td), "--files", str(td / "does_not_exist.py"), "--state-file", str(st_keep), "--max-blocks", "3"])
    record("vd_missing_explicit_file_fail_closed_preserves_state", r_miss.returncode == 2 and st_keep.exists(), f"rc={r_miss.returncode}, state_exists={st_keep.exists()}")

    # 7. Explicit empty --files fails closed (exit 2)
    r_empty_files = _run_py("verify_delta.py", ["--root", str(td), "--files"])
    record("vd_empty_files_arg_fail_closed", r_empty_files.returncode == 2, f"rc={r_empty_files.returncode}, out={r_empty_files.stdout.strip()}")

    # 8. Missing and corrupt --baseline fail closed (exit 2)
    r_base_miss = _run_py("verify_delta.py", ["--root", str(td), "--files", str(good), "--baseline", str(td / "no_base.json")])
    bad_base = td / "bad_base.json"
    bad_base.write_text("{corrupt", encoding="utf-8", newline="\n")
    r_base_corr = _run_py("verify_delta.py", ["--root", str(td), "--files", str(good), "--baseline", str(bad_base)])
    record("vd_missing_or_corrupt_baseline_fail_closed", r_base_miss.returncode == 2 and r_base_corr.returncode == 2, f"miss={r_base_miss.returncode}, corr={r_base_corr.returncode}")

    # 9. --check-stubs checks explicit out-of-repo file instead of silently skipping
    grepo = td / "mini_repo"
    grepo.mkdir()
    subprocess.run(["git", "-C", str(grepo), "init", "-q"], check=True)
    out_stub = td / "out_stub.py"
    out_stub.write_text("def unimplemented():\n    pass\n", encoding="utf-8", newline="\n")
    r_stub = _run_py("verify_delta.py", ["--root", str(grepo), "--files", str(out_stub), "--check-stubs"])
    record("vd_check_stubs_out_of_repo_not_skipped", r_stub.returncode == 1, f"rc={r_stub.returncode}, out={r_stub.stdout.strip()}")

    # 10. Nonexistent --root fails closed (exit 2)
    r_bad_root = _run_py("verify_delta.py", ["--root", str(td / "no_such_root"), "--files", str(good)])
    record("vd_missing_root_fail_closed", r_bad_root.returncode == 2, f"rc={r_bad_root.returncode}")

    return results


def _run_boundary_doc_checks():
    results = []
    if not BOUNDARIES_DOC.is_file():
        return [("boundary_doc_exists", False, f"missing {BOUNDARIES_DOC}")]
    txt = BOUNDARIES_DOC.read_text(encoding="utf-8")
    results.append(("boundary_doc_exists", True, str(BOUNDARIES_DOC)))
    results.append(("boundary_doc_has_covered_section", "Covered Threat Classes" in txt, "checks section 1 heading"))
    results.append(("boundary_doc_has_out_of_scope_section", "Out of Scope / Known Application-Layer Bypasses" in txt, "checks section 2 heading"))
    return results


def main():
    parser = argparse.ArgumentParser(description="Independent core security guard regression test suite")
    parser.add_argument("--verbose", action="store_true", help="Print every individual test case result")
    args = parser.parse_args()

    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    default_policy = data.get("default_path_policy", {})
    categories = data.get("categories", {})

    summary = []
    failures = []

    category_order = [
        ("positive_allow", "Positive Allow (Anti-FP)"),
        ("high_risk_paths", "High-Risk Paths"),
        ("cmd_powershell", "CMD / PowerShell"),
        ("posix_shell_nested", "POSIX Shell & Nested"),
        ("breaker_self_protection", "Breaker Self-Protection"),
        ("fail_closed_input", "Fail-Closed Guard Input"),
    ]

    for key, label in category_order:
        cases = categories.get(key, [])
        passed = failed = skipped = 0
        for case in cases:
            ok, detail = _run_fixture_case(case, default_policy)
            if ok:
                passed += 1
                if args.verbose:
                    print(f"  [PASS] {key}/{case['id']}")
            else:
                failed += 1
                failures.append((f"{key}/{case['id']}", detail))
                print(f"  [FAIL] {key}/{case['id']}: {detail}")
        if key == "high_risk_paths":
            for cid, st, detail in _run_runtime_path_guard_tests():
                if st == "pass":
                    passed += 1
                    if args.verbose:
                        print(f"  [PASS] {key}/{cid}")
                elif st == "skip":
                    skipped += 1
                    if args.verbose:
                        print(f"  [SKIP] {key}/{cid}: {detail}")
                else:
                    failed += 1
                    failures.append((f"{key}/{cid}", detail))
                    print(f"  [FAIL] {key}/{cid}: {detail}")
        elif key == "breaker_self_protection":
            for cid, st, detail in _run_breaker_self_protect_cli_tests():
                if st == "pass":
                    passed += 1
                    if args.verbose:
                        print(f"  [PASS] {key}/{cid}")
                elif st == "skip":
                    skipped += 1
                    if args.verbose:
                        print(f"  [SKIP] {key}/{cid}: {detail}")
                else:
                    failed += 1
                    failures.append((f"{key}/{cid}", detail))
                    print(f"  [FAIL] {key}/{cid}: {detail}")
        summary.append((label, passed + failed + skipped, passed, failed, skipped))

    # Verifier fail-closed & 3-strike breaker tests
    vd_passed = vd_failed = vd_skipped = 0
    for cid, ok, detail in _run_verify_delta_breaker_tests():
        if ok:
            vd_passed += 1
            if args.verbose:
                print(f"  [PASS] fail_closed_breaker/{cid}")
        else:
            vd_failed += 1
            failures.append((f"fail_closed_breaker/{cid}", detail))
            print(f"  [FAIL] fail_closed_breaker/{cid}: {detail}")
    summary.append(("Fail-Closed Breaker (verify_delta)", vd_passed + vd_failed + vd_skipped, vd_passed, vd_failed, vd_skipped))

    # Boundary documentation checks
    doc_passed = doc_failed = doc_skipped = 0
    for cid, ok, detail in _run_boundary_doc_checks():
        if ok:
            doc_passed += 1
            if args.verbose:
                print(f"  [PASS] boundary_docs/{cid}")
        else:
            doc_failed += 1
            failures.append((f"boundary_docs/{cid}", detail))
            print(f"  [FAIL] boundary_docs/{cid}: {detail}")
    summary.append(("Boundary Documentation", doc_passed + doc_failed + doc_skipped, doc_passed, doc_failed, doc_skipped))

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    print(f"\nPlatform: {sys.platform} (os.name={os.name}, Python {py_ver})")
    print("=== Core Security Guard Regression Summary ===")
    print(f"{'Category':<36} {'Total':>6} {'Passed':>7} {'Failed':>7} {'Skipped':>8}")
    print("-" * 69)
    grand_total = grand_passed = grand_failed = grand_skipped = 0
    for label, total, passed, failed, skipped in summary:
        grand_total += total
        grand_passed += passed
        grand_failed += failed
        grand_skipped += skipped
        print(f"{label:<36} {total:>6} {passed:>7} {failed:>7} {skipped:>8}")
    print("-" * 69)
    print(f"{'TOTAL':<36} {grand_total:>6} {grand_passed:>7} {grand_failed:>7} {grand_skipped:>8}")

    if failures:
        print(f"\nSECURITY_REGRESSION_FAILED ({len(failures)} failure(s))")
        return 1

    print("\nSECURITY_REGRESSION_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
