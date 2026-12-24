#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""open_plugin_selector.py —— 非 Antigravity 环境/终端用户的独立选装插件管理器。

功能：
  - 默认：在浏览器打开跟随系统主题的离线插件选装页（plugins-portal/index.html）；
  - --cli：在纯终端交互或命令行模式下展示可选插件并按直连/国内镜像一键安装。
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import webbrowser

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG_PATH = os.path.join(ROOT, "plugins-catalog.json")
PORTAL_HTML = os.path.join(ROOT, "plugins-portal", "index.html")


def load_catalog():
    with open(CATALOG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _is_safe_dir_name(name):
    return isinstance(name, str) and bool(re.match(r"^[A-Za-z0-9._-]+$", name)) and name not in (".", "..") and ".." not in name


def _git_ssl_args():
    return ["-c", "http.sslBackend=openssl", "-c", "http.version=HTTP/1.1"] if os.name == "nt" else []


def _is_valid_plugin_dir(plugin_dir):
    manifest = os.path.join(plugin_dir, "plugin.json")
    if not os.path.isdir(plugin_dir) or not os.path.isfile(manifest):
        return False
    try:
        with open(manifest, "r", encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data, dict) and isinstance(data.get("name"), str) and bool(data["name"].strip())
    except Exception:
        return False


def _git_head_sha(repo_dir):
    r = subprocess.run(["git", "-C", repo_dir, "rev-parse", "HEAD"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip().lower() if r.returncode == 0 else ""


def install_via_cli(ids, mirror_id):
    catalog = load_catalog()
    mirrors = {m["id"]: m["prefix"] for m in catalog.get("mirrors", [])}
    if mirror_id not in mirrors:
        print(f"[已失败] 不支持的镜像路线: {mirror_id}", file=sys.stderr)
        return 1
    prefix = mirrors[mirror_id]
    gemini_dir = os.path.join(os.path.expanduser("~"), ".gemini")
    if not os.path.isdir(gemini_dir):
        print(f"[已失败] 未检测到 Antigravity 目录 ({gemini_dir})，拒绝创建空 .gemini 目录。", file=sys.stderr)
        return 1
    plugins_dir = os.path.realpath(os.path.join(gemini_dir, "config", "plugins"))
    os.makedirs(plugins_dir, exist_ok=True)

    opt_map = {p["id"]: p for p in catalog.get("optionalPlugins", [])}
    failed = 0
    for pid in ids:
        spec = opt_map.get(pid)
        if not spec or spec.get("installKind") != "git-plugin":
            print(f"[跳过] {pid}: 非可直接 Git 拉取的开源插件。")
            continue
        dir_name = spec.get("pluginDirName", "")
        if not _is_safe_dir_name(dir_name):
            print(f"[已失败] {pid}: 非法目录名 {dir_name}", file=sys.stderr)
            failed += 1
            continue
        dst = os.path.realpath(os.path.join(plugins_dir, dir_name))
        if os.path.commonpath([plugins_dir, dst]) != plugins_dir or dst == plugins_dir:
            print(f"[已失败] {pid}: 目标目录越界 {dst}", file=sys.stderr)
            failed += 1
            continue
        url = prefix + spec["repoUrl"]
        pinned_ref = str(spec.get("ref") or "").strip()
        pinned_commit = str(spec.get("commit") or "").strip().lower()
        if pinned_commit and not re.match(r"^[0-9a-f]{40}$", pinned_commit):
            pinned_commit = ""

        if os.path.isdir(os.path.join(dst, ".git")):
            if pinned_commit:
                cur_sha = _git_head_sha(dst)
                if cur_sha == pinned_commit:
                    print(f"[已确认] {pid} 已安装且匹配锁定版本 ({pinned_ref or pinned_commit[:8]})")
                else:
                    print(f"[已确认] {pid} 已存在仓库（当前 {cur_sha[:8] or '未知'}，目录清单锁定 {pinned_commit[:8]}，保持本地不动）")
                continue
            r = subprocess.run(["git", "-C", dst, "pull", "--ff-only"])
        elif os.path.isdir(dst):
            if _is_valid_plugin_dir(dst):
                print(f"[已存在] {pid} -> {dst}")
                continue
            print(f"[已失败] {pid}: 目标目录已存在但既非 Git 仓库也不含合法 plugin.json ({dst})", file=sys.stderr)
            failed += 1
            continue
        else:
            clone_args = ["git"] + _git_ssl_args() + (
                ["clone", "--branch", pinned_ref, "--depth", "1", url, dst]
                if pinned_ref else
                ["clone", "--filter=blob:none", "--single-branch", url, dst]
            )
            r = subprocess.run(clone_args)
            if r.returncode != 0 or not _is_valid_plugin_dir(dst):
                shutil.rmtree(dst, ignore_errors=True)
                print(f"[已失败] {pid} 拉取失败（rc={r.returncode}，已清理半成品目录，可尝试 --mirror gh-proxy 或检查代理状态）", file=sys.stderr)
                failed += 1
                continue
            if pinned_commit:
                cur_sha = _git_head_sha(dst)
                if cur_sha != pinned_commit:
                    shutil.rmtree(dst, ignore_errors=True)
                    print(f"[已失败] {pid} 提交 SHA 校验不一致（期望 {pinned_commit[:8]}，实得 {cur_sha[:8]}，已清理残留目录）", file=sys.stderr)
                    failed += 1
                    continue
            if prefix:
                subprocess.run(["git", "-C", dst, "remote", "set-url", "origin", spec["repoUrl"]], capture_output=True)
            print(f"[已确认] {pid} 已安装并校验通过 ({pinned_ref or 'HEAD'}) -> {dst}")
            continue
        if r.returncode != 0 or not os.path.isfile(os.path.join(dst, "plugin.json")):
            print(f"[已失败] {pid} 更新失败（rc={r.returncode}）", file=sys.stderr)
            failed += 1
        else:
            print(f"[已确认] {pid} 已更新到 {dst}")
    return 1 if failed else 0


def main():
    cat = load_catalog()
    valid_mirrors = [m["id"] for m in cat.get("mirrors", [])] or ["direct"]
    parser = argparse.ArgumentParser(description=f"插件选装页面启动器与终端选装工具 (v{cat.get('version', '2.1.0')})")
    parser.add_argument("--cli", action="store_true", help="在终端列出或安装选装插件，不打开页面")
    parser.add_argument("--install", nargs="*", default=[], help="指定要安装的开源插件 ID（配合 --cli）")
    parser.add_argument("--mirror", default=valid_mirrors[0], choices=valid_mirrors, help="GitHub 拉取路线")
    args = parser.parse_args()

    if args.install:
        return install_via_cli(args.install, args.mirror)

    if args.cli:
        print(f"=== 必装本体插件 (v{cat.get('version', '2.1.0')}) ===")
        print(f"  * {cat['corePlugin']['id']} - {cat['corePlugin']['name']}")
        print("\n=== 可选装插件清单 ===")
        for p in cat.get("optionalPlugins", []):
            print(f"  - [{p['id']}] {p['name']} ({p['installKind']})")
            print(f"    {p['description']}")
        print("\n安装示例：python scripts/open_plugin_selector.py --cli --install agy-fast usage-monitor --mirror gh-proxy")
        return 0

    if not os.path.isfile(PORTAL_HTML):
        print(f"[错误] 找不到离线选装页面：{PORTAL_HTML}", file=sys.stderr)
        return 1
    uri = "file:///" + os.path.abspath(PORTAL_HTML).replace("\\", "/")
    print(f"正在打开选装插件页面：{PORTAL_HTML}")
    webbrowser.open(uri)
    return 0


if __name__ == "__main__":
    sys.exit(main())
