#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_ui.py —— 将 mcp/ui-src 打包为两份零外部依赖的静态单文件 HTML：

1. antigravity-plugin/engineering-habits-kit/assets/plugins-panel.html
   内联官方 @modelcontextprotocol/ext-apps SDK，供 Antigravity MCP App 内嵌弹窗使用。
2. plugins-portal/index.html
   内嵌 plugins-catalog.json 数据，供非 Antigravity 中国 Agent 或独立浏览器离线打开使用。
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI_SRC = os.path.join(ROOT, "mcp", "ui-src")
CATALOG_PATH = os.path.join(ROOT, "plugins-catalog.json")
PLUGIN_PANEL_OUT = os.path.join(ROOT, "antigravity-plugin", "engineering-habits-kit", "assets", "plugins-panel.html")
PORTAL_OUT = os.path.join(ROOT, "plugins-portal", "index.html")


def find_build_env():
    """查找包含 @modelcontextprotocol/ext-apps 与 esbuild 的工作目录。"""
    candidates = [
        UI_SRC,
        os.path.join(ROOT, "mcp"),
    ]
    for env_dir in (os.environ.get("MCP_UI_BUILD_DIR", ""),):
        if env_dir:
            candidates.insert(0, env_dir)
    for c in candidates:
        esbuild_bin = os.path.join(c, "node_modules", ".bin", "esbuild.cmd" if os.name == "nt" else "esbuild")
        if os.path.exists(esbuild_bin) and os.path.exists(os.path.join(c, "node_modules", "@modelcontextprotocol", "ext-apps")):
            return c, esbuild_bin
    return None, None


def bundle_js(build_dir=None):
    tmp = None
    try:
        if build_dir:
            esbuild_bin = os.path.join(build_dir, "node_modules", ".bin", "esbuild.cmd" if os.name == "nt" else "esbuild")
            node_path = os.path.join(build_dir, "node_modules")
        else:
            found_dir, esbuild_bin = find_build_env()
            if found_dir:
                node_path = os.path.join(found_dir, "node_modules")
            else:
                tmp = tempfile.mkdtemp(prefix="mcp_ui_esbuild_")
                with open(os.path.join(tmp, "package.json"), "w", encoding="utf-8") as f:
                    f.write('{"name":"mcp-ui-build","private":true,"type":"module"}\n')
                npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
                r = subprocess.run([npm_cmd, "install", "--no-audit", "--no-fund", "@modelcontextprotocol/ext-apps@2.2.0", "esbuild@0.28.2"], cwd=tmp, capture_output=True, text=True)
                if r.returncode != 0:
                    raise RuntimeError(f"npm install failed: {r.stderr}")
                esbuild_bin = os.path.join(tmp, "node_modules", ".bin", "esbuild.cmd" if os.name == "nt" else "esbuild")
                node_path = os.path.join(tmp, "node_modules")

        entry = os.path.join(UI_SRC, "panel-app.js")
        out_js = os.path.join(tmp or os.path.dirname(node_path), "bundle.iife.js")
        env = os.environ.copy()
        env["NODE_PATH"] = node_path
        r = subprocess.run(
            [esbuild_bin, entry, "--bundle", "--format=iife", "--minify", f"--outfile={out_js}"],
            cwd=UI_SRC, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        if r.returncode != 0:
            raise RuntimeError(f"esbuild failed: {r.stdout}\n{r.stderr}")
        with open(out_js, "r", encoding="utf-8") as f:
            return f.read()
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def write_utf8_lf(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content.replace("\r\n", "\n"))


def _escape_script_close(text):
    return re.sub(r"</(script)", r"<\/\1", text, flags=re.IGNORECASE)


def main():
    build_dir = sys.argv[1] if len(sys.argv) > 1 else None
    js_code = _escape_script_close(bundle_js(build_dir))
    with open(os.path.join(UI_SRC, "panel-template.html"), "r", encoding="utf-8") as f:
        tpl = f.read()
    with open(CATALOG_PATH, "r", encoding="utf-8") as f:
        catalog_json = _escape_script_close(f.read().strip())

    # 1. Antigravity MCP App 单文件面板
    mcp_html = tpl.replace("<!-- INLINE_BUNDLE -->", f"<script>\n{js_code}\n</script>")
    write_utf8_lf(PLUGIN_PANEL_OUT, mcp_html)
    print(f"[已生成] {PLUGIN_PANEL_OUT} ({os.path.getsize(PLUGIN_PANEL_OUT)} B)")

    # 2. 通用离线独立页面（预注入 catalog JSON）
    portal_html = tpl.replace(
        "<!-- INLINE_BUNDLE -->",
        f"<script>globalThis.__HABITS_PORTAL_CATALOG__ = {catalog_json};</script>\n<script>\n{js_code}\n</script>",
    )
    write_utf8_lf(PORTAL_OUT, portal_html)
    print(f"[已生成] {PORTAL_OUT} ({os.path.getsize(PORTAL_OUT)} B)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
