# -*- coding: utf-8 -*-
"""生成 轻译 的第三方许可汇总文件 THIRD_PARTY_LICENSES.txt（随 exe 内嵌打包）。

所有版权行与许可证正文均来自上游官方 LICENSE / COPYING / 本地包 dist-info 原文，不手抄改写。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "upstream_raw"
SP = Path(r"C:\Users\Enzo\AppData\Roaming\Python\Python313\site-packages")

SEP = "=" * 78
SUB = "-" * 78


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig").strip() + "\n"


def norm_text(s: str) -> str:
    return "\n".join(line.rstrip() for line in s.strip().splitlines()) + "\n"


def section(title: str, body: str) -> str:
    return f"{SEP}\n{title}\n{SEP}\n\n{body.strip()}\n"


parts: list[str] = []
parts.append(
    "轻译（QingYi）第三方组件与许可证声明\n"
    "THIRD-PARTY NOTICES AND LICENSES FOR QINGYI\n\n"
    "本文件汇总轻译.exe 内嵌/打包及参考的第三方组件的版权声明与许可证全文。\n"
    "在软件「设置 → 关于 → 第三方组件与致谢」中点击「查看完整许可文本」可随时查阅本文件。\n"
    "本软件自身的配置、密钥与翻译历史不包含在本声明内；本声明随程序分发，不收集任何用户信息。\n"
)

# ---------------------------------------------------------------- 索引
parts.append(section("目录 / CONTENTS", "\n".join([
    " 1. SnowAir (Apache License 2.0) — 交互/截图/HDR 方案参考与部分图标字形",
    " 2. xland ScreenCapture (MIT License) — 截图模块上游设计参考",
    " 3. PaddleOCR PP-OCRv6 模型 (Apache License 2.0) — 内嵌离线 OCR 模型与字典",
    " 4. lw.PPOCR.C (MIT License) — 内嵌纯 C 离线 OCR 推理引擎 lw_ppocr_c.dll",
    " 5. PySide6 / Shiboken6 / Qt 6 (LGPL-3.0-only) — 图形界面框架及 Qt 插件、Mesa3D",
    " 6. Python 3.13 运行时 CPython (PSF License Version 2 及历史许可)",
    " 7. OpenSSL 3.5.7 (Apache License 2.0) — SSL/TLS 动态库",
    " 8. Python 标准库捆绑 C/数据组件：Expat、libffi、bzip2、Unicode UCD",
    " 9. Pillow 13.0.0 (MIT-CMU) 及其内置 C 库（libwebp/lcms2/libavif/FreeType 等）",
    "10. comtypes 1.5.1 (MIT License) — 含其生成的 uia_gen COM 包装代码",
    "11. olefile 0.47 (BSD License) — Pillow 依赖",
    "12. PyInstaller 运行时钩子与辅助库（Apache-2.0 / MIT / BSD / PSF-2.0）",
    "13. 通用许可证全文：Apache License 2.0 与 MIT License",
])))

# ---------------------------------------------------------------- 1 SnowAir
parts.append(section(
    "1. SnowAir（轻雪）",
    "项目地址：https://github.com/CM-idea/SnowAir\n"
    "Copyright (c) 2026 CM-idea\n"
    "开源许可：Apache License 2.0（全文见本文件第 13 节 A 部分）\n\n"
    "参考范围：快捷翻译浮层、翻译历史、全局热键、托盘与主题交互；截图框选/窗口高亮/信息条/放大镜/\n"
    "工具栏外观、识别与翻译的扫描动效、原图覆盖翻译、HDR 抓屏色调映射（ScreenCapture.cpp），\n"
    "以及部分界面图标字形（如选择指针图标参考自 SnowAirIcons.ttf）。\n"
    "另：SnowAir 官方 NOTICE 声明其 ScreenCapture 模块源自 xland/ScreenCapture（MIT）。",
))

# ---------------------------------------------------------------- 2 xland
parts.append(section(
    "2. xland ScreenCapture",
    "项目地址：https://github.com/xland/ScreenCapture\n"
    "Copyright (c) xland\n"
    "许可：MIT License（MIT 许可全文见本文件第 13 节 B 部分）",
))

# ---------------------------------------------------------------- 3 PaddleOCR
parts.append(section(
    "3. PaddleOCR / PP-OCRv6 模型（内嵌于本软件）",
    "项目地址：https://github.com/PaddlePaddle/PaddleOCR\n"
    "版权：Copyright (c) PaddlePaddle Authors. All Rights Reserved.（依据上游源文件版权头）\n"
    "开源许可：Apache License 2.0（全文见本文件第 13 节 A 部分）\n"
    "随附文件：components/ocr/models/ 下的 det.lwm、cls.lwm、rec.lwm、ppocr_keys.txt\n"
    "（模型包标识 pack.id：ppocrv6-small-1.3.0）",
))

# ---------------------------------------------------------------- 4 lw.PPOCR.C
parts.append(section(
    "4. lw.PPOCR.C（内嵌离线 OCR 推理引擎 lw_ppocr_c.dll）",
    "项目地址：https://github.com/lxw112190/lw.PPOCR.C\n"
    "以下为上游官方 LICENSE 文件原文：\n\n" + SUB + "\n" + read(RAW / "lwpocr_LICENSE") + SUB,
))

# ---------------------------------------------------------------- 5 Qt / PySide6
gpl3 = read(RAW / "gpl3_full.txt")
lgpl3 = read(RAW / "lgpl3_full.txt")
parts.append(section(
    "5. PySide6 / Shiboken6 / Qt 6（版本 6.12.1）",
    "项目地址：https://www.qt.io/  https://code.qt.io/cgit/pyside/pyside-setup.git/\n"
    "版权：Copyright (C) The Qt Company Ltd. and other contributors.\n"
    "许可说明：PySide6 与 Shiboken6 的许可标识为 LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only，\n"
    "本软件按 GNU Lesser General Public License Version 3（LGPL-3.0，采用 LGPL-3.0 选项）使用与分发。\n"
    "链接方式：Qt6Core.dll、Qt6Gui.dll、Qt6Widgets.dll、Qt6Network.dll、Qt6Svg.dll、Qt 插件 DLL 以及\n"
    "pyside6.abi3.dll、shiboken6.abi3.dll 均以独立动态链接库（DLL）形式随程序提供（运行时加载），\n"
    "未静态链接进主程序。对应版本官方源代码（LGPL-3.0 源码获取途径）：\n"
    "  Qt 6.12.1（qtbase，tag v6.12.1）：https://code.qt.io/cgit/qt/qtbase.git/tag/?h=v6.12.1\n"
    "  PySide6 / Shiboken6 6.12.1（pyside-setup，tag 6.12.1）：https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=6.12.1\n"
    "附带组件：PySide6 自带插件中可能包含 Mesa3D 软件 OpenGL 渲染库（opengl32sw.dll，遵循 MIT License，\n"
    "全文见第 13 节 B 部分）。Qt 内部集成的其它宽松许可第三方小库（如 zlib、libpng 等）遵循各自原有许可，\n"
    "完整清单可参考 Qt 官方仓库：https://code.qt.io/cgit/qt/qtbase.git/tree/LICENSES 。\n\n"
    "LGPL-3.0 说明：GNU LGPL Version 3 由「LGPL-3.0 附加条款」与「GNU GPL Version 3 正文」共同构成。\n"
    "下面依次给出完整的 LGPL-3.0 附加条款全文与 GNU GPL Version 3 全文。\n\n"
    + SUB + "\n[Part 1: GNU LESSER GENERAL PUBLIC LICENSE Version 3]\n" + lgpl3 + SUB
    + "\n[Part 2: GNU GENERAL PUBLIC LICENSE Version 3 (incorporated by LGPL-3.0)]\n" + gpl3 + SUB,
))

# ---------------------------------------------------------------- 6 Python
pylic = read(RAW / "python_LICENSE.txt")
parts.append(section(
    "6. Python 3.13 运行时（CPython 3.13）",
    "项目地址：https://www.python.org/\n"
    "版权行（依官方条款原文）：Copyright (c) 2001-2024 Python Software Foundation; All Rights Reserved\n"
    "以下为 CPython 官方 LICENSE 文件原文（含 Python Software Foundation License Version 2 及历史许可）：\n\n"
    + SUB + "\n" + pylic + SUB,
))

# ---------------------------------------------------------------- 7 OpenSSL
parts.append(section(
    "7. OpenSSL 3.5.7（libssl-3-x64.dll / libcrypto-3-x64.dll）",
    "项目地址：https://www.openssl.org/\n"
    "版权：The OpenSSL Project Authors（https://www.openssl.org/）\n"
    "许可：Apache License 2.0（Apache-2.0 通用全文亦见第 13 节 A 部分）。以下为 OpenSSL 官方 LICENSE.txt：\n\n"
    + SUB + "\n" + read(RAW / "openssl_LICENSE.txt") + SUB,
))

# ---------------------------------------------------------------- 8 stdlib C 组件
ucd_raw = read(RAW / "unicode_LICENSE.txt")
end_marker = "property of their respective owners."
i_end = ucd_raw.find(end_marker)
ucd = (ucd_raw[: i_end + len(end_marker)] if i_end != -1 else ucd_raw) + "\n"

parts.append(section(
    "8.1 Expat（XML 解析，pyexpat.pyd / _elementtree.pyd）",
    "上游：https://libexpat.github.io/\n以下为 Expat 官方 COPYING 原文：\n\n" + read(RAW / "expat_COPYING.txt"),
))
parts.append(section(
    "8.2 libffi（外部函数接口，_ctypes.pyd / libffi-8.dll）",
    "上游：https://sourceware.org/libffi/\n以下为 libffi 官方 LICENSE 原文：\n\n" + read(RAW / "libffi_LICENSE.txt"),
))
parts.append(section(
    "8.3 bzip2 / libbzip2（压缩库，_bz2.pyd）",
    "上游：https://sourceware.org/bzip2/\n以下为 libbzip2 官方 COPYING 原文：\n\n" + read(RAW / "bzip2_LICENSE.txt"),
))
parts.append(section(
    "8.4 Unicode 字符数据库 UCD（unicodedata.pyd）",
    "上游：https://www.unicode.org/\n以下为 UNICODE LICENSE V3 原文：\n\n" + ucd,
))
parts.append(section(
    "8.5 liblzma / XZ Utils（解压库，_lzma.pyd）",
    "说明：CPython 内置的 _lzma 模块链接 XZ Utils 的 liblzma（现代版本核心代码采用 0BSD / 公共领域授权）。\n"
    "XZ Utils 许可证说明文本亦包含在下方第 9 节 Pillow 官方 LICENSE 中的 xz 小节内。",
))

# ---------------------------------------------------------------- 9 Pillow
pillow_lic = read(SP / "pillow-13.0.0.dist-info/licenses/LICENSE")
parts.append(section(
    "9. Pillow 13.0.0 及其捆绑的图像处理 C 库（内嵌于本软件）",
    "项目地址：https://python-pillow.github.io/  https://github.com/python-pillow/Pillow\n"
    "许可证标识：MIT-CMU\n"
    "说明：以下为 Pillow 官方 LICENSE 文件完整原文，其中已包含 Pillow 自身许可以及随 Pillow 二进制\n"
    "一同编译打包的 libwebp、lcms2 (LittleCMS)、libavif、FreeType、libjpeg、libtiff、openjpeg、zlib、\n"
    "xz 等第三方 C 库的版权与许可证全文。\n\n"
    + SUB + "\n" + pillow_lic + SUB,
))

# ---------------------------------------------------------------- 10 comtypes
parts.append(section(
    "10. comtypes 1.5.1（含其自动生成的 uia_gen COM 接口包装代码）",
    "项目地址：https://github.com/enthought/comtypes\n"
    "以下为 comtypes 官方 LICENSE.txt 原文：\n\n" + SUB + "\n" + read(SP / "comtypes-1.5.1.dist-info/licenses/LICENSE.txt") + SUB,
))

# ---------------------------------------------------------------- 11 olefile
parts.append(section(
    "11. olefile 0.47（随 Pillow 引入）",
    "项目地址：https://www.decalage.info/python/olefileio\n"
    "以下为 olefile 官方 LICENSE.txt 原文：\n\n" + SUB + "\n" + read(SP / "olefile-0.47.dist-info/LICENSE.txt") + SUB,
))

# ---------------------------------------------------------------- 12 PyInstaller 及其带入库
pyi_copying = read(SP / "pyinstaller-6.22.3.dist-info/licenses/COPYING.txt")
pyi_intro = pyi_copying[: pyi_copying.find("The PyInstaller.isolated submodule")].strip() if "The PyInstaller.isolated submodule" in pyi_copying else pyi_copying[:2000]

setuptools_lic = read(SP / "setuptools-84.2.1.dist-info/licenses/LICENSE")

# 收集实际打进 PYZ 的 setuptools._vendor 子包对应的 dist-info 许可文件
want_vendor_prefixes = (
    "backports.tarfile-", "jaraco.text-", "jaraco_context-", "jaraco_functools-",
    "more_itertools-", "packaging-", "tomli-", "wheel-",
)
vendor_blocks: list[str] = []
seen_lic_texts: set[str] = set()
vend_root = SP / "setuptools" / "_vendor"
for di in sorted(vend_root.glob("*.dist-info")):
    if not di.name.lower().startswith(tuple(p.lower() for p in want_vendor_prefixes)):
        continue
    lic_files: list[Path] = []
    for pat in ("licenses/*", "licenses/**/*", "LICENSE*", "COPYING*"):
        for f in sorted(di.glob(pat)):
            if f.is_file() and f.suffix.lower() not in (".py", ".json"):
                lic_files.append(f)
    for f in lic_files:
        txt = read(f)
        key = norm_text(txt)
        if key in seen_lic_texts:
            continue
        seen_lic_texts.add(key)
        vendor_blocks.append(f"[{di.name} :: {f.name}]\n{txt.strip()}\n")

packaging_bsd = read(SP / "packaging-26.4.dist-info/licenses/LICENSE.BSD")

parts.append(section(
    "12. PyInstaller 运行时组件与辅助库",
    "12.1 PyInstaller 的许可证与嵌入部分说明\n"
    "项目地址：https://pyinstaller.org/  https://github.com/pyinstaller/pyinstaller\n"
    "说明：PyInstaller 的引导程序（bootloader）按其 Bootloader Exception 嵌入最终 exe（免除组合程序 GPL 限制）。\n"
    "打进本软件的 PyInstaller Runtime Hooks（pyi_rth_*）与运行时辅助模块（_pyi_rth_utils）依据 PyInstaller\n"
    "COPYING.txt 采用 Apache License 2.0（全文见第 13 节 A 部分）。\n"
    "以下为 PyInstaller COPYING.txt 中关于许可与例外条款的原文摘录：\n\n"
    + SUB + "\n" + pyi_intro + "\n" + SUB + "\n\n"

    "12.2 setuptools（MIT License）\n"
    "项目地址：https://github.com/pypa/setuptools\n"
    "版权：setuptools contributors\n以下为 setuptools 官方 LICENSE 原文：\n\n" + setuptools_lic + "\n\n"

    "12.3 setuptools 内随包打入的子集 vendored 依赖（按 exe 内实际包含的包列出许可原文）\n"
    "包含：backports.tarfile、jaraco.text / context / functools、more_itertools、packaging、tomli、wheel。\n\n"
    + "\n".join(vendor_blocks) + "\n"
    "12.4 packaging（独立打包模块，Apache-2.0 OR BSD-2-Clause）\n"
    "项目地址：https://github.com/pypa/packaging\n"
    "本软件选择按 BSD-2-Clause 条款使用，全文如下：\n\n" + packaging_bsd + "\n\n"

    "12.5 typing_extensions（PSF License 2.0）\n"
    "项目地址：https://github.com/python/typing_extensions\n"
    "采用 Python Software Foundation License Version 2（完整全文见本文件第 6 节 Python 官方 LICENSE 中的 PSF 条款）。",
))

# ---------------------------------------------------------------- 13 通用许可证全文
apache2 = read(RAW / "apache2_full.txt")
mit_full = (
    "MIT License\n\n"
    "Permission is hereby granted, free of charge, to any person obtaining a copy\n"
    "of this software and associated documentation files (the \"Software\"), to deal\n"
    "in the Software without restriction, including without limitation the rights\n"
    "to use, copy, modify, merge, publish, distribute, sublicense, and/or sell\n"
    "copies of the Software, and to permit persons to whom the Software is\n"
    "furnished to do so, subject to the following conditions:\n\n"
    "The above copyright notice and this permission notice shall be included in all\n"
    "copies or substantial portions of the Software.\n\n"
    "THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\n"
    "IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\n"
    "FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\n"
    "AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\n"
    "LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\n"
    "OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\n"
    "SOFTWARE.\n"
)
parts.append(section(
    "13. 通用许可证全文",
    "A. Apache License Version 2.0（适用于 SnowAir、PaddleOCR PP-OCRv6 模型、PyInstaller Runtime Hooks 等）\n\n"
    + apache2 + "\n" + SUB + "\n\n"
    "B. MIT License 标准全文（适用于 xland ScreenCapture、Mesa3D 等）\n\n" + mit_full,
))

full_text = "\n\n".join(parts) + "\n"
out_file = ROOT / "THIRD_PARTY_LICENSES.txt"
out_file.write_text(full_text, encoding="utf-8")
print(f"Generated {out_file} ({len(full_text)} chars, {out_file.stat().st_size} bytes)")
