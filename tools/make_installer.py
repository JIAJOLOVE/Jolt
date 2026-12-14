#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""组装安装包：packaging/ 的安装脚本 + dist/Jolt.exe + 图标 + 说明 → 安装包/下载/。

**安装脚本的源文件在 `packaging/`（受版本控制）**；`安装包/下载/` 是产物目录，
被 .gitignore 排除，里面的东西随时可以重新生成，不要手改。

顺序是先打包 exe，再组装：

    python -m PyInstaller --noconfirm packaging/Jolt.spec
    python tools/make_installer.py
"""

import os
import re
import shutil
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK = os.path.join(ROOT, "packaging")
OUT = os.path.join(ROOT, "安装包", "下载")
EXE = os.path.join(ROOT, "dist", "Jolt.exe")
ICON = os.path.join(ROOT, "assets", "jolt.ico")
MANUAL = os.path.join(ROOT, "安装包", "安装说明.md")

MEMBERS = ["Jolt.exe", "jolt.ico", "install.ps1", "uninstall.ps1",
           "jolt-gui.vbs", "安装.cmd", "卸载.cmd", "安装说明.md", "示例.jol"]


def version():
    with open(os.path.join(ROOT, "jolt.py"), encoding="utf-8-sig") as fh:
        m = re.search(r'^VERSION = "([^"]+)"', fh.read(), re.M)
    return m.group(1) if m else "0.0.0"


def newest_source():
    """最近改动过的 .py，用来判断 exe 是不是旧了（看时间戳，不看人嘴）。

    只算 .py：安装脚本（.ps1/.cmd）是单独放进压缩包的文件，不打进 exe，
    它们改新了不代表 exe 要重打。
    """
    newest, when = None, 0.0
    for name in os.listdir(ROOT):
        if not name.endswith(".py"):
            continue
        path = os.path.join(ROOT, name)
        if not os.path.isfile(path):
            continue
        t = os.path.getmtime(path)
        if t > when:
            newest, when = name, t
    return newest, when


def main():
    if not os.path.exists(EXE):
        print("找不到 dist/Jolt.exe，先打包 exe：")
        print("  python -m PyInstaller --noconfirm build/Jolt.spec")
        return 2

    os.makedirs(OUT, exist_ok=True)
    for name in sorted(os.listdir(PACK)):
        src = os.path.join(PACK, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(OUT, name))
    shutil.copy2(EXE, os.path.join(OUT, "Jolt.exe"))
    if os.path.exists(ICON):
        shutil.copy2(ICON, os.path.join(OUT, "jolt.ico"))
    else:
        print("警告：没找到 assets/jolt.ico，安装包里的图标会缺")
    if os.path.exists(MANUAL):
        shutil.copy2(MANUAL, os.path.join(OUT, "安装说明.md"))

    ver = version()
    zip_path = os.path.join(OUT, f"Jolt-v{ver}-win64.zip")
    missing = []
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in MEMBERS:
            path = os.path.join(OUT, name)
            if os.path.exists(path):
                zf.write(path, name)
            else:
                missing.append(name)

    size = os.path.getsize(zip_path) / 1024 / 1024
    print(f"版本 {ver}  →  {os.path.relpath(zip_path, ROOT)}  ({size:.1f} MB)")
    for name in MEMBERS:
        print(f"  {'ok ' if os.path.exists(os.path.join(OUT, name)) else '缺 '} {name}")
    if missing:
        print("有文件缺失，zip 不完整：" + "、".join(missing))
        return 1

    name, when = newest_source()
    exe_t = os.path.getmtime(EXE)
    if when > exe_t + 1:
        print(f"\n注意：{name} 比 exe 新（exe {time.strftime('%H:%M:%S', time.localtime(exe_t))}"
              f"，源码 {time.strftime('%H:%M:%S', time.localtime(when))}）——先重新打包 exe")
        return 1
    print("\nexe 比所有源码都新，可以发")
    return 0


if __name__ == "__main__":
    sys.exit(main())
