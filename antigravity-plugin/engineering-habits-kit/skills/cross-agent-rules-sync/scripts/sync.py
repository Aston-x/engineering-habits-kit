#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sync.py（参数化版）—— 把单一源同步到各 AI 工具的规则文件。

这是 ai-habits 规则体系的「脱敏、参数化」同步脚本，属通用模板版。
所有本机路径与工具目标从同目录的 config.json 读取，不写死。

用法：
  python sync.py              # 同步（自动备份；默认先跑引用审计，失效则拒绝写入）
  python sync.py --no-audit   # 跳过同步前的引用审计（应急用）
  python sync.py --check      # 只检查本地源覆盖率及各目标同步状态，不写文件
  python sync.py --audit      # 校验规则文件里引用的路径/文件是否还存在
  python sync.py --restore    # 从最近一次备份恢复
"""

import datetime
import glob
import hashlib
import json
import os
import shutil
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")


def load_config(allow_fallback=False):
    """从同目录 config.json 读配置；只读自检允许回退到同目录。"""
    if not os.path.exists(CONFIG_PATH):
        if allow_fallback:
            return {
                "rules_root": HERE,
                "targets": {},
                "pointer_targets": {},
                "summary_sources": {},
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
    for k in ("rules_root",):
        if k not in cfg or not cfg[k] or str(cfg[k]).startswith("<"):
            if allow_fallback:
                cfg["rules_root"] = HERE
                cfg["_fallback_mode"] = True
            else:
                sys.exit("[错误] config.json 里 %s 未填写（当前值=%r）。请填真实路径。" % (k, cfg.get(k)))
    return cfg


_READONLY_MODE = any(flag in sys.argv[1:] for flag in ("--check", "--audit"))
CFG = load_config(allow_fallback=_READONLY_MODE)
BASE = CFG["rules_root"]
RULES = os.path.join(BASE, "RULES.md")
RULES_DIR = os.path.join(BASE, "rules")
INDEX = os.path.join(RULES_DIR, "00-INDEX.md")
ENVTOOLS = os.path.join(BASE, "ENV-TOOLS.txt")
BACKUP_DIR = os.path.join(BASE, "_backup")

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

USER_STUB_TARGET = CFG.get("user_stub_target")
if USER_STUB_TARGET and str(USER_STUB_TARGET).startswith("<"):
    USER_STUB_TARGET = None

GENERATED_BANNER = """<!-- ============================================================
     本文件由 {sync} 自动生成，请勿直接编辑。
     改动会在下次同步时被覆盖。
     要改规则 -> 改 {rules_dir} 对应文档（+ RULES.md 速查表）-> 运行 python {sync}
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

- **Name:** <填你的称呼>
- **Notes:** 简体中文交流。

## Context

- **机器与环境**：见 {envtools} 与 `设备画像.md`。
- **风格**：技术细节优先，先结论后依据，改前给风险与回退。
- **权限现实**：<填账号是否在管理员组、提权方式>。
""".format(rules=RULES, envtools=ENVTOOLS)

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
    """原子写：先写临时文件再替换，避免写一半损坏（统一 LF）。"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".sync-tmp"
    clean = text.replace("\r\n", "\n")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(clean)
    os.replace(tmp, path)


def banner():
    return GENERATED_BANNER.replace("{ts}", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


def load_rules_docs():
    """读入 rules/ 文档组（权威源）。返回 [(文件名, 文本), ...] 按文件名排序。"""
    if not os.path.isdir(RULES_DIR):
        sys.exit("[错误] 找不到权威源文档组: %s" % RULES_DIR)
    docs = []
    for path in sorted(glob.glob(os.path.join(RULES_DIR, "*.md"))):
        docs.append((os.path.basename(path), read_utf8(path)))
    if not docs:
        sys.exit("[错误] %s 下没有 .md 文档" % RULES_DIR)
    return docs


def load_sources():
    """返回权威源全文（rules 文档组拼接），供全文型目标与校验使用。"""
    if not os.path.exists(RULES):
        sys.exit("[错误] 找不到输入文件: %s（须保留速查表）" % RULES)
    docs = load_rules_docs()
    return "\n\n".join(t for _, t in docs)


ENV_HEADER = """========================================================================
环境与工具调用规则 —— 环境与工具清单（ENV-TOOLS）
适用：任何在本机工作的 AI agent / 模型
来源：rules/ 文档拼装（**由 sync.py 自动生成，不要手改**）
性质：完整参考清单，**不注入**任何工具（太长），按需读取
纪律部分见：%s（纪律速查表）；入口路由见 %s
要改环境事实 -> 改 rules/ 对应文档 -> 运行 python %s
生成时间：{ts}
========================================================================
"""


def env_body():
    """从 rules/ 文档组排除入口与元规则后拼出环境与工具清单（生成物）。"""
    docs = load_rules_docs()
    segs = [t for name, t in docs if not name.startswith(ENVTOOLS_EXCLUDE)]
    seg = "\n\n".join(s.rstrip() for s in segs) if segs else "（当前脱敏模板仅保留通用纪律与机制，未配置本机环境工具清单）"
    head = ENV_HEADER.format(RULES, INDEX, os.path.join(HERE, "sync.py"), ts="{ts}")
    head = head.replace("{ts}", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return head + "\n\n" + seg + "\n\n文件结束\n"


def body_for(kind, full_text):
    if kind == "rules":
        return banner() + "\n" + full_text.rstrip() + "\n"
    raise ValueError("未知目标类型: %s" % kind)


def pointer_body(index_path):
    """指针模式：入口路由 + 内联核心纪律。"""
    return """<!-- 本文件由 sync.py 生成（指针模式）。不要手改。 -->
# 本机规则索引

入口路由见：**{p}**

【强制】任何任务开始前先过一遍下面几条，并按路由读相关文档：
1. 先只读确认再动手；修改文件禁止全量读取（定位后再读）。
2. 大输入小输出；按需选路读文档，不要一口气读全量。
3. 写操作后立刻回读校验，按 [已确认]/[已失败]/[无法确认] 三态报告。
4. 不做破坏性操作（删/覆盖/改系统），除非用户明确授权；写文件前先过落位规则。
5. 不凭记忆操作本机 —— 路径/端口/解释器一律查设备画像或实际检查。
6. 每轮任务收尾：判断是否有应进规则的新知识（有则改 rules/ 对应文档并跑 sync），
   并清掉本轮临时产物（可恢复删除）。
7. 全程使用简体中文回复；所有自动生成的标题（会话/任务/步骤/文档/报告标题等，
   专有名词与代码标识符除外）一律用简体中文，不得默认输出英文标题。

【按需读】rules/ 文档组（{rules_dir}）：
01-纪律（每轮必读）｜02-硬约束（每轮必读）｜其余按 00-INDEX.md 路由表按需读。
任务该读哪几篇：看 00-INDEX.md 的路由表。完整拼装版见 ENV-TOOLS.txt（不注入，按需读）。

【规则维护】改规则 = 改 rules/ 对应文档（唯一权威源）+ 同步速查表 RULES.md，
改完运行 `python {sync}`（sync 自带引用审计，死引用会拒绝写入）。
""".format(p=index_path, rules_dir=RULES_DIR, sync=os.path.join(HERE, "sync.py"))


SUMMARY_BANNER = """<!-- ============================================================
     本文件由 sync.py 从 {src} 生成，请勿直接编辑。
     要改 -> 改源文件 {src} -> 运行 python {sync}
     占位符（磁盘/内存/模型/代理/日期）在同步时现场注入，避免摘要里的数字腐烂。
     生成时间：{ts}
     ============================================================ -->
"""

SNAPSHOT_HEAD = "<!-- ===== LIVE-SNAPSHOT 开始（每次同步现采，不参与一致性比对） ===== -->"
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
    for l in lines:
        if l.strip() == SNAPSHOT_HEAD:
            skip = True
            continue
        if l.strip() == SNAPSHOT_TAIL:
            skip = False
            continue
        if skip or l.startswith("     生成时间：") or l.startswith("生成时间："):
            continue
        out.append(l)
    return "\n".join(out)


def summary_body(src_path):
    src = read_utf8(src_path)
    body = livefacts.render(src)
    b = SUMMARY_BANNER.format(src=src_path, sync=os.path.join(HERE, "sync.py"), ts="{ts}")
    b = b.replace("{ts}", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return b + "\n" + body.rstrip() + "\n" + snapshot_block(livefacts.collect())


def cmd_check(full_text):
    if CFG.get("_fallback_mode"):
        print("[提示] 未找到有效 config.json，当前仅检查本地规则源目录：%s\n" % BASE)
    docs = load_rules_docs()
    print("权威源（rules 文档组 %d 份）：" % len(docs))
    for name, text in docs:
        print("  %-22s %6d 字符" % (name, len(text)))
    print("派生件（手工维护，须与权威源同步）：")
    if os.path.exists(RULES):
        print("  %s  %d 字节  sha256=%s" % (RULES, os.path.getsize(RULES), sha256_of(RULES)[:16]))
    else:
        print("  [缺失] %s" % RULES)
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
                print("  [警告] %s %d 字符，超出单文档预算（6 万），建议再拆" % (name, len(text)))
                ok_index = False
        if ok_index:
            print("  [OK] 路由表覆盖全部文档，单文档体量在预算内")

    if CFG.get("_fallback_mode"):
        print("\n结论：%s（本地只读自检模式）" % ("源结构完好" if ok_index else "存在索引警告"))
        return 0 if ok_index else 1

    print("\n生成物（由 rules 拼装，sync.py 负责）：")
    if os.path.exists(ENVTOOLS):
        print("  %s  %d 字节  sha256=%s" % (ENVTOOLS, os.path.getsize(ENVTOOLS), sha256_of(ENVTOOLS)[:16]))
    else:
        print("  [缺失·待生成] %s" % ENVTOOLS)

    print("\n各工具副本状态：")
    ok = True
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
            print("  [缺失] %s" % target)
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
    if os.path.exists(os.path.join(BACKUP_DIR, "last")):
        print("\n最近一次备份：%s" % os.path.join(BACKUP_DIR, "last"))
    print("\n结论：%s" % ("全部已同步" if (ok and ok_index) else "存在差异，建议运行 python sync.py"))
    return 0 if (ok and ok_index) else 1


def cmd_sync(full_text, skip_audit=False):
    if not skip_audit:
        print("=== 同步前引用审计 ===")
        srcs = [os.path.join(RULES_DIR, n) for n, _ in load_rules_docs()] + [RULES]
        srcs += [s for s in CFG.get("audit_extra_sources", []) if not str(s).startswith("<") and os.path.exists(s)]
        if audit_refs.audit(sources=srcs, quiet=True) != 0:
            print("[拒绝写入] 规则里有失效引用（见上方清单）——按 O4b 先修规则，")
            print("          或确需强行同步时用：python sync.py --no-audit")
            return 1
        print("审计通过（可编辑源），开始同步。\n")
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(BACKUP_DIR, ts)
    os.makedirs(bdir, exist_ok=True)
    print("备份目录：%s" % bdir)

    backup_targets = (
        list(TARGETS.keys())
        + list(POINTER_TARGETS.keys())
        + list(SUMMARY_TARGETS.values())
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

    written = 0
    for target, kind in TARGETS.items():
        content = body_for(kind, full_text)
        old = read_utf8(target) if os.path.exists(target) else ""
        if strip_volatile(old) == strip_volatile(content) and old:
            print("  [跳过，内容相同] %s" % target)
            continue
        write_utf8(target, content)
        print("  [已写入 %6d 字节] %s" % (os.path.getsize(target), target))
        written += 1

    for target, txtpath in POINTER_TARGETS.items():
        content = pointer_body(txtpath)
        old = read_utf8(target) if os.path.exists(target) else ""
        if old == content:
            print("  [跳过·指针] %s" % target)
            continue
        write_utf8(target, content)
        print("  [已写入 %6d 字节·指针] %s" % (os.path.getsize(target), target))
        written += 1

    env_content = env_body()
    old_env = read_utf8(ENVTOOLS) if os.path.exists(ENVTOOLS) else ""
    if strip_volatile(old_env) == strip_volatile(env_content) and old_env:
        print("  [跳过·生成物] %s" % ENVTOOLS)
    else:
        write_utf8(ENVTOOLS, env_content)
        print("  [已写入 %6d 字节·切片] %s" % (os.path.getsize(ENVTOOLS), ENVTOOLS))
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
        print("  [已写入 %6d 字节·摘要] %s" % (os.path.getsize(target), target))
        written += 1

    if USER_STUB_TARGET:
        if not os.path.exists(USER_STUB_TARGET):
            write_utf8(USER_STUB_TARGET, USER_STUB)
            print("  [已创建骨架] %s" % USER_STUB_TARGET)
        else:
            print("  [保持不动] %s（画像文件不随规则重写）" % USER_STUB_TARGET)

    print("\n完成：写入 %d 个文件。" % written)
    print("注意：ENV-TOOLS.txt 不注入各工具（太长，按需读取）：")
    print("      %s" % ENVTOOLS)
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
    print("")
    return audit_refs.audit()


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
