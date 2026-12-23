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
    plugins_dir = os.path.join(gemini_dir, "config", "plugins")
    os.makedirs(plugins_dir, exist_ok=True)

    opt_map = {p["id"]: p for p in catalog.get("optionalPlugins", [])}
    failed = 0
    for pid in ids:
        spec = opt_map.get(pid)
        if not spec or spec.get("installKind") != "git-plugin":
            print(f"[跳过] {pid}: 非可直接 Git 拉取的开源插件。")
            continue
        dst = os.path.join(plugins_dir, spec["pluginDirName"])
        url = prefix + spec["repoUrl"]
        if os.path.isdir(os.path.join(dst, ".git")):
            r = subprocess.run(["git", "-C", dst, "pull", "--ff-only"])
        elif os.path.isdir(dst):
            if os.path.isfile(os.path.join(dst, "plugin.json")):
                print(f"[已存在] {pid} -> {dst}")
                continue
            print(f"[已失败] {pid}: 目标目录已存在但既非 Git 仓库也不含 plugin.json ({dst})", file=sys.stderr)
            failed += 1
            continue
        else:
            r = subprocess.run([
                "git", "-c", "http.sslBackend=openssl", "-c", "http.version=HTTP/1.1",
                "clone", "--filter=blob:none", "--single-branch", url, dst,
            ])
        if r.returncode == 0 and os.path.isfile(os.path.join(dst, "plugin.json")):
            print(f"[已确认] {pid} 已安装到 {dst}")
        else:
            print(f"[已失败] {pid} 拉取失败（rc={r.returncode}，可尝试 --mirror gh-proxy 或检查代理状态）", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description="插件选装页面启动器与终端选装工具")
    parser.add_argument("--cli", action="store_true", help="在终端列出或安装选装插件，不打开页面")
    parser.add_argument("--install", nargs="*", default=[], help="指定要安装的开源插件 ID（配合 --cli）")
    parser.add_argument("--mirror", default="direct", choices=["direct", "gh-proxy", "ghproxy-net"], help="GitHub 拉取路线")
    args = parser.parse_args()

    if args.install:
        return install_via_cli(args.install, args.mirror)

    if args.cli:
        cat = load_catalog()
        print("=== 必装本体插件 ===")
        print(f"  * {cat['corePlugin']['id']} - {cat['corePlugin']['name']}")
        print("\n=== 可选装插件清单 ===")
        for p in cat.get("optionalPlugins", []):
            print(f"  - [{p['id']}] {p['name']} ({p['installKind']})")
            print(f"    {p['description']}")
        print("\n安装示例：python3 scripts/open_plugin_selector.py --cli --install agy-fast usage-monitor --mirror gh-proxy")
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
