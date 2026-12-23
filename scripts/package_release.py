#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""package_release.py —— 同步技能至插件、全量规范/文本/脱敏校验并打包分发压缩包。

用法：
  python scripts/package_release.py
  python scripts/package_release.py --words <本地敏感词表.txt>
"""

import argparse
import hashlib
import json
import os
import re
import shutil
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
PLUGIN_SKILLS_DIR = os.path.join(PLUGIN_DIR, "skills")
STANDALONE_DIR = os.path.join(ROOT, "standalone-rules")
RELEASE_DIR = os.path.join(ROOT, "release")

INTEGRITY_SCRIPT = os.path.join(SKILLS_DIR, "windows-agent-pitfalls", "scripts", "check_text_integrity.py")
DISTILL_SCRIPT = os.path.join(SKILLS_DIR, "cross-agent-rules-sync", "scripts", "distill_check.py")

ALLOWED_PLUGIN_FIELDS = {
    "name", "displayName", "version", "description", "logo",
    "suggestedPrompts", "author", "homepage", "repository", "disabled",
}
SKIP_NAMES = {"__pycache__", ".git", ".DS_Store"}


def sync_skills_to_plugin():
    """将 skills/、mcp/server.mjs 与 plugins-catalog.json 单一源同步到插件目录。"""
    print("1. 同步单一源资产 -> antigravity-plugin/engineering-habits-kit/")
    if os.path.exists(PLUGIN_SKILLS_DIR):
        shutil.rmtree(PLUGIN_SKILLS_DIR)
    shutil.copytree(
        SKILLS_DIR,
        PLUGIN_SKILLS_DIR,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
    )
    names = sorted(os.listdir(PLUGIN_SKILLS_DIR))

    # 同步 MCP 服务端与选装插件清单
    mcp_src = os.path.join(ROOT, "mcp", "server.mjs")
    mcp_dst = os.path.join(PLUGIN_DIR, "mcp", "server.mjs")
    if os.path.isfile(mcp_src):
        os.makedirs(os.path.dirname(mcp_dst), exist_ok=True)
        shutil.copy2(mcp_src, mcp_dst)

    cat_src = os.path.join(ROOT, "plugins-catalog.json")
    cat_dst = os.path.join(PLUGIN_DIR, "assets", "plugins-catalog.json")
    if os.path.isfile(cat_src):
        os.makedirs(os.path.dirname(cat_dst), exist_ok=True)
        shutil.copy2(cat_src, cat_dst)

    agents_src = os.path.join(ROOT, "agents-map.json")
    agents_dst = os.path.join(PLUGIN_DIR, "assets", "agents-map.json")
    if os.path.isfile(agents_src):
        os.makedirs(os.path.dirname(agents_dst), exist_ok=True)
        shutil.copy2(agents_src, agents_dst)

    print(f"   已同步 {len(names)} 个技能及 MCP/Catalog 资产: {', '.join(names)}")
    return names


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

    # 检查正文 Markdown 相对链接 ./xxx
    for link in re.findall(r"\[[^\]]+\]\((\./[^)#]+)\)", text):
        rel_target = link[2:].rstrip("/")
        full_target = os.path.join(skill_dir, rel_target.replace("/", os.sep))
        if not os.path.exists(full_target):
            errors.append(f"{dir_name}/SKILL.md 存在失效相对链接: {link}")

    return errors


def validate_plugin():
    """校验 Antigravity plugin.json 与 rules/AGENTS.md。"""
    errors = []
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
    if logo:
        logo_path = os.path.join(PLUGIN_DIR, logo.replace("/", os.sep))
        if not os.path.isfile(logo_path):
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

    # 校验 MCP App 配置、服务端脚本与预编译面板 HTML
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

    for rel_req in (
        os.path.join("mcp", "server.mjs"),
        os.path.join("assets", "plugins-panel.html"),
        os.path.join("assets", "plugins-catalog.json"),
        os.path.join("assets", "agents-map.json"),
    ):
        req_p = os.path.join(PLUGIN_DIR, rel_req)
        if not os.path.isfile(req_p) or os.path.getsize(req_p) == 0:
            errors.append(f"插件缺少非空资产文件: {rel_req}")

    # 校验一体化仓库安装器、文档与离线门户页
    for repo_req in (
        "LICENSE",
        "install.bat",
        "install.ps1",
        "install.sh",
        ".gitattributes",
        "plugins-catalog.json",
        "agents-map.json",
        os.path.join("plugins-portal", "index.html"),
        os.path.join("docs", "china-agents-commands.md"),
    ):
        rp = os.path.join(ROOT, repo_req)
        if not os.path.isfile(rp) or os.path.getsize(rp) == 0:
            errors.append(f"仓库缺少必要文件或文件为空: {repo_req}")

    # 校验 plugin.json 与 plugins-catalog.json 版本号一致性及离线页内嵌目录一致性
    cat_path = os.path.join(ROOT, "plugins-catalog.json")
    if os.path.isfile(cat_path):
        cat_raw = open(cat_path, "r", encoding="utf-8").read().strip()
        cat_data = json.loads(cat_raw)
        if str(cat_data.get("version", "")) != str(data.get("version", "")):
            errors.append(
                f"版本号不一致: plugin.json={data.get('version')} vs plugins-catalog.json={cat_data.get('version')}"
            )
        # 校验选装插件供应链锁版本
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


def add_dir_to_zip(zf, src_dir, arc_prefix):
    for root, dirs, fnames in os.walk(src_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_NAMES)
        for fn in sorted(fnames):
            if fn in SKIP_NAMES or fn.endswith(".pyc"):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, src_dir).replace("\\", "/")
            arc = f"{arc_prefix}/{rel}" if arc_prefix else rel
            zf.write(full, arc)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def build_releases(skill_names, words_path=""):
    print("4. 打包生成分发压缩包 -> release/")
    os.makedirs(RELEASE_DIR, exist_ok=True)
    for old in os.listdir(RELEASE_DIR):
        p = os.path.join(RELEASE_DIR, old)
        if os.path.isfile(p):
            os.remove(p)

    zips = []
    # 独立单 Skill zip
    for name in skill_names:
        out_zip = os.path.join(RELEASE_DIR, f"{name}.zip")
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            add_dir_to_zip(zf, os.path.join(SKILLS_DIR, name), name)
        zips.append(out_zip)

    # 全技能 + 通用常驻规则全家桶 zip
    all_zip = os.path.join(RELEASE_DIR, "skills-all-in-one.zip")
    with zipfile.ZipFile(all_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in skill_names:
            add_dir_to_zip(zf, os.path.join(SKILLS_DIR, name), f"skills/{name}")
        add_dir_to_zip(zf, STANDALONE_DIR, "standalone-rules")
        zf.write(os.path.join(ROOT, "README.md"), "README.md")
    zips.append(all_zip)

    # Antigravity Plugin zip
    plugin_zip = os.path.join(RELEASE_DIR, "engineering-habits-kit-plugin.zip")
    with zipfile.ZipFile(plugin_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        add_dir_to_zip(zf, PLUGIN_DIR, "engineering-habits-kit")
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

    print("5. 复扫打包产物 (.zip) 内部条目脱敏门禁")
    for zp in zips:
        zcmd = [sys.executable, DISTILL_SCRIPT, zp]
        if words_path:
            zcmd.extend(["--words", words_path])
        if not run_check_script(zcmd, f"distill_check.py ({os.path.basename(zp)})"):
            print(f"   [失败] 打包产物脱敏门禁未通过: {os.path.basename(zp)}")
            return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description="校验并打包 Skill 与 Antigravity Plugin")
    parser.add_argument("--words", default="", help="可选的本地敏感词表文件（仅本地扫描用，不打包）")
    args = parser.parse_args()

    skill_names = sync_skills_to_plugin()

    print("2. 校验 Skill 与 Plugin 规范")
    errs = []
    for name in skill_names:
        errs.extend(validate_skill(os.path.join(SKILLS_DIR, name)))
    errs.extend(validate_plugin())
    if errs:
        for e in errs:
            print(f"   [规范错误] {e}")
        return 1
    print("   [通过] 所有 Skill frontmatter、相对链接与 Plugin 清单均合规。")

    print("3. 执行文本/脚本完整性与脱敏扫描")
    if not run_check_script([sys.executable, INTEGRITY_SCRIPT, ROOT], "check_text_integrity.py"):
        print("   [失败] 文本或脚本完整性检查未通过。")
        return 1

    distill_cmd = [sys.executable, DISTILL_SCRIPT, ROOT, "--no-zip"]
    if args.words:
        distill_cmd.extend(["--words", args.words])
    if not run_check_script(distill_cmd, "distill_check.py"):
        print("   [失败] 脱敏扫描检测到敏感词或绝对路径残留。")
        return 1

    return build_releases(skill_names, words_path=args.words)


if __name__ == "__main__":
    sys.exit(main())
