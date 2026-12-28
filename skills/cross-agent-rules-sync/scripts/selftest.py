#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""engineering-habits-kit v2.1.3 全量自动化回归测试（纯 stdlib，临时目录自回收净增量为 0）。"""

import atexit
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPTS = Path(__file__).resolve().parent
BASE_DIR = SCRIPTS.parent
ROOT = BASE_DIR / "resources" if (not (BASE_DIR / "rules").is_dir() and (BASE_DIR / "resources" / "rules").is_dir()) else BASE_DIR
sys.path.insert(0, str(SCRIPTS))

import audit_refs  # noqa: E402
import command_guard  # noqa: E402
import distill_check  # noqa: E402
import livefacts  # noqa: E402

_TEMP_DIRS = []


def _mk_temp(prefix):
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


def test_distill_fail_closed():
    # 1. 不存在目录 / 空目录 -> INCOMPLETE (exit 2)
    st, _ = distill_check.scan_target(str(ROOT / "_definitely_missing_dir"))
    assert st == "INCOMPLETE", st

    empty_d = _mk_temp("ah2_empty_")
    st, _ = distill_check.scan_target(str(empty_d))
    assert st == "INCOMPLETE", st

    # 2. 白名单边界、注释行、子目录 README、新密钥、Unix 主目录、zip 包内扫描
    dirty_d = _mk_temp("ah2_dirty_")
    fake_gh = "ghp" + "_" + "1234567890" + "abcdefghij1234"
    fake_drive = "D:" + chr(92) + "AI_secret" + chr(92) + "foo.txt"
    fake_unix = "/Use" + "rs/alice/secret.key"
    (dirty_d / "a.py").write_text(f"# token {fake_gh}\n", encoding="utf-8")
    (dirty_d / "b.md").write_text(f"path {fake_drive}\n", encoding="utf-8")
    sub = dirty_d / "sub"
    sub.mkdir()
    (sub / "README.md").write_text(f"home {fake_unix}\n", encoding="utf-8")
    st, info = distill_check.scan_target(str(dirty_d))
    assert st == "FINDINGS" and len(info["findings"]) == 3, info

    # 3. zip 包内泄漏检测（非 EXAMPLE 假 AKIA 模式）
    zdir = _mk_temp("ah2_zip_")
    zp = zdir / "pkg.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("inner.txt", "AKIA" + "1234567890ABCDEF")
    st, info = distill_check.scan_target(str(zp))
    assert st == "FINDINGS", (st, info)

    # 4. 非法 UTF-8 -> INCOMPLETE
    bad_d = _mk_temp("ah2_bad_")
    (bad_d / "corrupt.md").write_bytes(b"\xff\xfe\x80\x81")
    st, _ = distill_check.scan_target(str(bad_d))
    assert st == "INCOMPLETE", st

    # 4.5 私钥后缀、二进制容器、GitBash/WSL 路径、AI Key、大小写不敏感敏感词
    ext_d = _mk_temp("ah2_ext_")
    (ext_d / "server.key").write_text("dummy\n", encoding="utf-8")
    (ext_d / "id_rsa").write_text("dummy\n", encoding="utf-8")
    (ext_d / "note.md").write_text(
        "p=" + "/c/" + "Users" + "/alice/a.txt\n"
        + "k=" + "AIza" + "0" * 35 + "\n"
        + "w=secretword\n",
        encoding="utf-8",
    )
    wfile = ext_d / "words.txt"
    wfile.write_text("SecretWord\n", encoding="utf-8")
    (ext_d / "app.sqlite").write_bytes(b"SQLite format 3\x00")
    st, info = distill_check.scan_target(str(ext_d), words_path=str(wfile))
    hit_cats = {cat for _, hs in info["findings"] for _, cat, _ in hs}
    assert st == "FINDINGS", info
    assert any("GitBash/WSL" in c for c in hit_cats), hit_cats
    assert any("Gemini" in c for c in hit_cats), hit_cats
    assert any("敏感词" in c for c in hit_cats), hit_cats
    assert any("密钥容器" in c for c in hit_cats), hit_cats
    assert distill_check._is_scannable_name("server.key") and distill_check._is_scannable_name("id_rsa")

    # 5. 自扫纯通用骨架文件与目录必须 CLEAN（排除本机私有 config.json / summaries / 生成物）
    for rel in ("README.md", "core_rules_snippet.md", "SYMPTOM-INDEX.md", "HANDOFF.template.md", "rules/topic.example.md", "evals", "archive"):
        target = ROOT / rel
        if target.exists():
            st, info = distill_check.scan_target(str(target))
            assert st == "CLEAN", (rel, info)
    st, info = distill_check.scan_target(str(SCRIPTS))
    assert st == "CLEAN", ("scripts", info)

    # 6. 外发产物目录回归夹具与 health_check --distill 路线 A 联动
    out_clean = _mk_temp("ah2_distill_clean_")
    (out_clean / "guide.md").write_text("# 通用规则骨架\n\n- 路径占位：<规则根目录>\n", encoding="utf-8")
    assert distill_check.scan_target(str(out_clean))[0] == "CLEAN"
    out_dirty = _mk_temp("ah2_distill_dirty_")
    (out_dirty / "guide.md").write_text("root=" + "D:" + chr(92) + "private" + chr(92) + "secret\n", encoding="utf-8")
    assert distill_check.scan_target(str(out_dirty))[0] == "FINDINGS"
    r_hc_ok = subprocess.run([sys.executable, str(SCRIPTS / "health_check.py"), "--root", str(out_clean), "--distill", "--distill-target", str(out_clean)], capture_output=True, text=True, encoding="utf-8")
    assert "脱敏: CLEAN" in r_hc_ok.stdout, r_hc_ok.stdout
    r_hc_dirty = subprocess.run([sys.executable, str(SCRIPTS / "health_check.py"), "--root", str(ROOT), "--distill", "--distill-target", str(out_dirty)], capture_output=True, text=True, encoding="utf-8")
    assert r_hc_dirty.returncode == 1 and "FINDINGS" in r_hc_dirty.stdout, r_hc_dirty.stdout
    r_hc_miss = subprocess.run([sys.executable, str(SCRIPTS / "health_check.py"), "--root", str(ROOT), "--distill", "--distill-target", str(ROOT / "_missing_distilled_")], capture_output=True, text=True, encoding="utf-8")
    assert r_hc_miss.returncode == 1 and "INCOMPLETE" in r_hc_miss.stdout, r_hc_miss.stdout
    print("[PASS] distill_check fail-closed 三态/边界/注释/README/zip/通用骨架/外发夹具/health联动 全部通过")


def test_audit_refs():
    # 1. 不存在根目录 -> exit 2
    assert audit_refs.audit(root=str(ROOT / "_no_such_root"), quiet=True) == 2

    # 2. 带点目录不截断 + %LOCALAPPDATA% 展开检出死引用 + 仅词法窗口跳过示例
    td = _mk_temp("ah2_refs_")
    rdir = td / "rules"
    rdir.mkdir()
    real_dir = td / "foo.js"
    real_dir.mkdir()
    real_file = real_dir / "bar.txt"
    real_file.write_text("ok", encoding="utf-8")
    (rdir / "01-test.md").write_text(
        f"真实文件 {real_file}\n"
        f"例：不存在的示例 {td / 'ex_missing.txt'}；后面真实引用 {td / 'real_missing.txt'}\n"
        f"环境变量 %LOCALAPPDATA%\\__no_such_ehk_dir_12345__\n",
        encoding="utf-8",
    )
    old_localappdata = os.environ.get("LOCALAPPDATA")
    try:
        os.environ.setdefault("LOCALAPPDATA", str(td))
        rc = audit_refs.audit(root=str(td), quiet=True)
        assert rc == 1, f"预期检出死引用返回 1，实得 {rc}"

        # 2.5 正斜杠 Windows 路径、全大写 %ENV% 与仓库内失效相对路径检出
        td2 = _mk_temp("ah2_refs2_")
        rdir2 = td2 / "rules"
        rdir2.mkdir()
        (rdir2 / "01-extra.md").write_text(
            "fwd " + "G:" + "/__no_such_ehk_dir__/a.md\n"
            + "env %LOCALAPPDATA%/__no_such_ehk_dir_12345__\n"
            + "rel `rules/no-such-mod.md`\n",
            encoding="utf-8",
        )
        rc2 = audit_refs.audit(root=str(td2), quiet=True)
        assert rc2 == 1, f"预期检出扩展死引用返回 1，实得 {rc2}"
    finally:
        if old_localappdata is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = old_localappdata

    # 3. 本仓库自身 -> exit 0
    assert audit_refs.audit(root=str(ROOT), quiet=True) == 0
    print("[PASS] audit_refs 缺目标报错/带点目录/词法跳过/%ENV%展开/自审 全部通过")


def test_sync_canary_backup_and_foreign():
    td = _mk_temp("ah2_sync_")
    shutil.copytree(ROOT / "rules", td / "rules")
    shutil.copytree(SCRIPTS, td / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "core_rules_snippet.md", td / "core_rules_snippet.md")
    shutil.copy2(ROOT / "SYMPTOM-INDEX.md", td / "SYMPTOM-INDEX.md")

    canary_ep = td / "ep_canary.md"
    other_ep = td / "ep_other.md"
    foreign_ep = td / "ep_foreign.md"
    foreign_ep.write_text("<!-- managed-by-external -->\ncustom\n", encoding="utf-8")
    adopt_ep = td / "ep_adopt.md"
    adopt_ep.write_text("<!-- BEGIN: engineering-habits-core -->\nold\n<!-- END: engineering-habits-core -->\n", encoding="utf-8")
    ext_backup = td / "ext_backup"

    cfg = {
        "rules_root": str(td),
        "backup_root": str(ext_backup),
        "max_backups": 2,
        "canary_target": str(canary_ep),
        "pointer_targets": {
            str(canary_ep): str(td / "rules" / "00-INDEX.md"),
            str(other_ep): str(td / "rules" / "00-INDEX.md"),
            str(foreign_ep): str(td / "rules" / "00-INDEX.md"),
        },
        "summary_sources": {},
        "marker_targets": [str(adopt_ep)],
        "adopt_markers": ["BEGIN: engineering-habits-core"],
        "foreign_markers": ["managed-by-external"],
        "envtools_exclude_prefixes": ["00-", "topic."],
    }
    (td / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    # 金丝雀仅写 canary，不动 other
    r1 = subprocess.run([sys.executable, str(SCRIPTS / "sync.py"), "--root", str(td), "--canary"], capture_output=True, text=True, encoding="utf-8")
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert canary_ep.exists() and not other_ep.exists()
    assert (td / "INDEX-DIGEST.md").exists() and (td / "ENV-TOOLS.txt").exists()
    assert ext_backup.is_dir() and (ext_backup / "last" / "manifest.json").is_file()

    # 全量同步：other 被写入，adopt 被平滑接管且无旧标记残留，foreign 被互斥跳过，且 --check 也跳过 foreign 不误报
    r2 = subprocess.run([sys.executable, str(SCRIPTS / "sync.py"), "--root", str(td)], capture_output=True, text=True, encoding="utf-8")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert other_ep.exists() and "custom" in foreign_ep.read_text(encoding="utf-8")
    assert "CORE-RULES-SYNC-BEGIN" not in foreign_ep.read_text(encoding="utf-8")
    adopt_txt = adopt_ep.read_text(encoding="utf-8")
    assert "CORE-RULES-SYNC-BEGIN" in adopt_txt and "BEGIN: engineering-habits-core" not in adopt_txt

    r_chk = subprocess.run([sys.executable, str(SCRIPTS / "sync.py"), "--root", str(td), "--check"], capture_output=True, text=True, encoding="utf-8")
    assert r_chk.returncode == 0, r_chk.stdout + r_chk.stderr

    # manifest 含 sha256 与 created_targets 且 --restore 可正常恢复并清理新建入口
    man = json.loads((ext_backup / "last" / "manifest.json").read_text(encoding="utf-8"))
    assert all("sha256" in f for f in man.get("files", [])), man
    assert str(other_ep) in man.get("created_targets", []), man

    # 健康体检空白归一化与联动校验（在 --restore 前运行）
    r3 = subprocess.run([sys.executable, str(SCRIPTS / "health_check.py"), "--root", str(td)], capture_output=True, text=True, encoding="utf-8")
    assert r3.returncode == 0, r3.stdout + r3.stderr

    r_res = subprocess.run([sys.executable, str(SCRIPTS / "sync.py"), "--root", str(td), "--restore"], capture_output=True, text=True, encoding="utf-8")
    assert r_res.returncode == 0, r_res.stdout + r_res.stderr
    assert not other_ep.exists(), "预期 --restore 自动清理首次新建的入口文件"
    print("[PASS] sync 金丝雀/外部备份sha256/平滑接管/新建回滚/跨体系互斥/自动生成索引/健康体检 全部通过")


def test_verify_delta_breaker():
    td = _mk_temp("ah2_delta_")
    bad = td / "bad.py"
    bad.write_text("def f(\n", encoding="utf-8")
    state = td / "state.json"

    for i in (1, 2):
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(td), "--files", str(bad), "--state-file", str(state), "--max-blocks", "3"],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert r.returncode == 1 and f"阻断 {i}/3" in r.stdout, r.stdout
    # 第 3 次触发熔断停止并转人工（exit 3，绝不放行）
    r3 = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(td), "--files", str(bad), "--state-file", str(state), "--max-blocks", "3"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r3.returncode == 3 and "熔断停止·转人工" in r3.stdout, (r3.returncode, r3.stdout)
    # 锁存状态后再次自动重试依然返回 exit 3（即使文件尚未解锁也不自动放行）
    r4 = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(td), "--files", str(bad), "--state-file", str(state), "--max-blocks", "3"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r4.returncode == 3 and "处于锁定状态" in r4.stdout, (r4.returncode, r4.stdout)
    # 人工修复并显式 --reset-breaker 后恢复通过
    bad.write_text("x = 1\n", encoding="utf-8", newline="\n")
    r5 = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(td), "--files", str(bad), "--state-file", str(state), "--reset-breaker"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r5.returncode == 0 and "已解除熔断锁存" in r5.stdout, (r5.returncode, r5.stdout)

    # 不同文件首次报错不连坐触发熔断
    other_bad = td / "other_bad.py"
    other_bad.write_text("def g(\n", encoding="utf-8")
    st2 = td / "state2.json"
    for f_cur in (bad, other_bad):
        f_cur.write_text("def x(\n", encoding="utf-8")
    r_a = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(td), "--files", str(bad), "--state-file", str(st2), "--max-blocks", "2"],
        capture_output=True, text=True, encoding="utf-8",
    )
    r_b = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(td), "--files", str(other_bad), "--state-file", str(st2), "--max-blocks", "2"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_a.returncode == 1 and r_b.returncode == 1 and "阻断 1/2" in r_b.stdout, (r_a.stdout, r_b.stdout)

    # Git 临时仓未 git add 的新建坏 .py 文件可被自动检出
    grepo = _mk_temp("ah2_git_")
    subprocess.run(["git", "-C", str(grepo), "init", "-q"], check=True)
    (grepo / "untracked_bad.py").write_text("def broken(\n", encoding="utf-8")
    r_g = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(grepo)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_g.returncode == 1 and "untracked_bad.py" in r_g.stdout, (r_g.returncode, r_g.stdout)
    print("[PASS] verify_delta 增量语法校验/分桶熔断/未跟踪文件检出/锁存解锁 通过")


def test_verify_delta_baseline_and_stubs():
    # 1. 会话基线快照（--save-baseline / --baseline）：过滤既有脏改、检出新增改动、缺失/损坏 fail-closed
    repo = _mk_temp("ah2_vdbase_")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "core.autocrlf", "false"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "selftest"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "selftest@example.com"], check=True)

    legacy_py = repo / "legacy.py"
    legacy_py.write_text(
        "def old_stub():\n"
        "    pass\n\n"
        "def real_fn(x: int) -> int:\n"
        "    return x + 1\n",
        encoding="utf-8",
        newline="\n",
    )
    subprocess.run(["git", "-C", str(repo), "add", "legacy.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

    # 会话前既有脏坏文件（语法错误）
    pre_dirty = repo / "pre_dirty.py"
    pre_dirty.write_text("def broken_before(\n", encoding="utf-8", newline="\n")
    base_file = _mk_temp("ah2_vdmeta_") / "baseline.json"

    r_save = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(repo), "--save-baseline", str(base_file)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_save.returncode == 0 and base_file.is_file(), r_save.stdout + r_save.stderr

    # 跳过既有脏文件，本轮零改动通过
    r_skip = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(repo), "--baseline", str(base_file)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_skip.returncode == 0 and "跳过会话前既有脏改 1 个" in r_skip.stdout, r_skip.stdout + r_skip.stderr

    # 缺失或损坏基线按 fail-closed 返回 exit 2
    r_miss = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(repo), "--baseline", str(base_file.parent / "missing.json")],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_miss.returncode == 2, (r_miss.returncode, r_miss.stdout)
    corrupt_base = base_file.parent / "corrupt.json"
    corrupt_base.write_text("{corrupt", encoding="utf-8", newline="\n")
    r_corr = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(repo), "--baseline", str(corrupt_base)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_corr.returncode == 2, (r_corr.returncode, r_corr.stdout)

    # 本轮新改动文件若有错误仍被检出
    new_bad = repo / "new_bad.py"
    new_bad.write_text("def oops(\n", encoding="utf-8", newline="\n")
    r_new = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(repo), "--baseline", str(base_file)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_new.returncode == 1 and "new_bad.py" in r_new.stdout, (r_new.returncode, r_new.stdout)
    new_bad.unlink()

    # 2. --check-stubs 仅作用于 git diff 新增行：豁免既有空壳、类型注解 ...、Protocol/@overload、except: pass、带单号 TODO(#123)
    good_addition = (
        "\nfrom typing import Callable, Protocol, overload\n\n"
        "class Reader(Protocol):\n"
        "    def read(self, n: int) -> bytes:\n"
        "        ...\n\n"
        "@overload\n"
        "def pick(x: int) -> int:\n"
        "    ...\n\n"
        "@overload\n"
        "def pick(x: str) -> str:\n"
        "    ...\n\n"
        "def pick(x):\n"
        "    # TODO(#123): expand type narrowing after v2.2\n"
        "    # TODO(EHK-42) keep tracked ticket clean\n"
        "    fn: Callable[..., int] = lambda *a: len(a)\n"
        "    vals: tuple[int, ...] = (1, 2)\n"
        "    try:\n"
        "        return x if fn(*vals) else x\n"
        "    except ValueError:\n"
        "        pass\n"
        "    return x\n"
    )
    orig_legacy = legacy_py.read_text(encoding="utf-8")
    legacy_py.write_text(orig_legacy + good_addition, encoding="utf-8", newline="\n")
    r_ok_stub = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(repo), "--baseline", str(base_file), "--check-stubs"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r_ok_stub.returncode == 0, f"合法代码与既有空壳不应误报: {r_ok_stub.stdout}{r_ok_stub.stderr}"

    # 3. --check-stubs 精准拦截新增空壳函数（pass / ... / raise NotImplementedError）与未追踪占位注释
    bad_snippets = [
        ("stub_pass", "\ndef new_empty_pass():\n    pass\n"),
        ("stub_ellipsis", "\ndef new_empty_ell():\n    ...\n"),
        ("stub_notimpl", "\ndef new_empty_ni():\n    raise NotImplementedError('later')\n"),
        ("untracked_todo", "\ndef f_todo():\n    # TO" + "DO: finish later\n    return 1\n"),
        ("zh_lazy", "\ndef f_zh():\n    # " + "\u5f85\u5b9e\u73b0\n    return 1\n"),
    ]
    for label, snippet in bad_snippets:
        legacy_py.write_text(orig_legacy + snippet, encoding="utf-8", newline="\n")
        r_bad = subprocess.run(
            [sys.executable, str(SCRIPTS / "verify_delta.py"), "--root", str(repo), "--baseline", str(base_file), "--check-stubs"],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert r_bad.returncode == 1, f"{label} 预期被 --check-stubs 阻断，实得 rc={r_bad.returncode}: {r_bad.stdout}"

    print("[PASS] verify_delta 会话基线快照(fail-closed)/diff新增行空壳与未追踪占位精准门禁 全部通过")


def test_command_guard():
    d1, _ = command_guard.check_command("rm -rf /", win_shell_rules=True)
    assert d1 == "deny", d1
    d2, _ = command_guard.check_command("git push --force origin main", win_shell_rules=True)
    assert d2 == "deny", d2
    d3, _ = command_guard.check_command("git commit -m x", win_shell_rules=True)
    assert d3 == "force_ask", d3
    d4, _ = command_guard.check_command("rm -rf node_modules", win_shell_rules=True)
    assert d4 == "allow", d4
    d5, _ = command_guard.check_command("Remove-Item -Recurse -Force node_modules", win_shell_rules=True)
    assert d5 == "allow", d5
    p_mcp = {"toolCall": {"name": "mcp_agy-fast_fast_run_checks", "args": {"commands": [{"command": "python a.py"}]}}}
    out = command_guard.evaluate_payload(p_mcp, win_shell_rules=True)
    assert out["decision"] == "deny", out
    p_mcp2 = {"toolCall": {"name": "mcp_agy-fast_fast_run_checks", "args": {"commands": [{"command": "git push origin main"}]}}}
    out2 = command_guard.evaluate_payload(p_mcp2, win_shell_rules=True)
    assert out2["decision"] == "force_ask", out2
    # 反斜杠保留、系统目录全子树与一级用户主目录根硬拒、单文件 -f/-Force 不误拦
    _bs = chr(92)
    assert command_guard.check_command("rm -rf C:" + _bs + "Windows" + _bs + "System32", win_shell_rules=True)[0] == "deny"
    assert command_guard.check_command('rm -rf "C:' + _bs + 'Program Files' + _bs + 'Git"', win_shell_rules=True)[0] == "deny"
    assert command_guard.check_command("rm -rf C:" + _bs + "Users" + _bs + "alice", win_shell_rules=True)[0] == "deny"
    assert command_guard.check_command("rm -rf C:" + _bs + "Users" + _bs + "alice" + _bs + ".ssh", win_shell_rules=True)[0] == "deny"
    assert command_guard.check_command("rm -rf /etc/ssh", win_shell_rules=True)[0] == "deny"
    assert command_guard.check_command("rm -rf /" + "home" + "/alice", win_shell_rules=True)[0] == "deny"
    assert command_guard.check_command("rm -rf /" + "Users" + "/alice", win_shell_rules=True)[0] == "deny"
    assert command_guard.check_command("rm -f single.txt", win_shell_rules=True)[0] == "allow"
    assert command_guard.check_command("Remove-Item -Force single.txt", win_shell_rules=True)[0] == "allow"
    assert command_guard.check_command("rm --recursive some_dir", win_shell_rules=True)[0] == "force_ask"
    assert command_guard.check_command("C:" + _bs + "Python" + _bs + "python.exe -V", win_shell_rules=True)[0] == "allow"
    assert command_guard.check_command("rm -rf C:" + _bs + "Users" + _bs + "alice" + _bs + "proj" + _bs + "node_modules", win_shell_rules=True)[0] == "allow"
    # 加载共享回归夹具（evals/guard_fixtures.json）校验命令/嵌套 -c/路径守卫/MCP/通用工具载荷/stdin fail-closed
    fix_path = ROOT / "evals" / "guard_fixtures.json"
    if fix_path.is_file():
        fix_data = json.loads(fix_path.read_text(encoding="utf-8"))
        pol = fix_data.get("path_policy", {})
        cases = fix_data.get("cases", [])
        assert len(cases) >= 30, f"夹具条数不足: {len(cases)}"
        for case in cases:
            cid, kind, inp, exp = case["id"], case["kind"], case["input"], case["expect"]
            case_pol = case.get("policy", pol)
            if kind == "cmd":
                got, _ = command_guard.check_command(inp, win_shell_rules=True)
            elif kind == "path":
                got, _ = command_guard.check_path(inp, policy=case_pol)
            elif kind == "payload":
                got = command_guard.evaluate_payload(inp, win_shell_rules=True, path_policy=case_pol)["decision"]
            elif kind == "raw_stdin":
                r = subprocess.run(
                    [sys.executable, str(SCRIPTS / "command_guard.py")],
                    input=inp, capture_output=True, text=True, encoding="utf-8", timeout=10,
                )
                assert r.returncode == 0, (cid, r.returncode, r.stderr)
                got = json.loads(r.stdout)["decision"]
            else:
                raise AssertionError(f"未知夹具类型: {kind}")
            assert got == exp, f"夹具失败 {cid}: got={got}, expect={exp}, input={inp!r}"
        dis_flag = _mk_temp("ah2_guard_dis_") / "guard.disable"
        dis_flag.write_text("1", encoding="utf-8")
        r_dis = subprocess.run(
            [sys.executable, str(SCRIPTS / "command_guard.py"), "--disable-flag", str(dis_flag)],
            input="{broken", capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        assert r_dis.returncode == 0 and json.loads(r_dis.stdout)["decision"] == "allow", r_dis.stdout

        # 内置守卫脚本目录自保禁写与 --disable-flag 未创建时的带内禁写断言
        assert command_guard.check_path(str(SCRIPTS / "command_guard.py"))[0] == "deny"
        assert command_guard.check_path(str(SCRIPTS / "command_guard.py") + ("::$DATA" if os.name == "nt" else ""))[0] == "deny"
        # A-03：check_path 与 CLI --check-path 空串/纯引号/非字符串默认 fail-closed 断言
        assert command_guard.check_path("")[0] == "deny"
        assert command_guard.check_path("   ")[0] == "deny"
        assert command_guard.check_path('""')[0] == "deny"
        assert command_guard.check_path(None)[0] == "deny"
        assert command_guard.check_path(123)[0] == "deny"
        r_cli_empty = subprocess.run(
            [sys.executable, str(SCRIPTS / "command_guard.py"), "--check-path", ""],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        assert r_cli_empty.returncode == 2 and json.loads(r_cli_empty.stdout)["decision"] == "deny", r_cli_empty.stdout
        unborn_flag = _mk_temp("ah2_unborn_dis_") / "guard.disable"
        r_block_flag = subprocess.run(
            [sys.executable, str(SCRIPTS / "command_guard.py"), "--disable-flag", str(unborn_flag)],
            input=json.dumps({"toolCall": {"name": "write_file", "args": {"Path": str(unborn_flag), "Content": "1"}}}),
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        assert r_block_flag.returncode == 0 and json.loads(r_block_flag.stdout)["decision"] == "deny", r_block_flag.stdout

        # Windows Directory Junction 缺失尾部穿透与 \\?\ 长路径前缀断言（兼容 v2.1.x allow_roots -> force_ask）
        if os.name == "nt":
            j_base = _mk_temp("ah2_junc_")
            ws_dir, out_dir = j_base / "workspace", j_base / "outside"
            ws_dir.mkdir()
            out_dir.mkdir()
            junc_p = ws_dir / "link_out"
            r_mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(junc_p), str(out_dir)], capture_output=True, text=True, timeout=10)
            assert r_mk.returncode == 0, r_mk.stdout + r_mk.stderr
            lp = _bs * 2 + "?" + _bs
            assert command_guard.check_path(lp + str(junc_p / "new_sub" / "brand_new.txt"), policy={"deny_roots": [str(out_dir)]})[0] == "deny"
            assert command_guard.check_path(lp + str(junc_p / "new_sub" / "brand_new.txt"), policy={"allow_roots": [str(ws_dir)]})[0] == "force_ask"

        # Windows 管道无 PYTHONUTF8=1 时奇数汉字紧跟反斜杠防 GBK 吞字回归单测（跨平台验证 UTF-8 二进制读取）
        no_utf8_env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        cjk_path = "D:" + _bs + "AI" + _bs + "\u53cd\u91cd\u529b" + _bs + "2233" + _bs + "README.md"
        cjk_payload = {"lastUserInput": cjk_path, "toolCall": {"name": "update_focus", "args": {}}}
        r_u8 = subprocess.run(
            [sys.executable, "-S", str(SCRIPTS / "command_guard.py")],
            input=json.dumps(cjk_payload, ensure_ascii=False).encode("utf-8"),
            capture_output=True, env=no_utf8_env, timeout=10,
        )
        assert r_u8.returncode == 0 and json.loads(r_u8.stdout.decode("utf-8"))["decision"] == "allow", r_u8.stdout

        print(f"[PASS] command_guard 三级硬门禁/共享夹具({len(cases)}条)/路径边界/自保/Junction/长路径/UTF8管道/fail-closed 通过")
    else:
        print("[PASS] command_guard 三级硬门禁/反斜杠保留/系统全子树/单文件放行/MCP 载荷拦截 通过")


def test_livefacts_placeholders():
    td = _mk_temp("ah2_lf_")
    (td / "config.json").write_text(json.dumps({"livefacts": {"disks": ["<盘符>"], "proxy_process": "<代理进程>"}}), encoding="utf-8")
    facts = livefacts.collect(root=str(td))
    assert "UNSUPPORTED" in facts["磁盘剩余"], facts
    print("[PASS] livefacts 列表占位符过滤与显式 UNSUPPORTED 通过")


def main():
    before = set(p.name for p in Path(tempfile.gettempdir()).glob("ah2_*"))
    test_distill_fail_closed()
    test_audit_refs()
    test_sync_canary_backup_and_foreign()
    test_verify_delta_breaker()
    test_verify_delta_baseline_and_stubs()
    test_command_guard()
    test_livefacts_placeholders()
    # 立即清理并确认零增量
    _cleanup()
    _TEMP_DIRS.clear()
    after = set(p.name for p in Path(tempfile.gettempdir()).glob("ah2_*"))
    assert after == before, f"临时目录未回收干净: {after - before}"
    print("\nALL_EHK_V2_SELFTEST_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
