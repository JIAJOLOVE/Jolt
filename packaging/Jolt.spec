# -*- mode: python ; coding: utf-8 -*-
"""Jolt.exe 的 PyInstaller 打包配置（跨机器可用，路径以 SPECPATH 为基准）。

构建：
    python -m PyInstaller --noconfirm packaging/Jolt.spec
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(SPECPATH)))
DATAS = [("assets", "assets"), ("lib", "lib"), ("docs", "docs"),
         ("examples", "examples"), ("tests", "tests"), ("plugins", "plugins")]
DATAS = [(os.path.join(ROOT, src), dst) for src, dst in DATAS
         if os.path.isdir(os.path.join(ROOT, src))]

a = Analysis(
    [os.path.join(ROOT, "jolt_launcher.py")],
    pathex=[ROOT],
    binaries=[],
    datas=DATAS,
    hiddenimports=["jolt_studio", "jolt_setup", "jolt_hud", "jolt_act",
                   "jolt_img", "jolt_plugin"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Jolt",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[os.path.join(ROOT, "assets", "jolt.ico")],
)
