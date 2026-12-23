#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sync.py（参数化骨干版）—— 把单一权威规则源同步到各 AI 工具入口。

特性：
  - 所有本机路径与目标从同目录 config.json 读取，零硬编码。
  - 单一核心红线源（core_rules_snippet.md）统一注入指针、摘要与受控区块入口。
  - 受控区块同步（marker_targets）：只更新 MARKER 之间的红线块，保留目标文件原有内容。
  - 备份自动轮转（max_backups，默认保留最近 4 次时间戳快照 + last 恢复指针）。
  - 前置引用审计（包含 rules/、RULES.md、core_rules_snippet.md、SYMPTOM-INDEX.md）。

用法：
  python sync.py              # 同步（前置审计 + 备份轮转）
  python sync.py --no-audit   # 跳过前置引用审计（仅应急）
  python sync.py --check      # 检查本地源覆盖率、核心红线与各目标同步状态
  python sync.py --audit      # 校验规则引用有效性
  python sync.py --restore    # 从最近一次备份（_backup/last）恢复
"""

import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

MARKER_HEAD = "<!-- CORE-RULES-SYNC-BEGIN（由 sync.py 维护，勿手改此块） -->"
MARKER_TAIL = "<!-- CORE-RULES-SYNC-END -->"


def _resolve_path(base, val, default_name):
    if not val or str(val).startswith("<"):
        return os.path.join(base, default_name)
    return val if os.path.isabs(val) else os.path.join(base, val)


def _default_rules_root():
    if os.path.isdir(os.path.join(HERE, "rules")):
        return HERE
    res_dir = os.path.join(os.path.dirname(HERE), "resources")
    if os.path.isdir(os.path.join(res_dir, "rules")):
        return res_dir
    return HERE


def load_config(allow_fallback=False):
    """从同目录 config.json 读取配置；只读自检允许回退到脚本所在目录或 ../resources。"""
    if not os.path.exists(CONFIG_PATH):
        if allow_fallback:
            return {
                "rules_root": _default_rules_root(),
                "core_snippet": "core_rules_snippet.md",
                "symptom_index": "SYMPTOM-INDEX.md",
                "max_backups": 4,
                "targets": {},
                "pointer_targets": {},
                "summary_sources": {},
                "marker_targets": [],
                "envtools_exclude_prefixes": ["00-", "01-", "02-", "16-"],
                "audit_extra_sources": [],
                "user_stub_target": None,
                "_fallback_mode": True,
            }
        sys.exit(
            "[错误] 找不到配置文件: %s\n"
            "请复制 config.example.json 为 config.json，填入你的真实路径后重试。"
            % CONFIG_PATH
        )
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    r = cfg.get("rules_root")
    if not r or str(r).startswith("<"):
        if allow_fallback:
            cfg["rules_root"] = _default_rules_root()
            cfg["_fallback_mode"] = True
        else:
            sys.exit("[错误] config.json 里 rules_root 未填写（当前值=%r）。" % (r,))
    return cfg


_READONLY_MODE = any(flag in sys.argv[1:] for flag in ("--check", "--audit"))
CFG = load_config(allow_fallback=_READONLY_MODE)
BASE = CFG["rules_root"]
RULES = os.path.join(BASE, "RULES.md")
RULES_DIR = os.path.join(BASE, "rules")
INDEX = os.path.join(RULES_DIR, "00-INDEX.md")
CORE_SNIPPET = _resolve_path(BASE, CFG.get("core_snippet"), "core_rules_snippet.md")
SYMPTOM_INDEX = _resolve_path(BASE, CFG.get("symptom_index"), "SYMPTOM-INDEX.md")
ENVTOOLS = os.path.join(BASE, "ENV-TOOLS.txt")
BACKUP_DIR = os.path.join(BASE, "_backup")
MAX_BACKUPS = int(CFG.get("max_backups", 4) or 4)

ENVTOOLS_EXCLUDE = tuple(CFG.get("envtools_exclude_prefixes", ["00-", "01-", "02-", "16-"]))

TARGETS = {k: v for k, v in CFG.get("targets", {}).items() if not k.startswith("_") and not k.startswith("<")}
POINTER_TARGETS = {
    k: v for k, v in CFG.get("pointer_targets", {}).items()
    if not k.startswith("_") and not k.startswith("<")
}
SUMMARY_TARGETS = {
    k: v for k, v in CFG.get("summary_sources", {}).items()
    if not k.startswith("_") and not k.startswith("<")
}
MARKER_TARGETS = [
    p for p in CFG.get("marker_targets", [])
    if isinstance(p, str) and p.strip() and not p.startswith("<")
]

USER_STUB_TARGET = CFG.get("user_stub_target")
if USER_STUB_TARGET and str(USER_STUB_TARGET).startswith("<"):
    USER_STUB_TARGET = None

GENERATED_BANNER = """<!-- ============================================================
     本文件由 {sync} 自动生成，请勿直接编辑。
     要改规则 -> 改 {rules_dir} 对应文档（+ core_rules_snippet.md / RULES.md）-> 运行 python {sync}
     生成时间：{ts}
     ============================================================ -->
""".format(sync=os.path.join(HERE, "sync.py"), rules_dir=RULES_DIR, ts="{ts}")

USER_STUB = """---
summary: "User profile record"
read_when:
  - Bootstrapping a workspace manually
---

# USER.md - About Your Human

_本文件描述稳定事实（身份/风格/偏好），不随规则变动。_
_规则类内容见 {rules}。_
""".format(rules=RULES)

sys.path.insert(0, HERE)
import audit_refs  # noqa: E402
import livefacts  # noqa: E402


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def read_utf8(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write_utf8(path, text):
    """原子写：先写临时文件再替换，统一 LF。"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".sync-tmp"
    clean = text.replace("\r\n", "\n")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(clean)
    os.replace(tmp, path)


def banner():
    return GENERATED_BANNER.replace("{ts}", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


def load_core_snippet(required=True):
    if not os.path.exists(CORE_SNIPPET):
        if required:
            sys.exit("[错误] 找不到核心红线源: %s" % CORE_SNIPPET)
        return ""
    return read_utf8(CORE_SNIPPET).replace("\r\n", "\n").strip()


def load_rules_docs():
    if not os.path.isdir(RULES_DIR):
        sys.exit("[错误] 找不到权威源文档组: %s" % RULES_DIR)
    docs = []
    for path in sorted(glob.glob(os.path.join(RULES_DIR, "*.md"))):
        docs.append((os.path.basename(path), read_utf8(path)))
    if not docs:
        sys.exit("[错误] %s 下没有 .md 文档" % RULES_DIR)
    return docs


def load_sources():
    if not os.path.exists(RULES):
        sys.exit("[错误] 找不到输入文件: %s（须保留速查表）" % RULES)
    docs = load_rules_docs()
    return "\n\n".join(t for _, t in docs)


ENV_HEADER = """========================================================================
环境与工具调用规则 —— 环境与工具清单（ENV-TOOLS）
来源：rules/ 文档拼装（排除入口与元规则，**由 sync.py 自动生成，不要手改**）
性质：参考清单，**不注入**任何工具，按需读取
纪律速查：%s；入口路由：%s
生成时间：{ts}
========================================================================
"""


def env_body():
    docs = load_rules_docs()
    segs = [t for name, t in docs if not name.startswith(ENVTOOLS_EXCLUDE)]
    seg = "\n\n".join(s.rstrip() for s in segs) if segs else "（当前仅包含通用骨架，尚未添加专项/环境工具文档）"
    head = ENV_HEADER.format(RULES, INDEX, ts="{ts}")
    head = head.replace("{ts}", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return head + "\n\n" + seg + "\n\n文件结束\n"


def body_for(kind, full_text):
    if kind == "rules":
        return banner() + "\n" + full_text.rstrip() + "\n"
    raise ValueError("未知目标类型: %s" % kind)


def pointer_body(index_path):
    """指针模式：入口路由 + 唯一核心红线注入块。"""
    snippet = load_core_snippet(required=False)
    snippet_section = (snippet + "\n\n") if snippet else ""
    return (
        "<!-- 本文件由 sync.py 生成（指针模式）。不要手改。 -->\n"
        "# 本机规则索引\n\n"
        "入口路由见：**{p}**\n\n"
        "{snippet}"
        "【按需读】rules/ 文档组（{rules_dir}）：\n"
        "01-纪律（每轮必读）｜02-硬约束（每轮必读）｜其余按 00-INDEX.md 路由按需读。\n"
        "遇到报错先查：{symptom}\n\n"
        "【规则维护】只改 rules/（或 core_rules_snippet.md）+ 同步 RULES.md，"
        "然后运行 `python {sync}`。\n"
    ).format(
        p=index_path,
        snippet=snippet_section,
        rules_dir=RULES_DIR,
        symptom=SYMPTOM_INDEX,
        sync=os.path.join(HERE, "sync.py"),
    )


def apply_marker_block(existing, snippet):
    """在保留原有内容的前提下，仅更新受控 MARKER 区块内的核心红线。"""
    block = "%s\n%s\n%s\n" % (MARKER_HEAD, snippet.strip(), MARKER_TAIL)
    norm = existing.replace("\r\n", "\n")
    pat = re.escape(MARKER_HEAD) + r"[\s\S]*?" + re.escape(MARKER_TAIL) + r"\n?"
    if re.search(pat, norm):
        return re.sub(pat, lambda _m: block, norm, count=1)
    sep = (norm.rstrip() + "\n\n") if norm.strip() else ""
    return sep + block


SUMMARY_BANNER = """<!-- ============================================================
     本文件由 sync.py 从 {src} 生成，请勿直接编辑。
     要改 -> 改源文件 {src} -> 运行 python {sync}
     生成时间：{ts}
     ============================================================ -->
"""

SNAPSHOT_HEAD = "<!-- ===== LIVE-SNAPSHOT 开始（每次同步采集，不参与一致性比对） ===== -->"
SNAPSHOT_TAIL = "<!-- ===== LIVE-SNAPSHOT 结束 ===== -->"


def snapshot_block(facts):
    return "\n".join([
        "",
        SNAPSHOT_HEAD,
        "## 本机运行时快照（同步时采集，勿手写）",
        "",
        "- 磁盘：%s" % facts.get("磁盘剩余", "未测"),
        "- 内存：%s" % facts.get("内存", "未测"),
        "- 默认模型：%s" % facts.get("默认模型", "未测"),
        "- 代理：%s" % facts.get("代理状态", "未测"),
        "- 最后核对：%s" % facts.get("核对日期", "未测"),
        SNAPSHOT_TAIL,
        "",
    ])


def strip_volatile(text):
    lines = text.splitlines()
    out, skip = [], False
    for line in lines:
        if line.strip() == SNAPSHOT_HEAD:
            skip = True
            continue
        if line.strip() == SNAPSHOT_TAIL:
            skip = False
            continue
        if skip or line.startswith("     生成时间：") or line.startswith("生成时间："):
            continue
        out.append(line)
    return "\n".join(out)


def summary_body(src_path):
    src = read_utf8(src_path)
    body = livefacts.render(src).replace("\r\n", "\n").rstrip()
    snippet = load_core_snippet(required=False)
    if snippet:
        if "{{CORE_SNIPPET}}" in body:
            body = body.replace("{{CORE_SNIPPET}}", snippet)
        elif snippet not in body:
            body = snippet + "\n\n" + body
    b = SUMMARY_BANNER.format(src=src_path, sync=os.path.join(HERE, "sync.py"), ts="{ts}")
    b = b.replace("{ts}", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return b + "\n" + body + "\n" + snapshot_block(livefacts.collect())


def _prune_backups(keep=MAX_BACKUPS):
    """仅保留最近 keep 个 YYYYMMDD-HHMMSS 时间戳备份目录（不动 last）。"""
    if not os.path.isdir(BACKUP_DIR):
        return 0
    ts_dirs = sorted(
        (n for n in os.listdir(BACKUP_DIR)
         if re.fullmatch(r"\d{8}-\d{6}", n) and os.path.isdir(os.path.join(BACKUP_DIR, n))),
        reverse=True,
    )
    removed = 0
    for old_name in ts_dirs[keep:]:
        old_path = os.path.join(BACKUP_DIR, old_name)
        shutil.rmtree(old_path, ignore_errors=True)
        if not os.path.exists(old_path):
            removed += 1
    return removed


def cmd_check(full_text):
    if CFG.get("_fallback_mode"):
        print("[提示] 未找到有效 config.json，当前仅检查本地规则源目录：%s\n" % BASE)
    docs = load_rules_docs()
    print("权威源（rules 文档组 %d 份）：" % len(docs))
    for name, text in docs:
        print("  %-26s %6d 字符" % (name, len(text)))

    ok_meta = True
    print("核心配套文件：")
    for label, fp in (("RULES.md", RULES), ("core_rules_snippet.md", CORE_SNIPPET), ("SYMPTOM-INDEX.md", SYMPTOM_INDEX)):
        if os.path.exists(fp) and os.path.getsize(fp) > 0:
            print("  [OK]   %-24s %6d B  sha256=%s" % (label, os.path.getsize(fp), sha256_of(fp)[:16]))
        else:
            print("  [缺失] %-24s %s" % (label, fp))
            ok_meta = False

    print("\nINDEX 自检：")
    ok_index = True
    if not os.path.exists(INDEX):
        print("  [缺失] %s" % INDEX)
        ok_index = False
    else:
        idx = read_utf8(INDEX)
        for name, text in docs:
            if name == "00-INDEX.md":
                continue
            if name not in idx:
                print("  [警告] %s 未出现在 00-INDEX.md 路由表里" % name)
                ok_index = False
            if len(text) > 60000:
                print("  [警告] %s %d 字符，超出单文档预算（6 万）" % (name, len(text)))
                ok_index = False
        if ok_index:
            print("  [OK] 路由表覆盖全部文档，单文档体量在预算内")

    if CFG.get("_fallback_mode"):
        ok_all = ok_index and ok_meta
        print("\n结论：%s（本地只读自检模式）" % ("骨干结构完好" if ok_all else "存在缺失或索引警告"))
        return 0 if ok_all else 1

    print("\n各工具副本状态：")
    ok = ok_meta
    snippet = load_core_snippet(required=False)
    for target, kind in TARGETS.items():
        want = body_for(kind, full_text)
        if not os.path.exists(target):
            print("  [缺失] %s" % target)
            ok = False
        elif strip_volatile(read_utf8(target)) == strip_volatile(want):
            print("  [已同步] %s" % target)
        else:
            print("  [不一致] %s" % target)
            ok = False
    for target, txtpath in POINTER_TARGETS.items():
        want = pointer_body(txtpath)
        if not os.path.exists(target):
            print("  [缺失·指针] %s" % target)
            ok = False
        elif read_utf8(target) == want:
            print("  [已同步·指针] %s" % target)
        else:
            print("  [不一致·指针] %s" % target)
            ok = False
    want_env = env_body()
    if not os.path.exists(ENVTOOLS):
        print("  [缺失·切片] %s" % ENVTOOLS)
        ok = False
    elif strip_volatile(read_utf8(ENVTOOLS)) == strip_volatile(want_env):
        print("  [已同步·切片] %s" % ENVTOOLS)
    else:
        print("  [不一致·切片] %s" % ENVTOOLS)
        ok = False
    for src, target in SUMMARY_TARGETS.items():
        if not os.path.exists(src):
            print("  [缺失·源] %s" % src)
            ok = False
            continue
        want = summary_body(src)
        if not os.path.exists(target):
            print("  [缺失·摘要] %s" % target)
            ok = False
        elif strip_volatile(read_utf8(target)) == strip_volatile(want):
            print("  [已同步·摘要] %s" % target)
        else:
            print("  [不一致·摘要] %s" % target)
            ok = False
    for target in MARKER_TARGETS:
        if not os.path.exists(target):
            print("  [缺失·受控块] %s" % target)
            ok = False
            continue
        cur = read_utf8(target)
        want = apply_marker_block(cur, snippet)
        if cur.replace("\r\n", "\n") == want:
            print("  [已同步·受控块] %s" % target)
        else:
            print("  [不一致·受控块] %s" % target)
            ok = False

    if os.path.exists(os.path.join(BACKUP_DIR, "last")):
        print("\n最近一次备份：%s" % os.path.join(BACKUP_DIR, "last"))
    print("\n结论：%s" % ("全部已同步" if (ok and ok_index) else "存在差异，建议运行 python sync.py"))
    return 0 if (ok and ok_index) else 1


def cmd_sync(full_text, skip_audit=False):
    snippet = load_core_snippet(required=True)
    if not skip_audit:
        print("=== 同步前引用审计 ===")
        srcs = [os.path.join(RULES_DIR, n) for n, _ in load_rules_docs()] + [RULES]
        for extra in (CORE_SNIPPET, SYMPTOM_INDEX):
            if os.path.exists(extra):
                srcs.append(extra)
        srcs += [s for s in CFG.get("audit_extra_sources", []) if not str(s).startswith("<") and os.path.exists(s)]
        if audit_refs.audit(sources=srcs, quiet=True) != 0:
            print("[拒绝写入] 规则里有失效引用——按 O4b 先修规则，或应急用 --no-audit")
            return 1
        print("审计通过，开始同步。\n")

    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(BACKUP_DIR, ts)
    os.makedirs(bdir, exist_ok=True)
    print("备份目录：%s" % bdir)

    backup_targets = (
        list(TARGETS.keys())
        + list(POINTER_TARGETS.keys())
        + list(SUMMARY_TARGETS.values())
        + list(MARKER_TARGETS)
        + [t for t in [USER_STUB_TARGET, ENVTOOLS] if t]
    )

    manifest = []
    for i, target in enumerate(backup_targets):
        if not target or not os.path.exists(target):
            continue
        flat = "%02d__%s" % (i, os.path.basename(target))
        shutil.copy2(target, os.path.join(bdir, flat))
        manifest.append({"backup_name": flat, "original_path": target, "bytes": os.path.getsize(target)})
    with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"created": ts, "files": manifest}, f, ensure_ascii=False, indent=2)
    print("已备份 %d 个文件（含 manifest.json）" % len(manifest))

    last = os.path.join(BACKUP_DIR, "last")
    if os.path.exists(last):
        shutil.rmtree(last, ignore_errors=True)
    shutil.copytree(bdir, last)

    pruned = _prune_backups(MAX_BACKUPS)
    if pruned:
        print("  [轮转] 已清理 %d 个过期备份（保留最近 %d 次 + last）" % (pruned, MAX_BACKUPS))

    written = 0
    for target, kind in TARGETS.items():
        content = body_for(kind, full_text)
        old = read_utf8(target) if os.path.exists(target) else ""
        if strip_volatile(old) == strip_volatile(content) and old:
            print("  [跳过] %s" % target)
            continue
        write_utf8(target, content)
        print("  [已写入 %6d B] %s" % (os.path.getsize(target), target))
        written += 1

    for target, txtpath in POINTER_TARGETS.items():
        content = pointer_body(txtpath)
        old = read_utf8(target) if os.path.exists(target) else ""
        if old == content:
            print("  [跳过·指针] %s" % target)
            continue
        write_utf8(target, content)
        print("  [已写入 %6d B·指针] %s" % (os.path.getsize(target), target))
        written += 1

    env_content = env_body()
    old_env = read_utf8(ENVTOOLS) if os.path.exists(ENVTOOLS) else ""
    if strip_volatile(old_env) == strip_volatile(env_content) and old_env:
        print("  [跳过·生成物] %s" % ENVTOOLS)
    else:
        write_utf8(ENVTOOLS, env_content)
        print("  [已写入 %6d B·切片] %s" % (os.path.getsize(ENVTOOLS), ENVTOOLS))
        written += 1

    for src, target in SUMMARY_TARGETS.items():
        if not os.path.exists(src):
            print("  [跳过·摘要源缺失] %s" % src)
            continue
        content = summary_body(src)
        old = read_utf8(target) if os.path.exists(target) else ""
        if strip_volatile(old) == strip_volatile(content) and old:
            print("  [跳过·摘要] %s" % target)
            continue
        write_utf8(target, content)
        print("  [已写入 %6d B·摘要] %s" % (os.path.getsize(target), target))
        written += 1

    for target in MARKER_TARGETS:
        old = read_utf8(target) if os.path.exists(target) else ""
        content = apply_marker_block(old, snippet)
        if old.replace("\r\n", "\n") == content and os.path.exists(target):
            print("  [跳过·受控块] %s" % target)
            continue
        write_utf8(target, content)
        print("  [已写入 %6d B·受控块] %s" % (os.path.getsize(target), target))
        written += 1

    if USER_STUB_TARGET:
        if not os.path.exists(USER_STUB_TARGET):
            write_utf8(USER_STUB_TARGET, USER_STUB)
            print("  [已创建骨架] %s" % USER_STUB_TARGET)
        else:
            print("  [保持不动] %s" % USER_STUB_TARGET)

    print("\n完成：写入 %d 个文件。" % written)
    return 0


def cmd_restore():
    last = os.path.join(BACKUP_DIR, "last")
    mf = os.path.join(last, "manifest.json")
    if not os.path.exists(mf):
        sys.exit("[错误] 没有可用的备份清单：%s" % mf)
    with open(mf, "r", encoding="utf-8") as f:
        man = json.load(f)
    print("从备份恢复（备份时间 %s）：" % man.get("created"))
    restored = 0
    for item in man.get("files", []):
        src = os.path.join(last, item["backup_name"])
        dst = item["original_path"]
        if not os.path.exists(src):
            print("  [跳过，备份缺失] %s" % dst)
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        print("  已恢复 %s" % dst)
        restored += 1
    print("\n共恢复 %d 个文件。" % restored)
    return 0


def cmd_audit():
    srcs = [os.path.join(RULES_DIR, n) for n, _ in load_rules_docs()]
    for extra in (RULES, CORE_SNIPPET, SYMPTOM_INDEX):
        if os.path.exists(extra):
            srcs.append(extra)
    return audit_refs.audit(sources=srcs)


def main():
    args = sys.argv[1:]
    full_text = load_sources()
    if "--check" in args:
        return cmd_check(full_text)
    if "--audit" in args:
        return cmd_audit()
    if "--restore" in args:
        return cmd_restore()
    return cmd_sync(full_text, skip_audit="--no-audit" in args)


if __name__ == "__main__":
    sys.exit(main())
