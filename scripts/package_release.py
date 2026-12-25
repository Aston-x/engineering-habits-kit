#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""package_release.py —— 单一源校验、全量版本一致性检查、脱敏门禁与可复现打包。

设计原则（v2.1.1）：
  - 彻底单一源：不再往仓库内 antigravity-plugin/engineering-habits-kit/ 写入重复副本；
    打包 engineering-habits-kit-plugin.zip 时直接从骨架目录与仓库根目录唯一源流式组装。
  - 可复现打包：统一固定 zip 条目时间戳与规范路径顺序。
  - 全仓版本门禁：强制核对清单、UI、MCP、规则、文档与核心脚本全部与 plugins-catalog.json 版本一致。

用法：
  python scripts/package_release.py
  python scripts/package_release.py --words <本地敏感词表.txt>
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS_DIR = os.path.join(ROOT, "skills")
PLUGIN_DIR = os.path.join(ROOT, "antigravity-plugin", "engineering-habits-kit")
STANDALONE_DIR = os.path.join(ROOT, "standalone-rules")
RELEASE_DIR = os.path.join(ROOT, "release")

INTEGRITY_SCRIPT = os.path.join(SKILLS_DIR, "windows-agent-pitfalls", "scripts", "check_text_integrity.py")
DISTILL_SCRIPT = os.path.join(SKILLS_DIR, "cross-agent-rules-sync", "scripts", "distill_check.py")

ALLOWED_PLUGIN_FIELDS = {
    "name", "displayName", "version", "description", "logo",
    "suggestedPrompts", "author", "homepage", "repository",
}
SKIP_NAMES = {"__pycache__", ".git", ".DS_Store"}
FIXED_ZIP_DATE = (2026, 1, 1, 0, 0, 0)
FORBIDDEN_DUPLICATE_PATHS = (
    os.path.join("antigravity-plugin", "engineering-habits-kit", "skills"),
    os.path.join("antigravity-plugin", "engineering-habits-kit", "mcp", "server.mjs"),
    os.path.join("antigravity-plugin", "engineering-habits-kit", "assets", "plugins-catalog.json"),
    os.path.join("antigravity-plugin", "engineering-habits-kit", "assets", "agents-map.json"),
)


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
    """强制校验全仓声明版本号的文件均严格等于 plugins-catalog.json 的 version。"""
    errors = []
    vtag = f"v{version}"
    must_contain = {
        "README.md": vtag,
        os.path.join("antigravity-plugin", "engineering-habits-kit", "README.md"): vtag,
        os.path.join("standalone-rules", "AGENTS.core.md"): vtag,
        os.path.join("antigravity-plugin", "engineering-habits-kit", "rules", "AGENTS.md"): vtag,
        os.path.join("mcp", "server.mjs"): f"'{version}'",
        os.path.join("mcp", "ui-src", "panel-app.js"): f"'{version}'",
        os.path.join("scripts", "open_plugin_selector.py"): f"'{version}'",
        os.path.join("skills", "cross-agent-rules-sync", "SKILL.md"): vtag,
        os.path.join("skills", "cross-agent-rules-sync", "references", "architecture-and-distillation.md"): vtag,
        os.path.join("skills", "cross-agent-rules-sync", "resources", "evals", "E1-E5-rubric.md"): vtag,
        os.path.join("skills", "cross-agent-rules-sync", "scripts", "sync.py"): vtag,
        os.path.join("skills", "cross-agent-rules-sync", "scripts", "health_check.py"): vtag,
        os.path.join("skills", "cross-agent-rules-sync", "scripts", "verify_delta.py"): vtag,
        os.path.join("skills", "cross-agent-rules-sync", "scripts", "selftest.py"): vtag,
        "install.sh": version,
    }
    for rel, needle in must_contain.items():
        fp = os.path.join(ROOT, rel)
        if not os.path.isfile(fp):
            errors.append(f"版本一致性检查缺少文件: {rel}")
            continue
        txt = open(fp, "r", encoding="utf-8").read()
        if needle not in txt:
            errors.append(f"版本不一致: {rel} 未包含期望标记 {needle}")
        # 防残余不完整主次版本写法（如 v2.0 后不跟 .1）
        stale = re.findall(r"v\d+\.\d+(?![.\d])", txt)
        if stale:
            errors.append(f"版本写法未统一: {rel} 存在简写版本号 {sorted(set(stale))}（应统一为 {vtag}）")
    return errors


def validate_plugin():
    """校验唯一源边界、plugin.json、catalog 锁版本、UI 内嵌数据与安装脚本编码/权限。"""
    errors = []

    # 1. 严禁重新引入仓库内重复镜像副本
    for dup_rel in FORBIDDEN_DUPLICATE_PATHS:
        if os.path.exists(os.path.join(ROOT, dup_rel)):
            errors.append(f"检测到禁止的重复镜像副本（应保持单一源）: {dup_rel}")

    manifest = os.path.join(PLUGIN_DIR, "plugin.json")
    if not os.path.isfile(manifest):
        return ["缺少 plugin.json"]

    with open(manifest, "r", encoding="utf-8") as f:
        data = json.load(f)

    extra = set(data.keys()) - ALLOWED_PLUGIN_FIELDS
    if extra:
        errors.append(f"plugin.json 包含未受支持的顶层字段: {sorted(extra)}")
    if not re.match(r"^[a-z0-9-]+$", str(data.get("name", ""))):
        errors.append("plugin.json name 必须为小写 kebab-case")
    logo = data.get("logo")
    if logo and not os.path.isfile(os.path.join(PLUGIN_DIR, logo.replace("/", os.sep))):
        errors.append(f"plugin.json logo 文件不存在: {logo}")
    prompts = data.get("suggestedPrompts", [])
    if not isinstance(prompts, list) or len(prompts) > 3:
        errors.append("plugin.json suggestedPrompts 须为不超过 3 条的数组")

    rules_md = os.path.join(PLUGIN_DIR, "rules", "AGENTS.md")
    if not os.path.isfile(rules_md):
        errors.append("缺少插件常驻规则 rules/AGENTS.md")
    else:
        raw = open(rules_md, "rb").read()
        if len(raw) > 24000:
            errors.append(f"rules/AGENTS.md 大小 ({len(raw)} B) 超出 24,000 B 单文件上限")
        if raw.startswith(b"---\n") or raw.startswith(b"---\r\n"):
            errors.append("插件内 rules/AGENTS.md 不应包含 YAML frontmatter")

    mcp_cfg = os.path.join(PLUGIN_DIR, "mcp_config.json")
    if not os.path.isfile(mcp_cfg):
        errors.append("缺少插件 mcp_config.json")
    else:
        try:
            with open(mcp_cfg, "r", encoding="utf-8") as f:
                cfg_data = json.load(f)
            if "panel" not in cfg_data.get("mcpServers", {}):
                errors.append("mcp_config.json 缺少 mcpServers.panel 定义")
        except Exception as exc:
            errors.append(f"mcp_config.json JSON 解析失败: {exc}")

    # 校验插件骨架与根目录唯一源资产齐备
    for req_p in (
        os.path.join(PLUGIN_DIR, "assets", "plugins-panel.html"),
        os.path.join(ROOT, "mcp", "server.mjs"),
        os.path.join(ROOT, "plugins-catalog.json"),
        os.path.join(ROOT, "agents-map.json"),
        os.path.join(ROOT, "LICENSE"),
        os.path.join(ROOT, "install.bat"),
        os.path.join(ROOT, "install.ps1"),
        os.path.join(ROOT, "install.sh"),
        os.path.join(ROOT, ".gitattributes"),
        os.path.join(ROOT, "plugins-portal", "index.html"),
        os.path.join(ROOT, "docs", "china-agents-commands.md"),
    ):
        if not os.path.isfile(req_p) or os.path.getsize(req_p) == 0:
            errors.append(f"缺少必要非空文件: {os.path.relpath(req_p, ROOT)}")

    # 校验版本号一致性、锁版本与离线页内嵌 catalog
    cat_path = os.path.join(ROOT, "plugins-catalog.json")
    if os.path.isfile(cat_path):
        cat_raw = open(cat_path, "r", encoding="utf-8").read().strip()
        cat_data = json.loads(cat_raw)
        cat_ver = str(cat_data.get("version", ""))
        if cat_ver != str(data.get("version", "")):
            errors.append(f"版本号不一致: plugin.json={data.get('version')} vs plugins-catalog.json={cat_ver}")
        else:
            errors.extend(validate_version_consistency(cat_ver))
        for opt in cat_data.get("optionalPlugins", []):
            oid = opt.get("id", "?")
            if opt.get("installKind") == "git-plugin":
                if not str(opt.get("ref") or "").strip():
                    errors.append(f"plugins-catalog.json: {oid} 缺少锁定 ref/tag")
                commit = str(opt.get("commit") or "").strip()
                if not re.match(r"^[0-9a-f]{40}$", commit, re.IGNORECASE):
                    errors.append(f"plugins-catalog.json: {oid} 缺少合法 40 位 commit SHA")
            npx_cfg = opt.get("mcpNpxConfig")
            if isinstance(npx_cfg, dict):
                npx_args = [str(a) for a in npx_cfg.get("args", [])]
                for a in npx_args:
                    if "@latest" in a:
                        errors.append(f"plugins-catalog.json: {oid} mcpNpxConfig 禁止使用 @latest: {a}")
                if npx_args and npx_args[0] == "-y" and len(npx_args) >= 2 and "@" not in npx_args[1]:
                    errors.append(f"plugins-catalog.json: {oid} mcpNpxConfig 未锁定包版本: {npx_args[1]}")
        portal_path = os.path.join(ROOT, "plugins-portal", "index.html")
        if os.path.isfile(portal_path):
            portal_txt = open(portal_path, "r", encoding="utf-8").read()
            if cat_raw not in portal_txt:
                errors.append("plugins-portal/index.html 内嵌 catalog 与 plugins-catalog.json 不一致，请重跑 mcp/build_ui.py")

    # 校验 build_ui.py 依赖锁定（禁止裸包名）
    build_ui_p = os.path.join(ROOT, "mcp", "build_ui.py")
    if os.path.isfile(build_ui_p):
        btxt = open(build_ui_p, "r", encoding="utf-8").read()
        if re.search(r'"(?:@modelcontextprotocol/ext-apps|esbuild)"\s*(?:,|\])', btxt) and "install" in btxt:
            for ln in btxt.splitlines():
                if '"install"' in ln and re.search(r'"(?:@modelcontextprotocol/ext-apps|esbuild)"', ln):
                    errors.append(f"mcp/build_ui.py 存在未锁版本的裸 npm 包名: {ln.strip()}")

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

    for html_rel in (
        os.path.join(PLUGIN_DIR, "assets", "plugins-panel.html"),
        os.path.join(ROOT, "plugins-portal", "index.html"),
    ):
        if os.path.isfile(html_rel):
            try:
                txt = open(html_rel, "r", encoding="utf-8").read()
                if "\ufffd" in txt:
                    errors.append(f"HTML 资产含替换坏字符 U+FFFD: {html_rel}")
            except UnicodeDecodeError as exc:
                errors.append(f"HTML 资产 UTF-8 解码失败 ({html_rel}): {exc}")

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


def build_releases(skill_names, words_path=""):
    print("3. 打包生成可复现分发压缩包 -> release/")
    os.makedirs(RELEASE_DIR, exist_ok=True)
    for old in os.listdir(RELEASE_DIR):
        p = os.path.join(RELEASE_DIR, old)
        if os.path.isfile(p):
            os.remove(p)

    zips = []
    # 1. 独立单 Skill zip
    for name in skill_names:
        out_zip = os.path.join(RELEASE_DIR, f"{name}.zip")
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            add_dir_to_zip(zf, os.path.join(SKILLS_DIR, name), name)
        zips.append(out_zip)

    # 2. 全技能 + 通用常驻规则全家桶 zip
    all_zip = os.path.join(RELEASE_DIR, "skills-all-in-one.zip")
    with zipfile.ZipFile(all_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in skill_names:
            add_dir_to_zip(zf, os.path.join(SKILLS_DIR, name), f"skills/{name}")
        add_dir_to_zip(zf, STANDALONE_DIR, "standalone-rules")
        _write_zip_file_repro(zf, os.path.join(ROOT, "README.md"), "README.md")
    zips.append(all_zip)

    # 3. Antigravity Plugin zip（流式组装插件骨架 + 根目录唯一源，工作树零重复）
    plugin_zip = os.path.join(RELEASE_DIR, "engineering-habits-kit-plugin.zip")
    with zipfile.ZipFile(plugin_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        add_dir_to_zip(zf, PLUGIN_DIR, "engineering-habits-kit")
        for name in skill_names:
            add_dir_to_zip(zf, os.path.join(SKILLS_DIR, name), f"engineering-habits-kit/skills/{name}")
        _write_zip_file_repro(zf, os.path.join(ROOT, "mcp", "server.mjs"), "engineering-habits-kit/mcp/server.mjs")
        _write_zip_file_repro(zf, os.path.join(ROOT, "plugins-catalog.json"), "engineering-habits-kit/assets/plugins-catalog.json")
        _write_zip_file_repro(zf, os.path.join(ROOT, "agents-map.json"), "engineering-habits-kit/assets/agents-map.json")
    zips.append(plugin_zip)

    manifest_path = os.path.join(RELEASE_DIR, "MANIFEST.sha256.txt")
    lines = []
    for zp in zips:
        digest = sha256_file(zp)
        size = os.path.getsize(zp)
        bn = os.path.basename(zp)
        lines.append(f"{digest}  {bn} ({size} bytes)")
        print(f"   [已生成] {bn} ({size} B)")
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")

    print("4. 复扫打包产物 (.zip) 内部条目脱敏门禁")
    for zp in zips:
        zcmd = [sys.executable, DISTILL_SCRIPT, zp]
        if words_path:
            zcmd.extend(["--words", words_path])
        if not run_check_script(zcmd, f"distill_check.py ({os.path.basename(zp)})"):
            print(f"   [失败] 打包产物脱敏门禁未通过: {os.path.basename(zp)}")
            return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description="校验并打包 Skill 与 Antigravity Plugin（单一源无重复）")
    parser.add_argument("--words", default="", help="可选的本地敏感词表文件（仅本地扫描用，不打包）")
    args = parser.parse_args()

    skill_names = list_skill_names()
    print(f"1. 校验 Skill、单一源与全仓版本一致性（技能 {len(skill_names)} 个: {', '.join(skill_names)}）")
    errs = []
    for name in skill_names:
        errs.extend(validate_skill(os.path.join(SKILLS_DIR, name)))
    errs.extend(validate_plugin())
    if errs:
        for e in errs:
            print(f"   [规范错误] {e}")
        return 1
    print("   [通过] 所有 Skill、唯一源边界、版本一致性与 Plugin 清单均合规。")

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
