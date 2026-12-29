#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""package_release.py —— 单一源校验、全仓版本一致性检查、脱敏门禁与可复现打包（v2.3.0）。

用法：
  python scripts/package_release.py
  python scripts/package_release.py --words <本地敏感词表.txt>
"""

import argparse
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS_DIR = os.path.join(ROOT, "skills")
STANDALONE_DIR = os.path.join(ROOT, "standalone-rules")
RELEASE_DIR = os.path.join(ROOT, "release")
VERSION_FILE = os.path.join(ROOT, "VERSION")

INTEGRITY_SCRIPT = os.path.join(SKILLS_DIR, "windows-agent-pitfalls", "scripts", "check_text_integrity.py")
DISTILL_SCRIPT = os.path.join(SKILLS_DIR, "cross-agent-rules-sync", "scripts", "distill_check.py")

SKIP_NAMES = {"__pycache__", ".git", ".DS_Store"}
FIXED_ZIP_DATE = (2026, 1, 1, 0, 0, 0)
FORBIDDEN_LEGACY_PATHS = (
    "antigravity-plugin",
    "mcp",
    "plugins-portal",
    "plugins-catalog.json",
    os.path.join("scripts", "open_plugin_selector.py"),
)


def read_version():
    if not os.path.isfile(VERSION_FILE):
        return ""
    return open(VERSION_FILE, "r", encoding="utf-8").read().strip()


def list_skill_names():
    return sorted(
        d for d in os.listdir(SKILLS_DIR)
        if os.path.isdir(os.path.join(SKILLS_DIR, d)) and d not in SKIP_NAMES
    )


def validate_skill(skill_dir):
    """校验单个 Skill 的 frontmatter、命名规范与相对链接有效性。"""
    errors = []
    dir_name = os.path.basename(skill_dir)
    skill_md = os.path.join(skill_dir, "SKILL.md")
    if not os.path.isfile(skill_md):
        return [f"缺少 SKILL.md: {skill_dir}"]

    with open(skill_md, "r", encoding="utf-8") as f:
        text = f.read()

    m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not m:
        errors.append(f"{dir_name}/SKILL.md 缺少合法 YAML frontmatter")
    else:
        fm = m.group(1)
        nm = re.search(r"(?m)^name:\s*([a-z0-9-]+)\s*$", fm)
        if not nm:
            errors.append(f"{dir_name}/SKILL.md 的 name 缺失或不符合小写连字符规范")
        elif nm.group(1) != dir_name:
            errors.append(f"{dir_name}/SKILL.md 的 name ({nm.group(1)}) 与目录名 ({dir_name}) 不一致")
        if not re.search(r"(?m)^description:\s*\S+", fm):
            errors.append(f"{dir_name}/SKILL.md 缺少 description")

    for link in re.findall(r"\[[^\]]+\]\((\./[^)#]+)\)", text):
        rel_target = link[2:].rstrip("/")
        full_target = os.path.join(skill_dir, rel_target.replace("/", os.sep))
        if not os.path.exists(full_target):
            errors.append(f"{dir_name}/SKILL.md 存在失效相对链接: {link}")

    return errors


def validate_version_consistency(version):
    """强制校验面向用户的声明文件与安装器版本号均严格等于 VERSION（解耦内部脚本注释）。"""
    errors = []
    vtag = f"v{version}"
    must_contain = {
        "README.md": vtag,
        "README.zh-CN.md": vtag,
        os.path.join("standalone-rules", "AGENTS.core.md"): vtag,
        os.path.join("standalone-rules", "AGENTS.core.en.md"): vtag,
        os.path.join("skills", "cross-agent-rules-sync", "SKILL.md"): vtag,
        os.path.join("site", "index.html"): vtag,
        os.path.join("site", "data.js"): version,
        "install.sh": version,
        "install.ps1": version,
    }
    for rel, needle in must_contain.items():
        fp = os.path.join(ROOT, rel)
        if not os.path.isfile(fp):
            errors.append(f"版本一致性检查缺少文件: {rel}")
            continue
        txt = open(fp, "r", encoding="utf-8-sig").read()
        if needle not in txt:
            errors.append(f"版本不一致: {rel} 未包含期望标记 {needle}")
        stale = re.findall(r"v\d+\.\d+(?![.\d])", txt)
        if stale:
            errors.append(f"版本写法未统一: {rel} 存在简写版本号 {sorted(set(stale))}（应统一为 {vtag}）")
    return errors


def validate_repo_structure():
    """校验主干精简边界、版本、必要文件与安装脚本编码/权限。"""
    errors = []

    for legacy_rel in FORBIDDEN_LEGACY_PATHS:
        if os.path.exists(os.path.join(ROOT, legacy_rel)):
            errors.append(f"检测到已剔除的非主干路径: {legacy_rel}")

    version = read_version()
    if not re.match(r"^\d+\.\d+\.\d+$", version):
        errors.append(f"VERSION 文件缺失或格式非法: {version!r}")
    else:
        errors.extend(validate_version_consistency(version))

    for req_p in (
        os.path.join(ROOT, "VERSION"),
        os.path.join(ROOT, "README.md"),
        os.path.join(ROOT, "README.zh-CN.md"),
        os.path.join(ROOT, "agents-map.json"),
        os.path.join(ROOT, "LICENSE"),
        os.path.join(ROOT, "install.bat"),
        os.path.join(ROOT, "install.ps1"),
        os.path.join(ROOT, "install.sh"),
        os.path.join(ROOT, ".gitattributes"),
        os.path.join(STANDALONE_DIR, "AGENTS.core.md"),
        os.path.join(STANDALONE_DIR, "AGENTS.core.en.md"),
        os.path.join(SKILLS_DIR, "cross-agent-rules-sync", "resources", "core_rules.json"),
        os.path.join(SKILLS_DIR, "cross-agent-rules-sync", "resources", "core_rules_snippet.md"),
        os.path.join(SKILLS_DIR, "cross-agent-rules-sync", "resources", "core_rules_snippet.en.md"),
        os.path.join(ROOT, "docs", "agents-commands.md"),
        os.path.join(ROOT, "docs", "china-agents-commands.md"),
        os.path.join(ROOT, "site", "index.html"),
        os.path.join(ROOT, "site", "styles.css"),
        os.path.join(ROOT, "site", "data.js"),
        os.path.join(ROOT, "site", "app.js"),
    ):
        if not os.path.isfile(req_p) or os.path.getsize(req_p) == 0:
            errors.append(f"缺少必要非空文件: {os.path.relpath(req_p, ROOT)}")

    # 校验 install.bat / install.ps1 / install.sh 编码、换行与 Git 可执行位
    bat_p = os.path.join(ROOT, "install.bat")
    if os.path.isfile(bat_p):
        braw = open(bat_p, "rb").read()
        if braw.startswith(b"\xef\xbb\xbf"):
            errors.append("install.bat 不应包含 UTF-8 BOM")
        if b"\n" in braw.replace(b"\r\n", b""):
            errors.append("install.bat 存在裸 LF 换行（必须纯 CRLF）")
    ps1_p = os.path.join(ROOT, "install.ps1")
    if os.path.isfile(ps1_p):
        praw = open(ps1_p, "rb").read()
        if not praw.startswith(b"\xef\xbb\xbf"):
            errors.append("install.ps1 缺少 UTF-8 BOM（PS 5.1 兼容性要求）")
        if b"\n" in praw.replace(b"\r\n", b""):
            errors.append("install.ps1 存在裸 LF 换行（必须纯 CRLF）")
    sh_p = os.path.join(ROOT, "install.sh")
    if os.path.isfile(sh_p):
        sraw = open(sh_p, "rb").read()
        if sraw.startswith(b"\xef\xbb\xbf"):
            errors.append("install.sh 不应包含 UTF-8 BOM")
        if b"\r\n" in sraw:
            errors.append("install.sh 包含 CRLF（必须纯 LF）")
        gm = subprocess.run(
            ["git", "-C", ROOT, "ls-files", "-s", "install.sh"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if gm.returncode == 0 and gm.stdout.strip() and not gm.stdout.strip().startswith("100755"):
            errors.append(f"install.sh Git 索引缺少可执行位 100755: {gm.stdout.strip()}")

    return errors


def run_check_script(cmd, label):
    print(f"   运行 {label}...")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (proc.stdout or "").splitlines():
        if line.strip():
            print(f"     {line}")
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr)
        return False
    return True


def _write_zip_file_repro(zf, src_path, arc_name):
    zi = zipfile.ZipInfo(arc_name, date_time=FIXED_ZIP_DATE)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = (0o755 if arc_name.endswith(".sh") else 0o644) << 16
    with open(src_path, "rb") as f:
        zf.writestr(zi, f.read())


def add_dir_to_zip(zf, src_dir, arc_prefix):
    for root, dirs, fnames in os.walk(src_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_NAMES)
        for fn in sorted(fnames):
            if fn in SKIP_NAMES or fn.endswith(".pyc"):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, src_dir).replace("\\", "/")
            arc = f"{arc_prefix}/{rel}" if arc_prefix else rel
            _write_zip_file_repro(zf, full, arc)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_reparse_or_link(p):
    """兼容 Windows Python 3.11 NTFS Junction / Symlink 与 POSIX 符号链接检测。"""
    if os.path.islink(p):
        return True
    if hasattr(os.path, "isjunction") and os.path.isjunction(p):
        return True
    try:
        st = os.lstat(p)
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            return True
    except OSError:
        return True
    return False


def _atomic_publish_dir(staging_dir, target_dir):
    """将已通过全部门禁校验的 staging_dir 原子发布至 target_dir；异常时完整回滚原目录。"""
    target_abs = os.path.abspath(target_dir)
    parent_dir = os.path.dirname(target_abs)
    os.makedirs(parent_dir, exist_ok=True)

    if os.path.lexists(target_abs) and (_is_reparse_or_link(target_abs) or not os.path.isdir(target_abs)):
        raise RuntimeError(f"发布目标路径非普通实体目录（可能是符号链接/Junction 或普通文件），拒绝覆盖: {target_abs}")

    if not os.path.exists(target_abs):
        os.replace(staging_dir, target_abs)
        return

    backup_dir = tempfile.mkdtemp(prefix=".release_backup_", dir=parent_dir)
    os.rmdir(backup_dir)
    try:
        os.rename(target_abs, backup_dir)
    except OSError:
        # Windows 下若 target_dir 目录句柄被资源管理器或终端占用，回退至同卷带完整备份的文件级事务切换
        os.makedirs(backup_dir, exist_ok=True)
        for entry in os.listdir(target_abs):
            ep = os.path.join(target_abs, entry)
            if _is_reparse_or_link(ep):
                shutil.rmtree(backup_dir, ignore_errors=True)
                raise RuntimeError(f"发布目标目录内包含符号链接/重解析点条目，拒绝覆盖: {ep}")
        old_files = [
            fn for fn in os.listdir(target_abs)
            if os.path.isfile(os.path.join(target_abs, fn))
        ]
        # 阶段 A：纯备份拷贝（尚未触碰 target_abs，若拷贝失败直接清理 backup_dir 并抛错，原目录 100% 不变）
        try:
            for fn in old_files:
                src_f = os.path.join(target_abs, fn)
                dst_f = os.path.join(backup_dir, fn)
                shutil.copy2(src_f, dst_f)
                if os.path.getsize(dst_f) != os.path.getsize(src_f):
                    raise IOError(f"备份文件大小校验不一致: {fn}")
        except Exception:
            shutil.rmtree(backup_dir, ignore_errors=True)
            raise

        # 阶段 B：文件级替换（仅在此阶段异常时才从已完整验证的 backup_dir 回滚）
        rollback_failed = False
        try:
            new_files = sorted(os.listdir(staging_dir))
            new_set = set(new_files)
            for fn in new_files:
                os.replace(os.path.join(staging_dir, fn), os.path.join(target_abs, fn))
            for fn in old_files:
                if fn not in new_set:
                    os.remove(os.path.join(target_abs, fn))
        except Exception as replace_exc:
            try:
                for cur_fn in list(os.listdir(target_abs)):
                    cur_p = os.path.join(target_abs, cur_fn)
                    if os.path.isfile(cur_p) and not _is_reparse_or_link(cur_p):
                        os.remove(cur_p)
                for fn in old_files:
                    shutil.copy2(os.path.join(backup_dir, fn), os.path.join(target_abs, fn))
            except Exception as rb_exc:
                rollback_failed = True
                raise RuntimeError(
                    f"文件级发布切换失败且自动回滚异常，已保留完整备份目录供恢复: {backup_dir} "
                    f"(replace_err={replace_exc}; rollback_err={rb_exc})"
                ) from replace_exc
            raise
        finally:
            if not rollback_failed:
                shutil.rmtree(backup_dir, ignore_errors=True)
            shutil.rmtree(staging_dir, ignore_errors=True)
        return

    try:
        os.rename(staging_dir, target_abs)
    except Exception as swap_exc:
        if not os.path.exists(target_abs) and os.path.exists(backup_dir):
            try:
                os.rename(backup_dir, target_abs)
            except Exception as rb_exc:
                raise RuntimeError(
                    f"目录级原子切换失败且回滚重命名异常，已保留原目录备份: {backup_dir} "
                    f"(swap_err={swap_exc}; rollback_err={rb_exc})"
                ) from swap_exc
        raise
    shutil.rmtree(backup_dir, ignore_errors=True)


def build_releases(skill_names, words_path=""):
    print("3. 打包生成可复现分发压缩包（同卷暂存构建 -> 复扫全绿后原子切换至 release/）")
    parent_dir = os.path.dirname(os.path.abspath(RELEASE_DIR))
    os.makedirs(parent_dir, exist_ok=True)
    staging_dir = tempfile.mkdtemp(prefix=".release_staging_", dir=parent_dir)
    try:
        zips = []
        # 1. 独立单 Skill zip（写入暂存区）
        for name in skill_names:
            out_zip = os.path.join(staging_dir, f"{name}.zip")
            with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                add_dir_to_zip(zf, os.path.join(SKILLS_DIR, name), name)
            zips.append(out_zip)

        # 2. 全技能 + 通用常驻规则全家桶 zip（写入暂存区）
        all_zip = os.path.join(staging_dir, "skills-all-in-one.zip")
        with zipfile.ZipFile(all_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name in skill_names:
                add_dir_to_zip(zf, os.path.join(SKILLS_DIR, name), f"skills/{name}")
            add_dir_to_zip(zf, STANDALONE_DIR, "standalone-rules")
            for extra in ("VERSION", "agents-map.json", "install.bat", "install.ps1", "install.sh", "README.md", "README.zh-CN.md"):
                ep = os.path.join(ROOT, extra)
                if os.path.isfile(ep):
                    _write_zip_file_repro(zf, ep, extra)
        zips.append(all_zip)

        manifest_path = os.path.join(staging_dir, "MANIFEST.sha256.txt")
        lines = []
        for zp in zips:
            digest = sha256_file(zp)
            size = os.path.getsize(zp)
            bn = os.path.basename(zp)
            lines.append(f"{digest}  {bn} ({size} bytes)")
            print(f"   [暂存生成] {bn} ({size} B)")
        with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")

        print("4. 复扫暂存打包产物 (.zip) 内部条目脱敏门禁")
        for zp in zips:
            zcmd = [sys.executable, DISTILL_SCRIPT, zp]
            if words_path:
                zcmd.extend(["--words", words_path])
            if not run_check_script(zcmd, f"distill_check.py ({os.path.basename(zp)})"):
                print(f"   [失败] 打包产物脱敏门禁未通过（已保留原 release/ 未改动）: {os.path.basename(zp)}")
                return 1

        _atomic_publish_dir(staging_dir, RELEASE_DIR)
        print("5. 原子切换完成 -> release/")
        return 0
    finally:
        if os.path.exists(staging_dir):
            shutil.rmtree(staging_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="校验并打包跨 Agent 规则与基础工程 Skill 套件")
    parser.add_argument("--words", default="", help="可选的本地敏感词表文件（仅本地扫描用，不打包）")
    args = parser.parse_args()

    skill_names = list_skill_names()
    print(f"1. 校验 Skill、主干边界与全仓版本一致性（技能 {len(skill_names)} 个: {', '.join(skill_names)}）")
    errs = []
    for name in skill_names:
        errs.extend(validate_skill(os.path.join(SKILLS_DIR, name)))
    errs.extend(validate_repo_structure())
    if errs:
        for e in errs:
            print(f"   [规范错误] {e}")
        return 1
    print("   [通过] 所有 Skill、主干边界与版本一致性均合规。")

    print("2. 执行文本/脚本完整性与脱敏扫描")
    if not run_check_script([sys.executable, INTEGRITY_SCRIPT, ROOT], "check_text_integrity.py"):
        print("   [失败] 文本或脚本完整性检查未通过。")
        return 1

    distill_cmd = [sys.executable, DISTILL_SCRIPT, ROOT, "--no-zip", "--skip-gitignored"]
    if args.words:
        distill_cmd.extend(["--words", args.words])
    if not run_check_script(distill_cmd, "distill_check.py"):
        print("   [失败] 脱敏扫描检测到敏感词或绝对路径残留。")
        return 1

    return build_releases(skill_names, words_path=args.words)


if __name__ == "__main__":
    sys.exit(main())
