#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨平台活事实采集器（livefacts.py）。

设计原则：
  - 非 Windows 平台明确返回 UNSUPPORTED，不伪装成空正常值。
  - 过滤列表元素级占位符（如 ["<盘符>"]）。
  - 覆盖大小写代理环境变量与安全句柄关闭；Windows 探测使用 pwsh.exe + CREATE_NO_WINDOW。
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
_CAND_ROOT = os.path.dirname(HERE)
DEFAULT_ROOT = (
    os.path.join(_CAND_ROOT, "resources")
    if (not os.path.isdir(os.path.join(_CAND_ROOT, "rules")) and os.path.isdir(os.path.join(_CAND_ROOT, "resources", "rules")))
    else _CAND_ROOT
)


def _is_placeholder(val):
    s = str(val).strip()
    return (not s) or (s.startswith("<") and s.endswith(">"))


def _load_cfg(root=DEFAULT_ROOT):
    defaults = {
        "disks": [],
        "proxy_process": "",
        "proxy_port": None,
        "tun_keywords": ["wintun", "tunnel"],
        "model_config_path": "",
    }
    cfg_p = os.path.join(root, "config.json")
    if not os.path.isfile(cfg_p):
        return defaults
    try:
        with open(cfg_p, "r", encoding="utf-8") as f:
            lf = json.load(f).get("livefacts", {})
    except Exception:
        return defaults

    if isinstance(lf.get("disks"), list):
        defaults["disks"] = [str(x).strip() for x in lf["disks"] if not _is_placeholder(x)]
    if isinstance(lf.get("tun_keywords"), list):
        defaults["tun_keywords"] = [
            str(x).strip() for x in lf["tun_keywords"]
            if not _is_placeholder(x) and re.match(r"^[A-Za-z0-9_-]+$", str(x).strip())
        ]
    for k in ("proxy_process", "model_config_path"):
        if lf.get(k) and not _is_placeholder(lf[k]):
            defaults[k] = str(lf[k]).strip()
    if lf.get("proxy_port") is not None and not _is_placeholder(lf["proxy_port"]):
        try:
            defaults["proxy_port"] = int(lf["proxy_port"])
        except ValueError:
            pass
    return defaults


def _disk_free(entries):
    if not entries:
        return "UNSUPPORTED(未配置盘符或挂载点)"
    seen_targets = set()
    parts = []
    for entry in entries:
        if os.name == "nt":
            target = (entry.rstrip(":\\/") + ":\\") if len(entry) <= 2 else entry
        else:
            target = entry if os.path.isabs(entry) else "/"
        if target in seen_targets:
            continue
        seen_targets.add(target)
        try:
            free_gb = shutil.disk_usage(target)[2] / (1024 ** 3)
            parts.append(f"{target} 剩 {free_gb:.1f} GB")
        except Exception:
            parts.append(f"{target} 无法读取")
    return " | ".join(parts) if parts else "UNSUPPORTED"


def _meminfo():
    if os.name != "nt":
        return "UNSUPPORTED(仅 Windows 实现)"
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
        return f"物理 {phys:.2f} GB | 提交上限 {limit:.1f} GB（已提交 {used:.1f} GB）"
    except Exception as exc:
        return f"UNKNOWN({type(exc).__name__})"


def _proxy_state(cfg):
    env_vars = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
    env_hits = [f"{k}={os.environ[k]}" for k in env_vars if os.environ.get(k)]
    if os.name != "nt":
        return "环境变量代理=" + (",".join(env_hits) if env_hits else "无") + " | TUN=UNSUPPORTED"

    enable = "UNKNOWN"
    proxy_srv = ""
    try:
        import winreg
        subkey = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            enable = str(winreg.QueryValueEx(key, "ProxyEnable")[0])
            try:
                proxy_srv = str(winreg.QueryValueEx(key, "ProxyServer")[0])
            except OSError:
                proxy_srv = ""
    except Exception:
        pass

    port = cfg.get("proxy_port")
    if not port and proxy_srv:
        m_p = re.search(r":(\d{2,5})", proxy_srv)
        if m_p:
            port = int(m_p.group(1))
    listening = "未配置"
    if port:
        try:
            with socket.socket() as sock:
                sock.settimeout(0.4)
                listening = "是" if sock.connect_ex(("127.0.0.1", int(port))) == 0 else "否"
        except Exception:
            listening = "否"

    proc_state = "未配置"
    proc_name = cfg.get("proxy_process")
    if proc_name and not re.match(r"^[A-Za-z0-9._-]+$", proc_name):
        proc_state = "INVALID_NAME"
    elif proc_name:
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            r = subprocess.run(
                ["tasklist.exe", "/FI", f"IMAGENAME eq {proc_name}", "/NH"],
                capture_output=True, text=True, encoding="gbk", errors="replace",
                timeout=10, creationflags=flags,
            )
            if r.returncode != 0:
                proc_state = f"UNKNOWN(rc={r.returncode})"
            else:
                lines = [ln.strip().split()[0].lower() for ln in (r.stdout or "").splitlines() if ln.strip()]
                proc_state = "在" if proc_name.lower() in lines else "无"
        except Exception:
            proc_state = "UNKNOWN"

    tun = []
    tun_err = ""
    kws = cfg.get("tun_keywords") or []
    ps_bin = shutil.which("pwsh.exe") or shutil.which("pwsh") or shutil.which("powershell.exe")
    if kws and not ps_bin:
        tun_err = "UNKNOWN(无可用PowerShell)"
    elif kws and ps_bin:
        pattern = "|".join(kws)
        ps = (
            "Get-NetAdapter | Where-Object { $_.Status -eq 'Up' -and "
            f"($_.Name -match '{pattern}' -or $_.InterfaceDescription -match '{pattern}') }} "
            "| ForEach-Object { $_.Name }"
        )
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            r = subprocess.run(
                [ps_bin, "-NoProfile", "-NonInteractive", "-Command", ps],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=15, creationflags=flags,
            )
            if r.returncode != 0:
                tun_err = f"UNKNOWN(rc={r.returncode})"
            else:
                tun = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
        except Exception:
            tun_err = "UNKNOWN"

    if tun:
        verdict = "走代理(TUN 全局)"
    elif tun_err:
        verdict = "UNKNOWN(TUN查询失败)"
    elif enable == "1" and listening == "否":
        verdict = "异常(ProxyEnable=1但代理端口未监听·假在线)"
    elif enable == "1" and (listening == "是" or not port):
        verdict = "走代理(系统代理)"
    else:
        verdict = "直连"

    tun_label = tun_err if tun_err else ("/".join(tun) if tun else "无")
    return (
        f"进程={proc_state} | ProxyEnable={enable} | 端口({port or '-'})={listening} | "
        f"TUN={tun_label} | env={len(env_hits)} | 判定={verdict}"
    )


def _default_model(cfg):
    mp = cfg.get("model_config_path")
    if not mp or not os.path.isfile(mp):
        return "未配置"
    try:
        with open(mp, "r", encoding="utf-8") as f:
            head = f.read(8192)
        # 仅解析 TOML 顶层区域，忽略注释行与 [section] 节区内的同名键
        for ln in head.splitlines():
            st = ln.strip()
            if not st or st.startswith("#"):
                continue
            if st.startswith("["):
                break
            m = re.match(r'^model\s*=\s*"([^"]+)"', st)
            if m:
                return m.group(1)
        return "未在配置中读到"
    except Exception:
        return "UNKNOWN"


def collect(root=DEFAULT_ROOT):
    cfg = _load_cfg(root)
    return {
        "核对日期": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "磁盘剩余": _disk_free(cfg["disks"]),
        "内存": _meminfo(),
        "默认模型": _default_model(cfg),
        "代理状态": _proxy_state(cfg),
    }


def render(text, facts=None, root=DEFAULT_ROOT):
    facts = facts if facts is not None else collect(root=root)
    out = text
    for k, v in facts.items():
        out = out.replace("{{" + k + "}}", str(v))
    return out


if __name__ == "__main__":
    for k, v in collect().items():
        print(f"{k:<8} {v}")
