"""一键构建轻译 Windows 安装包：PyInstaller onedir -> Inno Setup Setup.exe。

用法：
  python installer/build_installer.py                # 完整两段构建
  python installer/build_installer.py --skip-pyinstaller  # 复用已有 onedir 产物，仅重打安装包
  python installer/build_installer.py --iscc "C:\\path\\to\\ISCC.exe"

版本号唯一权威源为根目录 VERSION；本脚本自动同步 src/settings_ui.py 的 VERSION、
installer/version_info.txt 与编译时 /DMyAppVersion，保证版本号不会漏改。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
ISCC_CANDIDATES = [
    r"E:\Tools\InnoSetup\ISCC.exe",
    r"C:\InnoSetup\ISCC.exe",
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
    str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe"),
    str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 7" / "ISCC.exe"),
]


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_iscc(explicit: str | None) -> Path:
    cands = []
    if explicit:
        cands.append(explicit)
    if os.environ.get("ISCC_PATH"):
        cands.append(os.environ["ISCC_PATH"])
    found_on_path = shutil.which("ISCC.exe") or shutil.which("iscc")
    if found_on_path:
        cands.append(found_on_path)
    cands.extend(ISCC_CANDIDATES)
    for c in cands:
        if c and Path(c).is_file():
            return Path(c).resolve()
    raise SystemExit(
        "未找到 Inno Setup 编译器 ISCC.exe。请先安装 Inno Setup 6（可免管理员）：\n"
        "  innosetup-6.7.3.exe /VERYSILENT /CURRENTUSER /DIR=E:\\Tools\\InnoSetup\n"
        "并将中文语言包 ChineseSimplified.isl 放入其 Languages 目录，或用 --iscc 指定路径。"
    )


def render_version_info(ver: str) -> str:
    a, b, c = (int(x) for x in ver.split("."))
    v4 = f"{a}.{b}.{c}.0"
    return f"""# UTF-8
# 由 installer/build_installer.py 根据根目录 VERSION 自动生成。

VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({a}, {b}, {c}, 0),
    prodvers=({a}, {b}, {c}, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '080404b0',
          [
            StringStruct('CompanyName', 'Fate31643'),
            StringStruct('FileDescription', '轻译'),
            StringStruct('FileVersion', '{v4}'),
            StringStruct('InternalName', 'QingYi'),
            StringStruct('LegalCopyright', 'Copyright (c) 2026 Fate31643 (Apache-2.0)'),
            StringStruct('OriginalFilename', 'QingYi.exe'),
            StringStruct('ProductName', '轻译'),
            StringStruct('ProductVersion', '{v4}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""


def sync_versions(ver: str) -> None:
    settings_py = ROOT / "src" / "settings_ui.py"
    text = settings_py.read_text(encoding="utf-8")
    new_text, n = re.subn(r'^VERSION\s*=\s*"[^"]+"', f'VERSION = "{ver}"', text, count=1, flags=re.M)
    if n != 1:
        raise SystemExit(f"未能在 {settings_py} 中找到 VERSION 定义")
    if new_text != text:
        settings_py.write_text(new_text, encoding="utf-8")
        print(f"[version] 已同步 {settings_py.name} VERSION = {ver}")

    (ROOT / "installer" / "version_info.txt").write_text(render_version_info(ver), encoding="utf-8")

    # setup.iss 需要 UTF-8 BOM（供 Inno Setup 正确识别中文）；确保 BOM 存在
    iss = ROOT / "installer" / "setup.iss"
    raw = iss.read_bytes()
    if not raw.startswith(b"\xef\xbb\xbf"):
        iss.write_bytes(b"\xef\xbb\xbf" + raw)
    print(f"[version] 已同步 version_info.txt 与 setup.iss (BOM)，版本 {ver}")


def clean_dirs(dirs: list[Path]) -> None:
    for d in dirs:
        if d.is_dir():
            print(f"[clean] 删除 {d}")
            shutil.rmtree(d, ignore_errors=True)
    for cache in (ROOT / "src" / "__pycache__", ROOT / "src" / "uia_gen" / "__pycache__",
                  ROOT / "installer" / "__pycache__"):
        if cache.is_dir():
            shutil.rmtree(cache, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--iscc", default=None, help="ISCC.exe 完整路径")
    ap.add_argument("--skip-pyinstaller", action="store_true", help="跳过 PyInstaller，仅重编 Inno 安装包")
    args = ap.parse_args()

    os.chdir(ROOT)
    ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", ver):
        raise SystemExit(f"VERSION 格式不正确: {ver!r}（应为 x.y.z）")

    # 前置依赖检查
    if not (ROOT / "components" / "ocr" / "runtime" / "lw_ppocr_c.dll").is_file():
        raise SystemExit("缺少离线 OCR 组件 components/ocr，请先运行：python tools/fetch_ocr.py")
    if not (ROOT / "licenses" / "THIRD_PARTY_LICENSES.txt").is_file():
        raise SystemExit("缺少许可文件 licenses/THIRD_PARTY_LICENSES.txt，请先运行：python licenses/build_licenses.py")

    sync_versions(ver)
    iscc = find_iscc(args.iscc)
    print(f"[toolchain] ISCC = {iscc}")

    onedir = ROOT / "dist_installer" / "QingYi"
    if not args.skip_pyinstaller:
        clean_dirs([ROOT / "build_installer", ROOT / "dist_installer"])
        cmd = [
            sys.executable, "-m", "PyInstaller",
            "--noconfirm", "--clean",
            "--distpath", str(ROOT / "dist_installer"),
            "--workpath", str(ROOT / "build_installer"),
            str(ROOT / "installer" / "qingyi_onedir.spec"),
        ]
        print("[build] 执行 PyInstaller onedir ...")
        subprocess.run(cmd, cwd=str(ROOT), check=True)
    else:
        if not (onedir / "QingYi.exe").is_file():
            raise SystemExit(f"--skip-pyinstaller 指定了复用产物，但 {onedir / 'QingYi.exe'} 不存在")

    if not (onedir / "QingYi.exe").is_file():
        raise SystemExit("PyInstaller 未产出 QingYi.exe")

    print("[build] 执行 Inno Setup 编译安装包 ...")
    subprocess.run(
        [str(iscc), f"/DMyAppVersion={ver}", str(ROOT / "installer" / "setup.iss")],
        cwd=str(ROOT / "installer"), check=True,
    )

    setup_exe = ROOT / "release" / f"QingYi_Setup_v{ver}.exe"
    if not setup_exe.is_file():
        raise SystemExit(f"安装包未生成：{setup_exe}")

    # 构建完成后清理 PyInstaller 中间工作目录，保留 dist_installer 供增量 --skip-pyinstaller 使用
    shutil.rmtree(ROOT / "build_installer", ignore_errors=True)

    size = setup_exe.stat().st_size
    digest = sha256_of(setup_exe)
    print(f"\n[done] 安装包：{setup_exe}")
    print(f"[done] 大小：{size:,} 字节（约 {size / 1048576:.2f} MB）")
    print(f"[done] SHA-256：{digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
