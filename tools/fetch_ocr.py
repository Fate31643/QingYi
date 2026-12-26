# -*- coding: utf-8 -*-
"""下载并放置轻译所需的离线 OCR 组件（lw.PPOCR.C 运行库 + PP-OCRv6 Small 模型）到 components/ocr。

组件不随源码仓库分发（.gitignore 已忽略）。文件取自上游官方 Release v1.3.0：
  - lw.PPOCR.C-1.3.0-windows-x64-msvc.zip      -> runtime/（lw_ppocr_c.dll 与 MSVC 运行库 DLL）
  - lw.PPOCR.C-1.3.0-ppocrv6-small-runtime.zip -> models/（det/cls/rec.lwm 与字典 ppocr_keys.txt）

用法：
  python tools/fetch_ocr.py                        # 自动从 GitHub Releases 下载（约 49 MB）
  python tools/fetch_ocr.py --zip-dir D:\\dl        # 使用本地已下载的两个 zip，跳过联网
  python tools/fetch_ocr.py --out D:\\target\\ocr   # 指定输出目录（默认 <仓库根>/components/ocr）
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

VERSION = "1.3.0"
BASE_URL = f"https://github.com/lxw112190/lw.PPOCR.C/releases/download/v{VERSION}"
MSVC_ZIP = f"lw.PPOCR.C-{VERSION}-windows-x64-msvc.zip"
MODEL_ZIP = f"lw.PPOCR.C-{VERSION}-ppocrv6-small-runtime.zip"

# 与 src/offline_engine.py 的 _REQUIRED_REL 保持一致
REQUIRED_REL = (
    "runtime/lw_ppocr_c.dll",
    "models/det.lwm",
    "models/cls.lwm",
    "models/rec.lwm",
    "models/ppocr_keys.txt",
)

RUNTIME_FILES = {
    "lw_ppocr_c.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll",
    "msvcp140_codecvt_ids.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
}
MODEL_FILES = {"det.lwm", "cls.lwm", "rec.lwm", "ppocr_keys.txt"}


def download(url: str, dest: Path) -> Path:
    print(f"下载：{url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "QingYi-OCR-Fetcher"})
    with urllib.request.urlopen(req, timeout=180) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
    return dest


def extract_into(zip_path: Path, wanted: set[str], subdir: str, dest_dir: Path) -> list[str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    found: set[str] = set()
    base_root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            base = name.rsplit("/", 1)[-1]
            if base in wanted and f"/{subdir}/" in f"/{name}" and base not in found:
                target = (dest_dir / base).resolve()
                if target.parent != base_root:
                    raise RuntimeError(f"非法压缩包路径：{name}")
                target.write_bytes(zf.read(info))
                found.add(base)
    missing = wanted - found
    if missing:
        raise RuntimeError(f"{zip_path.name} 中缺少预期文件：{sorted(missing)}")
    return sorted(found)


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="下载轻译离线 OCR 组件到 components/ocr")
    ap.add_argument("--zip-dir", type=Path, help="本地已下载两个 zip 的目录（跳过下载）")
    ap.add_argument("--out", type=Path, default=root / "components" / "ocr", help="输出目录，默认 <仓库>/components/ocr")
    args = ap.parse_args()
    out: Path = args.out.resolve()

    with tempfile.TemporaryDirectory(prefix="qy_ocr_") as tmp:
        tmp_path = Path(tmp)
        if args.zip_dir:
            src = args.zip_dir.resolve()
            msvc_zip = src / MSVC_ZIP
            model_zip = src / MODEL_ZIP
            for p in (msvc_zip, model_zip):
                if not p.is_file():
                    print(f"找不到文件：{p}", file=sys.stderr)
                    return 2
        else:
            msvc_zip = download(f"{BASE_URL}/{MSVC_ZIP}", tmp_path / MSVC_ZIP)
            model_zip = download(f"{BASE_URL}/{MODEL_ZIP}", tmp_path / MODEL_ZIP)

        rt_files = extract_into(msvc_zip, RUNTIME_FILES, "bin", out / "runtime")
        md_files = extract_into(model_zip, MODEL_FILES, "ppocrv6-small", out / "models")

    # 版本标记文件（备查用；程序仅校验 REQUIRED_REL 中的 5 个文件）
    (out / "models" / "pack.id").write_text(f"ppocrv6-small-{VERSION}", encoding="utf-8")
    (out / "runtime" / "runtime.id").write_text(f"{VERSION}", encoding="utf-8")

    missing = [rel for rel in REQUIRED_REL if not (out / rel).is_file() or (out / rel).stat().st_size == 0]
    if missing:
        print(f"校验失败，缺少：{missing}", file=sys.stderr)
        return 1
    print(f"\n完成：离线 OCR 组件已就绪 -> {out}")
    print(f"  runtime/ 共 {len(rt_files)} 个 DLL，models/ 共 {len(md_files)} 个模型/字典文件")
    for rel in REQUIRED_REL:
        h = hashlib.sha256((out / rel).read_bytes()).hexdigest()[:16]
        print(f"  {rel}  sha256[:16]={h}")
    print("现在可执行 build.ps1 打包，或运行 python src/main.py 从源码启动。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
