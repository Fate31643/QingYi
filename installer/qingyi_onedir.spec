# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir 构建配置（供 Inno Setup 安装包使用）。

用法：python installer/build_installer.py
输出：dist_installer/QingYi/QingYi.exe 与 _internal/（离线 OCR 由安装器装到 exe 同级 components/ocr，不重复内嵌）
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # installer/ 的上一级即项目根目录

hiddenimports = [
    "uia_gen.UIAutomationClient",
    "uia_gen._944DE083_8FB8_45CF_BCB7_C477ACB2F897_0_1_0",
] + collect_submodules("comtypes")

datas = [
    (str(ROOT / "licenses" / "THIRD_PARTY_LICENSES.txt"), "licenses"),
]

a = Analysis(
    [str(ROOT / "src" / "main.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "numpy", "matplotlib"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="QingYi",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "logo.ico"),
    version=str(ROOT / "installer" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="QingYi",
)
