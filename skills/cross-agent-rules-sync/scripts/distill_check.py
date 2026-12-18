#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""distill_check.py —— 蒸馏校验：扫描对外发布目录是否还有个人资料、绝对路径或密钥残留。

这是规则体系脱敏版的「外发前必跑」校验。
按 16-蒸馏规则 D10：命中任一敏感类别即报红，外发前必须清干净。

扫描类别：
  1. 个人主目录路径（任意盘符:\\Users\\<用户名>\\ 等，含正反斜杠）
  2. 硬编码个人数据盘符绝对路径（排除示例占位、通用系统路径）
  3. 真实 UUID 与疑似密钥/token 字样
  4. 用户自填敏感词表（distill_words.txt 或 --words 指定文件，不随产物外发）

用法：
  python distill_check.py              # 扫描同目录下所有文件
  python distill_check.py <dir>        # 扫描指定目录
  python distill_check.py --words F    # 用指定敏感词表文件扫描

退出码：0=干净，1=有残留。
"""

import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
WORDS_PATH = os.path.join(HERE, "distill_words.txt")

RE_USER_HOME = re.compile(r'[A-Za-z]:\\Users\\[^<>\\\s]+\\')
RE_USER_HOME_FWD = re.compile(r'[A-Za-z]:/Users/[^<>/\s]+/')
RE_DRIVE_PATH = re.compile(r'(?<![A-Za-z0-9_])([A-Za-z]:[\\/][^\s`"\',;)}>]+)')
RE_SECRET = re.compile(r'(?i)(api[_-]?key|secret[_-]?key|access[_-]?token|bearer\s+[A-Za-z0-9]|sk-[A-Za-z0-9]{10,})')
RE_UUID = re.compile(r'\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b')

ALLOWED_DRIVE_PREFIXES = (
    "C:\\Windows", "C:/Windows", "C:\\WINDOWS",
    "C:\\Program Files", "C:/Program Files",
    "C:\\ProgramData", "C:/ProgramData",
    "C:\\work", "C:/work", "C:\\path", "D:\\path", "D:\\ai-habits", "D:/ai-habits",
    "D:\\AI", "D:/AI",
)

SCAN_EXT = (".md", ".py", ".json", ".txt", ".sh", ".cmd", ".bat", ".ps1", ".mjs", ".toml", ".yaml", ".yml")
EXAMPLE_BASENAMES = ("config.example.json", "设备画像模板.md", "distill_check.py", "README.md")


def load_words(path):
    """读用户自填敏感词表。不存在返回空列表。"""
    words = []
    if not path or not os.path.exists(path):
        return words
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            words.append(s)
    return words


def scan_file(path, words):
    """扫描单个文件，返回 [(行号, 类别, 命中片段)]。"""
    hits = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return hits

    lines = text.splitlines()
    is_example = os.path.basename(path) in EXAMPLE_BASENAMES

    for no, line in enumerate(lines, 1):
        # 无论是否示例文件，若传了用户自填敏感词表，均严查敏感词！
        for w in words:
            if w and w in line:
                hits.append((no, "自填敏感词[%s]" % w, w))

        if is_example:
            continue

        s = line.strip()
        if s.startswith("#") or s.startswith("//") or s.startswith("<!--"):
            continue

        for m in RE_USER_HOME.finditer(line):
            seg = m.group()
            if "<" in line[max(0, m.start() - 3):m.start()] or ">" in line[m.end():m.end() + 3]:
                continue
            hits.append((no, "个人主目录路径(反斜杠)", seg))

        for m in RE_USER_HOME_FWD.finditer(line):
            seg = m.group()
            if "<" in line[max(0, m.start() - 3):m.start()] or ">" in line[m.end():m.end() + 3]:
                continue
            hits.append((no, "个人主目录路径(正斜杠)", seg))

        for m in RE_DRIVE_PATH.finditer(line):
            seg = m.group(1)
            if "<" in seg or ">" in seg or "*" in seg:
                continue
            if any(seg.startswith(p) for p in ALLOWED_DRIVE_PREFIXES):
                continue
            ctx = line[max(0, m.start() - 8):m.start()]
            if re.search(r'(如|例|示例|假设|形如)\s*$', ctx):
                continue
            hits.append((no, "疑似本机绝对路径", seg))

        for m in RE_UUID.finditer(line):
            if "<UUID>" in line or "user-" in line[max(0, m.start() - 6):m.start()]:
                continue
            hits.append((no, "真实UUID", m.group()))

        for m in RE_SECRET.finditer(line):
            ctx = line[max(0, m.start() - 12):m.end() + 12]
            if re.search(r'(不要放|不放|从.*读|配置在哪|不写值|禁止|别写|剔除|扫描|占位)', ctx):
                continue
            if "<" in ctx and ">" in ctx:
                continue
            hits.append((no, "密钥/token字样", m.group()))

    return hits


def main():
    args = sys.argv[1:]
    target = HERE
    words_path = WORDS_PATH
    i = 0
    while i < len(args):
        if args[i] == "--words" and i + 1 < len(args):
            words_path = args[i + 1]
            i += 2
            continue
        if not args[i].startswith("--"):
            target = args[i]
        i += 1

    words = load_words(words_path)

    print("=== 蒸馏校验（distill_check）===")
    print("扫描目标：%s" % target)
    print("敏感词表：%s（%d 个词）" % (words_path if os.path.exists(words_path) else "无", len(words)))
    print("")

    files = []
    if os.path.isdir(target):
        for root, dirs, fnames in os.walk(target):
            dirs[:] = [d for d in dirs if d not in ("_backup", "__pycache__", ".git", "release", "node_modules")]
            for fn in fnames:
                if fn.endswith(SCAN_EXT):
                    files.append(os.path.join(root, fn))
    elif os.path.isfile(target):
        files = [target]

    if not files:
        print("没有可扫描的文件。")
        return 0

    files.sort()
    total_hits = 0
    for fp in files:
        hits = scan_file(fp, words)
        rel = os.path.relpath(fp, target) if os.path.isdir(target) else os.path.basename(fp)
        if hits:
            total_hits += len(hits)
            print("[有残留] %s" % rel)
            for no, cat, seg in hits[:20]:
                print("    L%-5d %-28s %s" % (no, cat, seg))
            if len(hits) > 20:
                print("    ... 还有 %d 条" % (len(hits) - 20))
        else:
            print("[干净]   %s" % rel)

    print("")
    print("摘要: 扫描 %d 个文件 / 命中 %d 条" % (len(files), total_hits))
    if total_hits:
        print("结论：有残留，外发前必须修正。")
        return 1
    print("结论：干净，可外发。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
