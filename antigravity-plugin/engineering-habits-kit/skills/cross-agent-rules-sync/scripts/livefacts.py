#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""livefacts.py（参数化版）—— 采集「会动态变化的环境数值」，供摘要模板注入。

这是 ai-habits 规则体系的脱敏参数化版，属通用模板版。
采集项（磁盘盘符、代理进程名、代理端口、TUN 网卡关键词、模型配置路径）从同目录 config.json 读。
"""

import datetime
import json
import os
import re
import shutil
import socket
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")


def _load_livefacts_cfg():
    """从 config.json 读 livefacts 配置段。读不到返回缺省。"""
    defaults = {
        "disks": ["C"],
        "proxy_process": "",
        "proxy_port": None,
        "tun_keywords": ["wintun", "tunnel"],
        "model_config_path": "",
    }
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        lf = cfg.get("livefacts", {})
        for k in defaults:
            if k in lf and lf[k] is not None and not str(lf[k]).startswith("<"):
                defaults[k] = lf[k]
    except Exception:
        pass
    return defaults


_LF = _load_livefacts_cfg()


def _disk_free(letter):
    try:
        root = (letter + ":\\") if os.name == "nt" else "/"
        return shutil.disk_usage(root)[2] / (1024 ** 3)
    except Exception:
        return None


def _meminfo():
    """返回 (物理内存 GB, 提交上限 GB, 当前已提交 GB)。"""
    if os.name != "nt":
        return None, None, None
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        phys = st.ullTotalPhys / (1024 ** 3)
        limit = st.ullTotalPageFile / (1024 ** 3)
        used = (st.ullTotalPageFile - st.ullAvailPageFile) / (1024 ** 3)
        return phys, limit, used
    except Exception:
        return None, None, None


def _default_model():
    """读主模型配置里的当前模型名。路径从 config.json 读。"""
    p = _LF["model_config_path"]
    if not p or str(p).startswith("<"):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            head = f.read(4096)
        m = re.search(r'^\s*model\s*=\s*"([^"]+)"', head, re.M)
        if m:
            return m.group(1)
    except Exception:
        pass
    return None


def _tun_adapters():
    """检查处于 Up 状态的 TUN 全局虚拟网卡（无黑窗口调用）。"""
    if os.name != "nt":
        return []
    kws = [str(x).strip() for x in _LF.get("tun_keywords", []) if re.match(r"^[A-Za-z0-9_-]+$", str(x).strip())]
    if not kws:
        return []
    pattern = "|".join(kws)
    ps = (
        "Get-NetAdapter | Where-Object { $_.Status -eq 'Up' -and "
        "($_.Name -match '" + pattern + "' -or $_.InterfaceDescription -match '" + pattern + "') } "
        "| ForEach-Object { $_.Name }"
    )
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=15,
            encoding="utf-8", errors="replace", creationflags=flags,
        )
        return [x.strip() for x in (r.stdout or "").splitlines() if x.strip()]
    except Exception:
        return []


def _check_proc_running(proc_name):
    """不闪黑窗口地检查进程是否存在。"""
    if os.name != "nt" or not proc_name:
        return "未知"
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run(
            ["tasklist.exe", "/FI", "IMAGENAME eq %s" % proc_name, "/NH"],
            capture_output=True, text=True, timeout=10,
            encoding="gbk", errors="replace", creationflags=flags,
        )
        return "在" if proc_name.lower() in (r.stdout or "").lower() else "无"
    except Exception:
        return "未知"


def _proxy_state():
    """代理状态四态判定：进程在 != 代理可用，须结合系统开关、端口与 TUN 模式。"""
    if os.name != "nt":
        env_proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY") or os.environ.get("http_proxy")
        return "环境变量代理=%s" % (env_proxy if env_proxy else "无")

    proc_name = _LF["proxy_process"]
    port = _LF["proxy_port"]
    tun = _tun_adapters()

    enable = "?"
    try:
        import winreg
        sk = "Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings"
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, sk)
        enable = str(winreg.QueryValueEx(key, "ProxyEnable")[0])
    except Exception:
        pass

    listening = "未测"
    if port:
        try:
            s = socket.socket()
            s.settimeout(0.4)
            listening = "是" if s.connect_ex(("127.0.0.1", int(port))) == 0 else "否"
            s.close()
        except Exception:
            listening = "否"

    if not proc_name and not tun and enable == "?":
        return "未配置代理进程名（见 config.json livefacts.proxy_process）"

    proc = _check_proc_running(proc_name) if proc_name else "未配置"
    if tun:
        verdict = "走代理(TUN 全局)"
    elif enable == "1" and (listening == "是" or not port):
        verdict = "走代理(系统代理)"
    else:
        verdict = "直连"

    return "进程 %s(%s) | ProxyEnable=%s | 端口(%s)监听=%s | TUN=%s | 判定=%s" % (
        proc_name or "-", proc, enable, port or "-", listening, "/".join(tun) if tun else "无", verdict
    )


def collect():
    """返回 {占位符名: 值}。"""
    out = {}
    out["核对日期"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    parts = []
    for letter in _LF["disks"]:
        free = _disk_free(letter)
        if free is not None:
            parts.append("%s 剩 %.1f GB" % (letter, free))
    out["磁盘剩余"] = " | ".join(parts) if parts else "未测"

    phys, limit, used = _meminfo()
    if phys:
        out["内存"] = "物理 %.2f GB | 提交上限 %.1f GB（已提交 %.1f GB）" % (phys, limit, used)
    else:
        out["内存"] = "未测"

    dm = _default_model()
    out["默认模型"] = dm if dm else "未在配置读到"
    out["代理状态"] = _proxy_state()
    return out


def render(text, facts=None):
    """把文本里的 {{占位符}} 换成实际采集值。"""
    facts = facts if facts is not None else collect()
    for k, v in facts.items():
        text = text.replace("{{%s}}" % k, str(v))
    return text


if __name__ == "__main__":
    for k, v in collect().items():
        print("%-10s %s" % (k, v))
