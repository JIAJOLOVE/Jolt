# -*- coding: utf-8 -*-
"""头文件插件示例：把 .ai / .pdf 的第一页渲染成 PNG。

协议：preview(path, out_dir=None) -> png 路径 或 None

用 Windows 自带的 Windows.Data.Pdf（WinRT）渲染，
所以 .ai 必须是「PDF 兼容」存的（Illustrator 默认勾选，绝大多数 .ai 都是）。
不可用时返回 None，Studio 会按普通文件处理。
"""
import hashlib
import os
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PS1 = os.path.join(HERE, "pdf2png.ps1")


def _powershell():
    p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                     "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return p if os.path.isfile(p) else "powershell.exe"


def preview(path, out_dir=None):
    if not path or not os.path.isfile(path):
        return None
    if os.path.splitext(path)[1].lower() not in (".ai", ".pdf"):
        return None
    try:
        st = os.stat(path)
        key = hashlib.sha1((
            "%s|%d|%d" % (os.path.abspath(path), st.st_size, int(st.st_mtime))
        ).encode("utf-8", "replace")).hexdigest()[:16]
    except OSError:
        return None
    out_dir = out_dir or os.path.join(tempfile.gettempdir(), "jolt_plugin_preview")
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError:
        return None
    out = os.path.join(out_dir, key + ".png")
    if os.path.isfile(out) and os.path.getsize(out) > 0:
        return out
    try:
        r = subprocess.run(
            [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", PS1,
             "-Pdf", os.path.abspath(path), "-OutPng", out],
            capture_output=True, timeout=90)
    except Exception:
        return None
    if r.returncode == 0 and os.path.isfile(out) and os.path.getsize(out) > 0:
        return out
    return None
