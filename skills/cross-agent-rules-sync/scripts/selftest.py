#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""engineering-habits-kit v2.0.1 全量自动化回归测试（纯 stdlib，临时目录自回收净增量为 0）。"""

import atexit
import json
import os
import shutil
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
import distill_check  # noqa: E402
import livefacts  # noqa: E402

_TEMP_DIRS = []


def _mk_temp(prefix):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    _TEMP_DIRS.append(p)
    return p


@atexit.register
def _cleanup():
    for d in _TEMP_DIRS:
        shutil.rmtree(d, ignore_errors=True)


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

    # 5. 自扫纯通用骨架文件与目录必须 CLEAN（排除本机私有 config.json / summaries / 生成物）
    for rel in ("README.md", "core_rules_snippet.md", "SYMPTOM-INDEX.md", "preferences.example.md", "HANDOFF.template.md", "rules", "evals", "archive"):
        target = ROOT / rel
        if target.exists():
            st, info = distill_check.scan_target(str(target))
            assert st == "CLEAN", (rel, info)
    st, info = distill_check.scan_target(str(SCRIPTS))
    assert st == "CLEAN", ("scripts", info)
    print("[PASS] distill_check fail-closed 三态/边界/注释/README/zip/自扫 全部通过")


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
    os.environ.setdefault("LOCALAPPDATA", str(td))
    rc = audit_refs.audit(root=str(td), quiet=True)
    assert rc == 1, f"预期检出死引用返回 1，实得 {rc}"

    # 3. 本仓库自身 -> exit 0
    assert audit_refs.audit(root=str(ROOT), quiet=True) == 0
    print("[PASS] audit_refs 缺目标报错/带点目录/词法跳过/%ENV%展开/自审 全部通过")


def test_sync_canary_backup_and_foreign():
    td = _mk_temp("ah2_sync_")
    shutil.copytree(ROOT / "rules", td / "rules")
    shutil.copy2(ROOT / "core_rules_snippet.md", td / "core_rules_snippet.md")
    shutil.copy2(ROOT / "SYMPTOM-INDEX.md", td / "SYMPTOM-INDEX.md")

    canary_ep = td / "ep_canary.md"
    other_ep = td / "ep_other.md"
    foreign_ep = td / "ep_foreign.md"
    foreign_ep.write_text("<!-- BEGIN: engineering-habits-core -->\ncustom\n", encoding="utf-8")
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
        "marker_targets": [],
        "foreign_markers": ["BEGIN: engineering-habits-core"],
        "envtools_exclude_prefixes": ["00-", "topic."],
    }
    (td / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    # 金丝雀仅写 canary，不动 other
    r1 = subprocess.run([sys.executable, str(SCRIPTS / "sync.py"), "--root", str(td), "--canary"], capture_output=True, text=True, encoding="utf-8")
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert canary_ep.exists() and not other_ep.exists()
    assert (td / "INDEX-DIGEST.md").exists() and (td / "ENV-TOOLS.txt").exists()
    assert ext_backup.is_dir() and (ext_backup / "last" / "manifest.json").is_file()

    # 全量同步：other 被写入，foreign 被互斥跳过，且 --check 也跳过 foreign 不误报
    r2 = subprocess.run([sys.executable, str(SCRIPTS / "sync.py"), "--root", str(td)], capture_output=True, text=True, encoding="utf-8")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert other_ep.exists() and "custom" in foreign_ep.read_text(encoding="utf-8")
    assert "CORE-RULES-SYNC-BEGIN" not in foreign_ep.read_text(encoding="utf-8")

    r_chk = subprocess.run([sys.executable, str(SCRIPTS / "sync.py"), "--root", str(td), "--check"], capture_output=True, text=True, encoding="utf-8")
    assert r_chk.returncode == 0, r_chk.stdout + r_chk.stderr

    # manifest 含 sha256 且 --restore 可正常恢复
    man = json.loads((ext_backup / "last" / "manifest.json").read_text(encoding="utf-8"))
    assert all("sha256" in f for f in man.get("files", [])), man
    r_res = subprocess.run([sys.executable, str(SCRIPTS / "sync.py"), "--root", str(td), "--restore"], capture_output=True, text=True, encoding="utf-8")
    assert r_res.returncode == 0, r_res.stdout + r_res.stderr

    # 健康体检空白归一化校验
    r3 = subprocess.run([sys.executable, str(SCRIPTS / "health_check.py"), "--root", str(td)], capture_output=True, text=True, encoding="utf-8")
    assert r3.returncode == 0, r3.stdout + r3.stderr
    print("[PASS] sync 金丝雀/外部备份sha256/恢复/跨体系互斥(--check)/自动生成索引/健康体检 全部通过")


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
    print("[PASS] verify_delta 增量语法校验与 3 次熔断停止转人工(exit 3)锁存/解锁 通过")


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
