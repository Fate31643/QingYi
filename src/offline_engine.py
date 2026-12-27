"""本地离线 OCR：PP-OCRv6 文字识别（ctypes 调用）。"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import POINTER, Structure
from ctypes import c_char, c_char_p, c_float, c_int32, c_uint32, c_uint64, c_void_p
from pathlib import Path

from winutil import bundled_path, exe_dir

# ================================================================ PP-OCRv6
# 查找顺序：1) exe 同级 components/ocr（外置完整目录优先，兼容开发/绿色包）
#           2) 插件固定目录 %AppData%\轻译\plugin（已释放好的）
#           3) 从打进 exe 的内嵌 components/ocr 自动释放到 %AppData%\轻译\plugin
_OCR_DIR: Path | None = None
_OCR_RT: Path | None = None
_OCR_MD: Path | None = None
_OCR_RESOLVE_LOCK = threading.Lock()

_REQUIRED_REL = (
    "runtime/lw_ppocr_c.dll",
    "models/det.lwm",
    "models/cls.lwm",
    "models/rec.lwm",
    "models/ppocr_keys.txt",
)


def _files_ok(d: Path) -> bool:
    try:
        return all((d / rel).is_file() and (d / rel).stat().st_size > 0 for rel in _REQUIRED_REL)
    except Exception:
        return False


def _resolve_ocr_dir(force: bool = False) -> Path:
    global _OCR_DIR, _OCR_RT, _OCR_MD
    import shutil
    import config as _cfg
    from runlog import error as runlog_error, log as runlog

    with _OCR_RESOLVE_LOCK:
        if _OCR_DIR is not None and not force and _files_ok(_OCR_DIR):
            return _OCR_DIR

        external = exe_dir() / "components" / "ocr"
        fixed = _cfg.PLUGIN_DIR
        chosen = None
        if _files_ok(external):
            chosen = external
        elif _files_ok(fixed):
            chosen = fixed
        else:
            bundled = bundled_path("components/ocr")
            if _files_ok(bundled) and bundled.resolve() != fixed.resolve():
                try:
                    (fixed / "models").mkdir(parents=True, exist_ok=True)
                    (fixed / "runtime").mkdir(parents=True, exist_ok=True)
                    shutil.copytree(str(bundled / "models"), str(fixed / "models"), dirs_exist_ok=True)
                    shutil.copytree(str(bundled / "runtime"), str(fixed / "runtime"), dirs_exist_ok=True)
                    runlog(f"离线 OCR 组件已从程序内嵌包释放到 {fixed}")
                    if _files_ok(fixed):
                        chosen = fixed
                except Exception as e:
                    runlog_error(f"释放内嵌 OCR 组件失败 ({bundled} -> {fixed})", e)

        _OCR_DIR = chosen if chosen is not None else fixed
        _OCR_RT = _OCR_DIR / "runtime"
        _OCR_MD = _OCR_DIR / "models"
        return _OCR_DIR


class _Err(Structure):
    _fields_ = [("struct_size", c_uint32), ("code", c_int32), ("message", c_char * 256)]


class _Det(Structure):
    _fields_ = [
        ("struct_size", c_uint32), ("limit_side_length", c_uint32), ("max_candidates", c_uint32),
        ("use_dilation", c_uint32), ("bitmap_threshold", c_float), ("box_threshold", c_float),
        ("unclip_ratio", c_float), ("reserved", c_uint32), ("max_model_file_size", c_uint64),
        ("max_workspace_size", c_uint64), ("max_tensor_size", c_uint64), ("max_image_pixels", c_uint64),
    ]


class _Cls(Structure):
    _fields_ = [
        ("struct_size", c_uint32), ("reserved", c_uint32), ("max_model_file_size", c_uint64),
        ("max_workspace_size", c_uint64), ("max_tensor_size", c_uint64), ("max_image_pixels", c_uint64),
    ]


class _Rec(Structure):
    _fields_ = [
        ("struct_size", c_uint32), ("target_width", c_uint32), ("reserved0", c_uint32),
        ("reserved1", c_uint32), ("max_model_file_size", c_uint64), ("max_workspace_size", c_uint64),
        ("max_tensor_size", c_uint64), ("max_image_pixels", c_uint64),
    ]


class _Opt(Structure):
    _fields_ = [
        ("struct_size", c_uint32), ("use_direction_classification", c_uint32),
        ("classifier_threshold", c_float), ("worker_count", c_uint32), ("max_crop_pixels", c_uint64),
        ("detector", _Det), ("classifier", _Cls), ("recognizer", _Rec),
    ]


class _Info(Structure):
    _fields_ = [
        ("struct_size", c_uint32), ("use_direction_classification", c_uint32),
        ("max_line_capacity", c_uint32), ("worker_count", c_uint32), ("max_text_capacity", c_uint64),
        ("max_text_capacity_per_line", c_uint64), ("max_crop_pixels", c_uint64),
    ]


class _Box(Structure):
    _fields_ = [
        ("x1", c_float), ("y1", c_float), ("x2", c_float), ("y2", c_float),
        ("x3", c_float), ("y3", c_float), ("x4", c_float), ("y4", c_float),
        ("score", c_float), ("reserved", c_uint32),
    ]


class _Line(Structure):
    _fields_ = [
        ("box", _Box), ("recognition_score", c_float), ("classification_score", c_float),
        ("classification_label", c_uint32), ("applied_rotation_degrees", c_uint32),
        ("emitted_count", c_uint32), ("reserved", c_uint32), ("text_offset", c_uint64),
        ("text_length", c_uint64),
    ]


class _Res(Structure):
    _fields_ = [
        ("struct_size", c_uint32), ("line_count", c_uint32), ("required_line_capacity", c_uint32),
        ("detected_count", c_uint32), ("detector_resized_width", c_uint32),
        ("detector_resized_height", c_uint32), ("reserved0", c_uint32), ("reserved1", c_uint32),
        ("required_text_capacity", c_uint64),
    ]


class _OcrEngine:
    IDLE_UNLOAD_S = 120.0  # 空闲多少秒后释放引擎（首次识别约 0.25 秒，可承受）

    def __init__(self):
        self.lock = threading.RLock()
        self.dll = None
        self.handle = None
        self.lines = None
        self.textbuf = None
        self.loaded = False
        self.poisoned = False
        self.cap_lines = 0
        self.cap_text = 0
        self._dll_dir = None
        self._last_use = 0.0
        self._idle_timer = None
        self._timer_lock = threading.Lock()

    def available(self) -> bool:
        rt, md = _resolve_ocr_dir() / "runtime", _resolve_ocr_dir() / "models"
        need = [
            rt / "lw_ppocr_c.dll",
            md / "det.lwm", md / "cls.lwm", md / "rec.lwm", md / "ppocr_keys.txt",
        ]
        return all(p.is_file() for p in need)

    def _ensure(self) -> None:
        if self.loaded:
            return
        if self.poisoned:
            raise RuntimeError("OCR 引擎此前异常，已停用；重启软件后恢复")
        ocr_dir = _resolve_ocr_dir()
        if not self.available():
            ocr_dir = _resolve_ocr_dir(force=True)
        ocr_rt = ocr_dir / "runtime"
        ocr_md = ocr_dir / "models"
        if not self.available():
            raise RuntimeError(f"离线 OCR 组件不可用（内嵌释放失败或文件缺失：{ocr_dir}）")
        try:
            self._dll_dir = os.add_dll_directory(str(ocr_rt))
        except Exception:
            self._dll_dir = None
        dll = ctypes.CDLL(str(ocr_rt / "lw_ppocr_c.dll"))
        dll.lw_ocr_options_init.argtypes = [POINTER(_Opt)]
        dll.lw_ocr_info_init.argtypes = [POINTER(_Info)]
        dll.lw_ocr_result_init.argtypes = [POINTER(_Res)]
        dll.lw_error_init.argtypes = [POINTER(_Err)]
        dll.lw_ocr_create.argtypes = [c_char_p, c_char_p, c_char_p, c_char_p, POINTER(_Opt), POINTER(c_void_p), POINTER(_Err)]
        dll.lw_ocr_create.restype = c_int32
        dll.lw_ocr_get_info.argtypes = [c_void_p, POINTER(_Info)]
        dll.lw_ocr_get_info.restype = c_int32
        dll.lw_ocr_run_bgr_u8.argtypes = [
            c_void_p, c_void_p, c_uint64, c_uint32, c_uint32, c_uint32,
            POINTER(_Line), c_uint32, c_char_p, c_uint64, POINTER(_Res), POINTER(_Err),
        ]
        dll.lw_ocr_run_bgr_u8.restype = c_int32
        dll.lw_ocr_free.argtypes = [c_void_p]
        opt = _Opt()
        dll.lw_ocr_options_init(ctypes.byref(opt))
        opt.classifier_threshold = 0.7
        opt.recognizer.target_width = 3200
        err = _Err()
        dll.lw_error_init(ctypes.byref(err))
        handle = c_void_p()
        st = dll.lw_ocr_create(
            str(ocr_md / "det.lwm").encode("utf-8"),
            str(ocr_md / "cls.lwm").encode("utf-8"),
            str(ocr_md / "rec.lwm").encode("utf-8"),
            str(ocr_md / "ppocr_keys.txt").encode("utf-8"),
            ctypes.byref(opt), ctypes.byref(handle), ctypes.byref(err),
        )
        if st != 0 or not handle.value:
            msg = bytes(err.message).split(b"\0", 1)[0].decode("utf-8", "replace")
            raise RuntimeError(f"OCR 引擎初始化失败（{st}）{('：' + msg) if msg else ''}")
        info = _Info()
        dll.lw_ocr_info_init(ctypes.byref(info))
        if dll.lw_ocr_get_info(handle, ctypes.byref(info)) != 0:
            dll.lw_ocr_free(handle)
            raise RuntimeError("OCR 引擎信息读取失败")
        cap_lines = max(16, min(int(info.max_line_capacity), 8192))
        cap_text = max(1024, min(int(info.max_text_capacity), 16 * 1024 * 1024))
        self.dll = dll
        self.handle = handle
        self.lines = (_Line * cap_lines)()
        self.textbuf = ctypes.create_string_buffer(cap_text)
        self.cap_lines = cap_lines
        self.cap_text = cap_text
        self.loaded = True
        self._last_use = time.monotonic()

    # ------------------------------------------------------------ 空闲释放
    def _release_locked(self) -> bool:
        """调用方已持 self.lock：释放引擎句柄与预分配缓冲（约 700MB）。"""
        handle, dll = self.handle, self.dll
        self.handle = None
        self.dll = None
        self.lines = None
        self.textbuf = None
        self.cap_lines = 0
        self.cap_text = 0
        self.loaded = False
        released = False
        if handle is not None and dll is not None:
            try:
                dll.lw_ocr_free(handle)
                released = True
            except Exception:
                pass
        return released

    def unload(self, reason: str = "") -> bool:
        """立即释放引擎内存；下次识别会自动重新加载。"""
        with self._timer_lock:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
        with self.lock:
            was_loaded = self.loaded or self.handle is not None
            self._release_locked()
        if was_loaded and reason:
            try:
                from runlog import log as runlog
                runlog(f"离线 OCR 引擎已释放内存（{reason}）")
            except Exception:
                pass
        return was_loaded

    def _schedule_idle_unload(self) -> None:
        """每次识别成功后重置空闲计时。"""
        with self._timer_lock:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
            t = threading.Timer(self.IDLE_UNLOAD_S, self._on_idle_timeout)
            t.daemon = True
            self._idle_timer = t
            t.start()

    def _on_idle_timeout(self) -> None:
        with self._timer_lock:
            self._idle_timer = None
        with self.lock:
            if not self.loaded and self.handle is None:
                return
            idle = time.monotonic() - self._last_use
            if idle < self.IDLE_UNLOAD_S - 1.0:
                # 期间又有识别，重新排程
                self._schedule_idle_unload()
                return
            self._release_locked()
        try:
            from runlog import log as runlog
            runlog(f"离线 OCR 引擎空闲 {self.IDLE_UNLOAD_S:.0f} 秒，已释放内存")
        except Exception:
            pass

    def recognize(self, pil_image) -> list[dict]:
        """返回识别行列表：[{text, score, x, y, w, h}]，按阅读顺序排序。"""
        with self.lock:
            self._ensure()
            self._last_use = time.monotonic()
            try:
                return self._recognize_locked(pil_image)
            finally:
                self._last_use = time.monotonic()
                self._schedule_idle_unload()

    def _recognize_locked(self, pil_image) -> list[dict]:
        """调用方已持 self.lock：执行一次识别。"""
        from PIL import Image
        img = pil_image.convert("RGB")
        w, h = img.size
        if w <= 0 or h <= 0:
            return []
        # 小图放大、超大图缩小
        scale = 1.0
        mx = max(w, h)
        if mx < 900:
            scale = min(2.0, 1400.0 / mx)
        elif mx > 3600:
            scale = 3600.0 / mx
        if abs(scale - 1.0) > 0.01:
            nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
            img = img.resize((nw, nh), Image.Resampling.LANCZOS)
            w, h = nw, nh
        if w * h > 64 * 1024 * 1024:
            raise RuntimeError("图片尺寸过大，无法识别")
        rgb = img.tobytes()
        bgr = bytearray(len(rgb))
        bgr[0::3] = rgb[2::3]
        bgr[1::3] = rgb[1::3]
        bgr[2::3] = rgb[0::3]
        buf = (c_char * len(bgr)).from_buffer(bgr)
        res = _Res()
        self.dll.lw_ocr_result_init(ctypes.byref(res))
        err = _Err()
        self.dll.lw_error_init(ctypes.byref(err))
        st = self.dll.lw_ocr_run_bgr_u8(
            self.handle, buf, len(bgr), w, h, w * 3,
            self.lines, self.cap_lines, self.textbuf, self.cap_text,
            ctypes.byref(res), ctypes.byref(err),
        )
        if st != 0:
            msg = bytes(err.message).split(b"\0", 1)[0].decode("utf-8", "replace")
            raise RuntimeError(f"OCR 识别失败（{st}）{('：' + msg) if msg else ''}")
        raw = self.textbuf.raw
        out: list[dict] = []
        n = min(int(res.line_count), self.cap_lines)
        for i in range(n):
            ln = self.lines[i]
            if ln.text_offset >= len(raw):
                continue
            s = raw[ln.text_offset:ln.text_offset + ln.text_length].decode("utf-8", "replace").strip()
            if not s:
                continue
            xs = [ln.box.x1, ln.box.x2, ln.box.x3, ln.box.x4]
            ys = [ln.box.y1, ln.box.y2, ln.box.y3, ln.box.y4]
            x0, x1 = min(xs) / scale, max(xs) / scale
            y0, y1 = min(ys) / scale, max(ys) / scale
            out.append({
                "text": s, "score": float(ln.recognition_score),
                "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
            })
        return _order_lines(out)


def _order_lines(lines: list[dict]) -> list[dict]:
    if not lines:
        return []
    avg_h = sum(max(1.0, l["h"]) for l in lines) / len(lines)
    tol = max(8.0, avg_h * 0.55)
    by_y = sorted(lines, key=lambda l: l["y"] + l["h"] / 2)
    rows: list[list[dict]] = []
    row_centers: list[float] = []
    for l in by_y:
        cy = l["y"] + l["h"] / 2
        if rows and abs(cy - row_centers[-1]) <= tol:
            rows[-1].append(l)
            row_centers[-1] = sum(x["y"] + x["h"] / 2 for x in rows[-1]) / len(rows[-1])
        else:
            rows.append([l])
            row_centers.append(cy)
    ordered: list[dict] = []
    for row in rows:
        row.sort(key=lambda l: l["x"])
        ordered.extend(row)
    return ordered


def lines_to_text(lines: list[dict]) -> str:
    """把已排序的识别行拼成文本：同一行内相邻片段按中英文决定是否补空格，换行保留。"""
    if not lines:
        return ""
    avg_h = sum(max(1.0, l["h"]) for l in lines) / len(lines)
    tol = max(8.0, avg_h * 0.55)
    rows: list[list[dict]] = []
    centers: list[float] = []
    for l in lines:
        cy = l["y"] + l["h"] / 2
        if rows and abs(cy - centers[-1]) <= tol:
            rows[-1].append(l)
            centers[-1] = sum(x["y"] + x["h"] / 2 for x in rows[-1]) / len(rows[-1])
        else:
            rows.append([l])
            centers.append(cy)
    out_rows = []
    for row in rows:
        row.sort(key=lambda l: l["x"])
        line = ""
        prev = None
        for l in row:
            t = l["text"]
            if prev is not None:
                gap = l["x"] - (prev["x"] + prev["w"])
                a, b = line[-1:] or "", t[:1]
                cjk = _is_cjk(a) or _is_cjk(b)
                if gap > max(2.0, avg_h * 0.25) and not (cjk and not a.isascii() and not b.isascii()):
                    line += " "
            line += t
            prev = l
        out_rows.append(line)
    return "\n".join(out_rows)


def _is_cjk(ch: str) -> bool:
    if not ch:
        return False
    o = ord(ch)
    return 0x2E80 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF or 0x3000 <= o <= 0x303F


_ocr_engine = _OcrEngine()


def ocr_available() -> bool:
    return _ocr_engine.available()


def ocr_image(pil_image) -> list[dict]:
    return _ocr_engine.recognize(pil_image)
