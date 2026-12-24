#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""init_habits_repo.py —— 在目标目录一键初始化脱敏版「跨 AI 工具规则单一源」仓库。

默认安全：绝不覆盖目标目录中已存在的文件（除非显式传入 --force）。
用法：
  python init_habits_repo.py --dest "<目标规则根目录>"
"""

import argparse
import os
import shutil
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_SRC = os.path.join(SKILL_DIR, "scripts")
RESOURCES_SRC = os.path.join(SKILL_DIR, "resources")

TOOL_SCRIPTS = (
    "sync.py", "audit_refs.py", "distill_check.py",
    "health_check.py", "verify_delta.py", "livefacts.py", "command_guard.py", "selftest.py",
)


def copy_if_needed(src, dst, force=False):
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    if os.path.exists(dst) and not force:
        print(f"  [跳过·已存在] {dst}")
        return False
    shutil.copy2(src, dst)
    print(f"  [已部署]      {dst}")
    return True


def main():
    parser = argparse.ArgumentParser(description="初始化跨 AI 工具规则单一源仓库")
    parser.add_argument("--dest", required=True, help="目标规则根目录路径")
    parser.add_argument("--force", action="store_true", help="是否覆盖目标目录内已有文件")
    parser.add_argument("--upgrade-scripts", action="store_true", help="仅覆盖升级 scripts/ 下的 8 个核心脚本，保护已有配置与规则正文")
    args = parser.parse_args()

    dest = os.path.abspath(args.dest)
    print(f"正在{'升级脚本至' if args.upgrade_scripts else '初始化'}规则根目录：{dest}")
    os.makedirs(dest, exist_ok=True)

    copied = 0
    for name in TOOL_SCRIPTS:
        src = os.path.join(SCRIPTS_SRC, name)
        if os.path.exists(src):
            if copy_if_needed(src, os.path.join(dest, "scripts", name), force=(args.force or args.upgrade_scripts)):
                copied += 1

    if args.upgrade_scripts:
        print(f"\n升级完成：共更新 {copied} 个核心脚本（已跳过 config/rules/preferences/SYMPTOM-INDEX 保护用户定制）。")
        print(f"建议执行：python \"{os.path.join(dest, 'scripts', 'selftest.py')}\" && python \"{os.path.join(dest, 'scripts', 'health_check.py')}\" --strict")
        return 0

    for root, _, fnames in os.walk(RESOURCES_SRC):
        rel_dir = os.path.relpath(root, RESOURCES_SRC)
        for fn in sorted(fnames):
            src = os.path.join(root, fn)
            dst = os.path.join(dest, fn) if rel_dir == "." else os.path.join(dest, rel_dir, fn)
            if copy_if_needed(src, dst, force=args.force):
                copied += 1

    print(f"\n完成：共写入 {copied} 个文件。")
    print("下一步：")
    print(f"  1) 复制 {os.path.join(dest, 'config.example.json')} 为 config.json 并填入本机路径（如启用个人偏好，再复制 preferences.example.md 为 preferences.md 并设 include_preferences=true）；")
    print(f"  2) 运行 python \"{os.path.join(dest, 'scripts', 'selftest.py')}\" 验证工具链；")
    print(f"  3) 运行 python \"{os.path.join(dest, 'scripts', 'sync.py')}\" --canary 先做金丝雀同步验证，确认无误再跑全量 sync.py；")
    print(f"  4) 运行 python \"{os.path.join(dest, 'scripts', 'health_check.py')}\" 检查编码、行预算、红线哈希与症状锚点。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
