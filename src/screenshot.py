"""截图：原生分辨率框选 / 标注编辑 / 贴图 / OCR 与翻译结果窗口。"""
from __future__ import annotations

import copy
import ctypes
import math
import re
import threading
import time
import traceback
from ctypes import wintypes
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageGrab
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QImage, QKeyEvent,
    QBrush, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QPushButton, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

import offline_engine
import providers
from config import CONFIG
from screen_capture import grab_screens, release_sessions
from theme import RoundMenu, current_palette, icon

ACCENT = "#34C759"                 # SnowAir 选区 / 工具栏强调色
ACCENT_RGB = (52, 199, 89)
DIM_RGBA = (0, 0, 0, 117)          # SnowAir 遮罩：白底压到约 54%
TOOLBAR_BG = QColor(30, 30, 31)
COLORS = ["#FF3B30", "#FF9500", "#FFCC00", "#34C759", "#0A84FF", "#AF52DE", "#FFFFFF", "#111111"]
WIDTHS = [2, 4, 6]
WIDTH_LABELS = ["细", "中", "粗"]
TOOLS = ("rect", "ellipse", "arrow", "line", "pen", "text", "number", "mosaic", "blur", "eraser")
EFFECTS = ("mosaic", "blur")

# SnowAir 选区信息条 / 放大镜 / 动画常量（逻辑像素与毫秒）
INFO_H = 36
INFO_RADIUS = 10
INFO_PADX = 12
INFO_ICON = 24
INFO_FONT = 14
INFO_BG = QColor(30, 30, 31, 191)
SCAN_SWEEP_S = 0.30          # 等待识别：扫描线一轮 300ms
SCAN_LOOP_S = 0.66           # 翻译等待：逐行扫框循环一轮 660ms
REVEAL_S = 0.46              # 结果落地：逐行扫框 + 淡入 460ms


def _enum_visible_windows() -> list[QRect]:
    """按 z-order（上→下）枚举可见顶层窗口矩形（物理像素，虚拟屏坐标）。用于悬停高亮。"""
    res: list[QRect] = []
    try:
        u = ctypes.windll.user32
        dwm = ctypes.windll.dwmapi
        k32 = ctypes.windll.kernel32
    except Exception:
        return res
    mypid = int(k32.GetCurrentProcessId())
    skip = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
            "Windows.UI.Core.CoreWindow", "ForegroundStaging", "MultitaskingViewFrame",
            "ApplicationManager_DesktopShellWindow"}
    try:
        cb_t = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    except Exception:
        return res

    def _cb(h, _l):
        try:
            if not u.IsWindowVisible(h) or u.IsIconic(h):
                return True
            pid = wintypes.DWORD(0)
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value == mypid:
                return True
            ex = ctypes.c_long(u.GetWindowLongW(h, -20)).value
            if ex & 0x00000080:      # WS_EX_TOOLWINDOW
                return True
            cls = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(h, cls, 128)
            if cls.value in skip:
                return True
            clk = wintypes.DWORD(0)
            try:
                dwm.DwmGetWindowAttribute(h, 14, ctypes.byref(clk), ctypes.sizeof(clk))
            except Exception:
                pass
            if clk.value:
                return True
            r = wintypes.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            if r.right - r.left < 24 or r.bottom - r.top < 24:
                return True
            res.append(QRect(r.left, r.top, r.right - r.left, r.bottom - r.top))
        except Exception:
            pass
        return True

    try:
        cb = cb_t(_cb)
        u.EnumWindows(cb, 0)
    except Exception:
        pass
    return res


def _luma(c: QColor) -> float:
    return 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()


def _pil_to_qimage(img: Image.Image) -> QImage:
    rgb = img.convert("RGB")
    q = QImage(rgb.tobytes(), rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return q.copy().convertToFormat(QImage.Format.Format_RGB32)


def _font_for(sh: dict) -> QFont:
    f = QFont("Microsoft YaHei")
    f.setPixelSize(max(8, int(sh.get("size", 22))))
    return f


def _shape_bounds(sh: dict) -> QRectF:
    k = sh["kind"]
    if k in ("rect", "ellipse", "mosaic", "blur"):
        return QRectF(sh["rect"])
    if k in ("arrow", "line"):
        r = QRectF(sh["p1"], sh["p2"]).normalized()
        m = max(8, sh.get("width", 3) * 3)
        return r.adjusted(-m, -m, m, m)
    if k == "pen":
        pts = sh.get("pts") or []
        if not pts:
            return QRectF()
        xs = [p.x() for p in pts]
        ys = [p.y() for p in pts]
        m = max(6, sh.get("width", 3))
        return QRectF(min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m, max(ys) - min(ys) + 2 * m)
    if k == "text":
        fm = QFontMetricsF(_font_for(sh))
        p = sh["pos"]
        return QRectF(p.x(), p.y(), max(10, fm.horizontalAdvance(sh.get("text", ""))), fm.height())
    if k == "number":
        r = sh.get("r", 15)
        p = sh["pos"]
        return QRectF(p.x() - r, p.y() - r, r * 2, r * 2)
    return QRectF()


def _draw_shape(p: QPainter, sh: dict) -> None:
    k = sh["kind"]
    color = QColor(sh["color"])
    w = float(sh.get("width", 3))
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if k in ("rect", "ellipse"):
        r = QRectF(sh["rect"]).normalized()
        pen = QPen(color, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if sh.get("fill"):
            fc = QColor(color)
            fc.setAlpha(70)
            p.setBrush(fc)
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
        if k == "rect":
            p.drawRect(r)
        else:
            p.drawEllipse(r)
    elif k in ("arrow", "line"):
        p1 = sh["p1"]
        p2 = sh["p2"]
        p.setPen(QPen(color, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if k == "line":
            p.drawLine(p1, p2)
        else:
            dx = p2.x() - p1.x()
            dy = p2.y() - p1.y()
            length = (dx * dx + dy * dy) ** 0.5
            if length < 1:
                return
            head = max(12.0, w * 4.2)
            head = min(head, length * 0.75)
            ux, uy = dx / length, dy / length
            bx, by = p2.x() - ux * head, p2.y() - uy * head
            p.drawLine(p1, QPointF(bx + ux * head * 0.25, by + uy * head * 0.25))
            nx, ny = -uy, ux
            wing = head * 0.46
            poly = QPolygonF([
                p2,
                QPointF(bx + nx * wing, by + ny * wing),
                QPointF(bx - nx * wing, by - ny * wing),
            ])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPolygon(poly)
    elif k == "pen":
        pts = sh.get("pts") or []
        if not pts:
            return
        pen = QPen(color, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if len(pts) == 1:
            p.setBrush(color)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(pts[0], w / 2, w / 2)
            return
        path = QPainterPath(pts[0])
        for i in range(1, len(pts)):
            path.lineTo(pts[i])
        p.drawPath(path)
    elif k == "text":
        f = _font_for(sh)
        p.setFont(f)
        p.setPen(color)
        p.drawText(QRectF(sh["pos"].x(), sh["pos"].y(), 8000, 2000),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), sh.get("text", ""))
    elif k == "number":
        c = sh["pos"]
        r = float(sh.get("r", 15))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(c, r, r)
        f = QFont("Microsoft YaHei")
        f.setPixelSize(max(10, int(r * 1.28)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF") if _luma(color) < 175 else QColor("#111111"))
        p.drawText(QRectF(c.x() - r, c.y() - r, r * 2, r * 2), Qt.AlignmentFlag.AlignCenter, str(sh.get("n", 1)))



def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff" for ch in (text or ""))


def _is_cjk_text(s: str) -> bool:
    return bool(s) and _has_cjk(s[:1])


def _wrap_text(text: str, fm: QFontMetricsF, max_w: float) -> list[str]:
    """按像素宽度折行：CJK 逐字可断，拉丁按词，保留显式换行。"""
    out: list[str] = []
    max_w = max(8.0, float(max_w))
    for raw in (text or "").split("\n"):
        raw = raw.strip()
        if not raw:
            continue
        tokens = re.findall(r"[A-Za-z0-9_@#&+\-/%.,:;!?'\"()\[\]{}]+|\s+|.", raw)
        line = ""
        for tok in tokens:
            if tok.isspace():
                if line and not line.endswith(" ") and fm.horizontalAdvance(line + " ") <= max_w:
                    line += " "
                continue
            cand = line + tok
            if fm.horizontalAdvance(cand) <= max_w:
                line = cand
                continue
            if line:
                out.append(line.rstrip())
                line = ""
            if fm.horizontalAdvance(tok) <= max_w:
                line = tok
            else:
                part = ""
                for ch in tok:
                    if part and fm.horizontalAdvance(part + ch) > max_w:
                        out.append(part)
                        part = ch
                    else:
                        part += ch
                line = part
        if line.strip():
            out.append(line.rstrip())
    return out or [text or ""]


def _sample_region_bg(img: Image.Image, x0: float, y0: float, x1: float, y1: float) -> tuple[int, int, int]:
    """取文本框外圈像素的中位色当覆盖底色；外圈不可用时退回框内中位数（参考轻雪）。"""
    W, H = img.size
    ix0 = max(0, int(round(x0)))
    iy0 = max(0, int(round(y0)))
    ix1 = min(W, max(ix0 + 1, int(round(x1))))
    iy1 = min(H, max(iy0 + 1, int(round(y1))))
    bw, bh = max(1, ix1 - ix0), max(1, iy1 - iy0)
    pad = max(2, int(round(min(bw, bh) * 0.22)))
    rx0, ry0 = max(0, ix0 - pad), max(0, iy0 - pad)
    rx1, ry1 = min(W, ix1 + pad), min(H, iy1 + pad)
    px = img.load()

    def grid(xa: int, ya: int, xb: int, yb: int, skip_box: bool):
        rs: list[int] = []
        gs: list[int] = []
        bs: list[int] = []
        sx = max(1, (xb - xa) // 56)
        sy = max(1, (yb - ya) // 26)
        for y in range(ya, yb, sy):
            for x in range(xa, xb, sx):
                if skip_box and ix0 <= x < ix1 and iy0 <= y < iy1:
                    continue
                r, g, b = px[x, y][:3]
                rs.append(r)
                gs.append(g)
                bs.append(b)
        return rs, gs, bs

    rs, gs, bs = grid(rx0, ry0, rx1, ry1, True)
    if len(rs) < 6:
        rs, gs, bs = grid(ix0, iy0, ix1, iy1, False)
    if not rs:
        return (255, 255, 255)
    return (sorted(rs)[len(rs) // 2], sorted(gs)[len(gs) // 2], sorted(bs)[len(bs) // 2])


# ---------------------------------------------------------------- 标注工具栏（仿 SnowAir）
SHOT_BG = "#1E1E1F"
SHOT_HOVER = "#333333"
SHOT_ICON = "#E0E0E5"
SHOT_ICON_DIM = "#7D7D82"
SHOT_ACCENT = "#34C759"
SHOT_RED = "#FF453A"
BAR_H = 42

BTN_QSS = (
    "QToolButton{border:none;border-radius:8px;background:transparent;padding:0;}"
    f"QToolButton:hover{{background:{SHOT_HOVER};}}"
    "QToolButton:pressed{background:#3E3E41;}"
)


class _DragHandle(QWidget):
    """工具栏左端的拖动手柄（3×2 圆点），按住可拖动整条工具栏。"""

    def __init__(self, toolbar: "ShotToolbar"):
        super().__init__(toolbar)
        self.tb = toolbar
        self.setFixedSize(24, BAR_H)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setToolTip("拖动工具栏")
        self._off: QPoint | None = None

    def paintEvent(self, e):
        pa = QPainter(self)
        pa.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pa.setPen(Qt.PenStyle.NoPen)
        pa.setBrush(QColor(224, 224, 229, 125))
        cx, cy = self.width() / 2.0, self.height() / 2.0
        for col in (-1, 1):
            for row in (-1, 0, 1):
                pa.drawEllipse(QPointF(cx + col * 4.6, cy + row * 5.4), 1.7, 1.7)
        pa.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._off = e.globalPosition().toPoint() - self.tb.pos()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._off is None:
            return
        par = self.tb.parentWidget()
        pos = e.globalPosition().toPoint() - self._off
        if par is not None:
            pos.setX(min(max(pos.x(), 4), max(4, par.width() - self.tb.width() - 4)))
            pos.setY(min(max(pos.y(), 4), max(4, par.height() - self.tb.height() - 4)))
        self.tb.move(pos)
        self.tb.sig_moved.emit()

    def mouseReleaseEvent(self, e):
        self._off = None


class ShotProps(QWidget):
    """绘图属性浮条：颜色 / 粗细 / 填充。仅在选中绘图工具时显示。"""

    sig_color = Signal(str)
    sig_width = Signal(int)
    sig_fill = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFixedHeight(36)
        self.color_btns: dict[str, QToolButton] = {}
        self.width_btns: dict[int, QToolButton] = {}
        self.fill_btn: QToolButton | None = None
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 4, 10, 4)
        root.setSpacing(4)
        for c in COLORS:
            b = QToolButton(self)
            b.setFixedSize(20, 20)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip("颜色")
            b.setStyleSheet(
                f"QToolButton{{border:2px solid rgba(255,255,255,0);border-radius:10px;background:{c};}}"
                "QToolButton:hover{border-color:rgba(255,255,255,150);}"
                "QToolButton:checked{border-color:#FFFFFF;}"
            )
            b.clicked.connect(lambda checked=False, col=c: self._pick_color(col))
            self.color_btns[c] = b
            root.addWidget(b)
        root.addSpacing(2)
        root.addWidget(self._sep())
        root.addSpacing(2)
        for wv, lbl in zip(WIDTHS, WIDTH_LABELS):
            b = QToolButton(self)
            b.setText(lbl)
            b.setFixedSize(30, 24)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"线条 / 字号：{lbl}")
            b.setStyleSheet(
                "QToolButton{border:none;border-radius:6px;background:rgba(255,255,255,18);"
                f"color:{SHOT_ICON};font-size:12px;}}"
                f"QToolButton:hover{{background:{SHOT_HOVER};}}"
                f"QToolButton:checked{{background:{SHOT_ACCENT};color:#0B1A0F;font-weight:600;}}"
            )
            b.clicked.connect(lambda checked=False, v=wv: self._pick_width(v))
            self.width_btns[wv] = b
            root.addWidget(b)
        root.addSpacing(2)
        root.addWidget(self._sep())
        root.addSpacing(2)
        fb = QToolButton(self)
        fb.setText("填充")
        fb.setFixedSize(42, 24)
        fb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        fb.setCheckable(True)
        fb.setCursor(Qt.CursorShape.PointingHandCursor)
        fb.setToolTip("形状填充（矩形 / 椭圆）")
        fb.setStyleSheet(
            "QToolButton{border:none;border-radius:6px;background:rgba(255,255,255,18);"
            f"color:{SHOT_ICON};font-size:12px;}}"
            f"QToolButton:hover{{background:{SHOT_HOVER};}}"
            f"QToolButton:checked{{background:{SHOT_ACCENT};color:#0B1A0F;font-weight:600;}}"
        )
        fb.clicked.connect(lambda checked=False: self.sig_fill.emit(bool(checked)))
        self.fill_btn = fb
        root.addWidget(fb)
        self.set_color(COLORS[0])
        self.set_width(4)
        self.set_fill(False)

    def _sep(self) -> QFrame:
        s = QFrame(self)
        s.setFixedSize(1, 16)
        s.setStyleSheet("background:rgba(255,255,255,38);border:none;")
        return s

    def enterEvent(self, e):
        try:
            w = self.window()
            if w is not None and not w.isActiveWindow():
                w.activateWindow()
        except Exception:
            pass
        super().enterEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.setBrush(QColor(SHOT_BG))
        p.drawRoundedRect(r, 10, 10)
        p.end()

    def _pick_color(self, c: str):
        self.set_color(c)
        self.sig_color.emit(c)

    def _pick_width(self, w: int):
        self.set_width(w)
        self.sig_width.emit(w)

    def set_color(self, col: str):
        for c, b in self.color_btns.items():
            b.setChecked(c == col)

    def set_width(self, w: int):
        for v, b in self.width_btns.items():
            b.setChecked(v == w)

    def set_fill(self, on: bool):
        if self.fill_btn is not None:
            self.fill_btn.setChecked(bool(on))


class ShotToolbar(QWidget):
    sig_tool = Signal(str)
    sig_color = Signal(str)
    sig_width = Signal(int)
    sig_fill = Signal(bool)
    sig_action = Signal(str)
    sig_moved = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFixedHeight(BAR_H)
        self.tool_btns: dict[str, QToolButton] = {}
        self._meta: dict[QToolButton, tuple[str, str]] = {}
        self._build()
        self.set_undo_state(False, False)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for i, alpha in ((5, 10), (3, 14), (1, 18)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(QRectF(2.0 - i * 0.5, 2.0 + i, self.width() - 4.0 + i, self.height() - 2.0), 10, 10)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(255, 255, 255, 24), 1))
        p.setBrush(QColor(SHOT_BG))
        p.drawRoundedRect(r, 10, 10)
        p.end()

    def _mk_btn(self, icon_name: str, tip: str, checkable: bool = False,
                color: str = SHOT_ICON, active_color: str = SHOT_ACCENT, side: int = 40) -> QToolButton:
        b = QToolButton(self)
        b.setToolTip(tip)
        b.setIconSize(QSize(23, 23))
        b.setFixedSize(side, BAR_H)
        b.setCheckable(False)
        b.setProperty("on", False)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(BTN_QSS)
        b.setAutoRaise(True)
        self._meta[b] = (icon_name, active_color)
        b.setProperty("normal_color", color)
        self._normal_colors = getattr(self, "_normal_colors", {})
        self._normal_colors[b] = color
        self._refresh_one(b)
        return b

    def _refresh_one(self, b: QToolButton):
        meta = self._meta.get(b)
        if not meta:
            return
        name, active_color = meta
        normal = self._normal_colors.get(b, SHOT_ICON)
        on = bool(b.property("on"))
        if not b.isEnabled():
            col = SHOT_ICON_DIM
        elif on:
            col = active_color
        else:
            col = normal
        if on and normal not in (SHOT_RED,):
            b.setStyleSheet(BTN_QSS + f"QToolButton{{background:rgba(52,199,89,34);}}")
        else:
            b.setStyleSheet(BTN_QSS)
        b.setIcon(icon(name, col, 23))

    def _sep(self) -> QFrame:
        s = QFrame(self)
        s.setFixedSize(1, 18)
        s.setStyleSheet("background:rgba(255,255,255,46);border:none;")
        return s

    def enterEvent(self, e):
        try:
            w = self.window()
            if w is not None and not w.isActiveWindow():
                w.activateWindow()
        except Exception:
            pass
        super().enterEvent(e)

    def _build(self):
        self._normal_colors = {}
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(0)
        self.handle = _DragHandle(self)
        row.addWidget(self.handle)
        row.addSpacing(8)

        def add_tool(tid: str, icon_name: str, tip: str):
            b = self._mk_btn(icon_name, tip, checkable=True)
            b.pressed.connect(lambda t=tid: self.sig_tool.emit(t))
            self.tool_btns[tid] = b
            row.addWidget(b)

        add_tool("select", "select", "选择 / 调整选区 (V)")
        row.addSpacing(2)
        row.addWidget(self._sep())
        row.addSpacing(2)
        for tid, ic, tip in (
            ("rect", "rect", "矩形 (R)"),
            ("ellipse", "ellipse", "椭圆 (O)"),
            ("line", "line", "线段 (L)"),
            ("arrow", "arrow", "箭头 (A)"),
            ("pen", "pen", "画笔 (P)"),
            ("text", "text", "文字 (T)"),
            ("number", "number", "序号 (N)"),
            ("mosaic", "mosaic", "马赛克 (M)"),
            ("blur", "blur", "模糊 (B)"),
            ("eraser", "eraser", "橡皮擦 (E)"),
        ):
            add_tool(tid, ic, tip)
        row.addSpacing(2)
        row.addWidget(self._sep())
        row.addSpacing(2)
        for act, ic, tip in (("undo", "undo", "撤销 (Ctrl+Z)"), ("redo", "redo", "重做 (Ctrl+Y)")):
            b = self._mk_btn(ic, tip)
            b.pressed.connect(lambda a=act: self.sig_action.emit(a))
            self.tool_btns[act] = b
            row.addWidget(b)
        row.addSpacing(2)
        row.addWidget(self._sep())
        row.addSpacing(2)
        for act, ic, tip in (
            ("pin", "pin", "贴图"),
            ("ocr", "ocr", "识别文字"),
            ("translate", "translate", "翻译（原图覆盖；再次点击切换原文）"),
        ):
            b = self._mk_btn(ic, tip)
            b.pressed.connect(lambda a=act: self.sig_action.emit(a))
            self.tool_btns[act] = b
            row.addWidget(b)
        row.addSpacing(2)
        row.addWidget(self._sep())
        row.addSpacing(2)
        for act, ic, tip, col in (
            ("close", "close", "取消 (Esc)", SHOT_RED),
            ("copy", "check", "完成并复制 (Enter)", SHOT_ACCENT),
            ("save", "save-tray", "保存 (Ctrl+S)", SHOT_ICON),
        ):
            b = self._mk_btn(ic, tip, color=col, active_color=col)
            b.pressed.connect(lambda a=act: self.sig_action.emit(a))
            self.tool_btns[act] = b
            row.addWidget(b)
        self.setFixedWidth(int(self.sizeHint().width()))

    def set_tool(self, tool: str):
        for t, b in self.tool_btns.items():
            if t in ("select",) + TOOLS:
                b.setProperty("on", t == tool)
        self._refresh_icons()

    def set_aux_checked(self, key: str, on: bool):
        b = self.tool_btns.get(key)
        if b is not None:
            b.setProperty("on", bool(on))
            self._refresh_one(b)

    def set_undo_state(self, can_undo: bool, can_redo: bool):
        for key, ok in (("undo", can_undo), ("redo", can_redo)):
            b = self.tool_btns.get(key)
            if b is not None:
                b.setEnabled(bool(ok))
                self._refresh_one(b)

    def _refresh_icons(self):
        for b in list(self._meta.keys()):
            self._refresh_one(b)


# ---------------------------------------------------------------- 框选 + 标注浮层
class ScreenshotOverlay(QWidget):
    sig_finish = Signal()
    sig_cancel = Signal()
    sig_ocr = Signal(str, object, object, object)  # mode, PIL crop (native), global QRect, pre {"lines","error"}
    sig_pin = Signal(object, object)          # QImage (native), global QRect
    sig_notify = Signal(str, str)
    sig_closed = Signal()
    sig_tr_progress = Signal(int, str)
    sig_tr_done = Signal(int, object)
    sig_tr_scan = Signal(int, object)         # token, OCR 行框（crop 物理坐标）
    sig_ocr_ready = Signal(int, object, object)  # ocr_token, lines, error

    def __init__(self, pil_img: Image.Image, geom: QRect, mode: str = "shot", win_rects: list[QRect] | None = None):
        super().__init__(None)
        self.pil_img = pil_img
        self._geom = geom
        self.mode = mode
        self.auto_mode = mode if mode in ("ocr", "translate") else ""
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setGeometry(geom)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setWindowTitle("轻译")

        # 背景：原生物理像素；显示 1:1 不降采样
        self._qimg = _pil_to_qimage(pil_img)
        self._sx = self._qimg.width() / max(1, geom.width())
        self._sy = self._qimg.height() / max(1, geom.height())
        self._bg_pm: QPixmap | None = None
        if abs(self._sx - self._sy) < 1e-3:
            pm = QPixmap.fromImage(self._qimg)
            pm.setDevicePixelRatio(self._sx)
            self._bg_pm = pm

        self.sel_rect: QRectF | None = None
        self.shapes: list[dict] = []
        self.undo_stack: list[list[dict]] = []
        self.redo_stack: list[list[dict]] = []
        self.tool = "select"
        self.stroke_width = 4
        self.color = COLORS[0]
        self.fill = False

        self._drag: dict | None = None
        self._preview: dict | None = None
        self._rubber: QRectF | None = None
        self._hover = QPointF()
        self._text_edit: QLineEdit | None = None
        self._text_pos: QPointF | None = None
        self._done = False
        self._translating = False
        self.tr_blocks: list[dict] = []
        self.show_translations = True
        self.tr_status = ""
        self.tr_error = False
        self._tr_token = 0
        self.sig_tr_progress.connect(self._on_tr_progress)
        self.sig_tr_done.connect(self._on_tr_done)
        self.sig_tr_scan.connect(self._on_tr_scan)
        self.sig_ocr_ready.connect(self._on_ocr_ready)

        # 选区外观（SnowAir）：宽高比锁 / 圆角 / 阴影
        self._aspect_lock = False
        self._lock_ratio = 0.0
        self.sel_radius = 0.0
        self._last_radius = 20.0
        self.sel_shadow = 0.0
        self._last_shadow = 10.0
        self._info_hits: dict[str, QRectF] = {}
        self._info_bar = QRectF()
        self._radius_drag = False

        # 悬停窗口识别
        self._win_rects: list[QRectF] = []
        for r in (win_rects or []):
            x0 = r.left() / self._sx - geom.left()
            y0 = r.top() / self._sy - geom.top()
            rr = QRectF(x0, y0, r.width() / self._sx, r.height() / self._sy)
            rr = rr.intersected(QRectF(0, 0, self.width(), self.height()))
            if rr.width() >= 16 and rr.height() >= 16:
                self._win_rects.append(rr)
        self._hover_win: QRectF | None = None
        self._color_copied_until = 0.0
        self._copied_color_text = ""

        # 动效状态
        self._scan_mode: str | None = None       # None / line / rows / reveal
        self._scan_t0 = 0.0
        self._scan_rows: list[QRectF] = []
        self._reveal_slots: list[QRectF] = []
        self._reveal_end = REVEAL_S
        self._dim_t0 = 0.0
        self._ocr_busy = False
        self._ocr_token = 0
        self._ocr_t0 = 0.0
        self._ocr_lines = None
        self._ocr_err = ""
        self._ocr_mode = ""
        self._ocr_crop: Image.Image | None = None
        self._ocr_anchor = QRect()
        # 同一选区的识别结果缓存：(原生像素框, lines)。同一选区重复点「译」/失败重试时
        # 直接复用，不再跑第二次离线 OCR。图像在同一遮罩内是静态的，按框比对即可。
        self._ocr_box: tuple[int, int, int, int] | None = None
        self._ocr_cache: tuple[tuple[int, int, int, int], list] | None = None
        self._anim = QTimer(self)
        self._anim.setInterval(15)
        self._anim.timeout.connect(self._on_anim_tick)

        self.toolbar = ShotToolbar(self)
        self.toolbar.hide()
        self.toolbar.sig_tool.connect(self._set_tool)
        self.toolbar.sig_color.connect(self._set_color)
        self.toolbar.sig_width.connect(self._set_width)
        self.toolbar.sig_fill.connect(self._set_fill)
        self.toolbar.sig_action.connect(self._on_toolbar_action)
        self.toolbar.sig_moved.connect(self._place_props)
        self.props = ShotProps(self)
        self.props.hide()
        self.props.sig_color.connect(self._set_color)
        self.props.sig_width.connect(self._set_width)
        self.props.sig_fill.connect(self._set_fill)
        self.props.set_color(self.color)
        self.props.set_width(self.stroke_width)
        self.props.set_fill(self.fill)
        self._place_toolbar()

    # ------------------------------------------------ 基础换算
    def _font_size(self) -> int:
        return int(14 + self.stroke_width * 3)

    def _num_radius(self) -> float:
        return 10.0 + self.stroke_width * 2.5

    def _sel_native_box(self) -> tuple[int, int, int, int]:
        r = self.sel_rect or QRectF(0, 0, self.width(), self.height())
        x0 = int(round(r.left() * self._sx))
        y0 = int(round(r.top() * self._sy))
        x1 = int(round(r.right() * self._sx))
        y1 = int(round(r.bottom() * self._sy))
        x0 = max(0, min(self._qimg.width() - 1, x0))
        y0 = max(0, min(self._qimg.height() - 1, y0))
        x1 = max(x0 + 1, min(self._qimg.width(), x1))
        y1 = max(y0 + 1, min(self._qimg.height(), y1))
        return x0, y0, x1, y1

    def _anchor_rect(self) -> QRect:
        r = self.sel_rect or QRectF(0, 0, self.width(), self.height())
        g = self._geom
        return QRect(g.left() + int(round(r.left())), g.top() + int(round(r.top())),
                     max(1, int(round(r.width()))), max(1, int(round(r.height()))))

    def _native_size(self, r: QRectF) -> tuple[int, int]:
        return max(1, int(round(r.width() * self._sx))), max(1, int(round(r.height() * self._sy)))

    def _clamp_pt(self, p: QPointF) -> QPointF:
        r = self.sel_rect or QRectF(0, 0, self.width(), self.height())
        return QPointF(min(max(p.x(), r.left()), r.right()), min(max(p.y(), r.top()), r.bottom()))

    # ------------------------------------------------ 显示辅助
    def showEvent(self, e):
        super().showEvent(e)
        self.raise_()
        self.activateWindow()
        self.setFocus()
        # 进入截图时把初始光标位置设为放大镜位置
        self._hover = self.mapFromGlobal(QCursor.pos())

    def _set_tool(self, tool: str):
        self._commit_text_edit()
        self.tool = tool
        self.toolbar.set_tool(tool)
        self.setCursor(Qt.CursorShape.CrossCursor if tool != "select" else Qt.CursorShape.ArrowCursor)
        self._place_props()
        self.update()

    def _set_color(self, c: str):
        self.color = c
        self.props.set_color(c)
        if self._text_edit is not None:
            self._style_text_edit()

    def _set_width(self, w: int):
        self.stroke_width = w
        self.props.set_width(w)
        if self._text_edit is not None:
            self._style_text_edit()

    def _set_fill(self, on: bool):
        self.fill = bool(on)
        self.props.set_fill(self.fill)

    # ------------------------------------------------ 选区操作
    def _handle_points(self, r: QRectF) -> list[QPointF]:
        cx, cy = r.center().x(), r.center().y()
        return [
            QPointF(r.left(), r.top()), QPointF(cx, r.top()), QPointF(r.right(), r.top()),
            QPointF(r.right(), cy), QPointF(r.right(), r.bottom()), QPointF(cx, r.bottom()),
            QPointF(r.left(), r.bottom()), QPointF(r.left(), cy),
        ]

    def _handle_at(self, pos: QPointF) -> int:
        if self.sel_rect is None:
            return -1
        for i, hp in enumerate(self._handle_points(self.sel_rect)):
            if abs(pos.x() - hp.x()) <= 7 and abs(pos.y() - hp.y()) <= 7:
                return i
        return -1

    def _cursor_for_pos(self, pos: QPointF):
        if self.tool != "select":
            return Qt.CursorShape.CrossCursor
        h = self._handle_at(pos)
        if h in (0, 4):
            return Qt.CursorShape.SizeFDiagCursor
        if h in (2, 6):
            return Qt.CursorShape.SizeBDiagCursor
        if h in (1, 5):
            return Qt.CursorShape.SizeVerCursor
        if h in (3, 7):
            return Qt.CursorShape.SizeHorCursor
        if self.sel_rect is not None and self.sel_rect.contains(pos):
            return Qt.CursorShape.SizeAllCursor
        return Qt.CursorShape.CrossCursor

    def _start_new_selection(self, pos: QPointF):
        self._commit_text_edit()
        self._clear_translations()
        self.sel_rect = None
        self.shapes.clear()
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._preview = None
        self.toolbar.hide()
        self.props.hide()
        self.toolbar.set_undo_state(False, False)
        self._drag = {"mode": "new", "start": pos}
        self._rubber = QRectF(pos, pos)
        self._hover_win = None
        self._dim_t0 = time.monotonic()
        self._ensure_anim()
        self.update()

    def _adopt_selection(self, r: QRectF):
        self._commit_text_edit()
        if self.sel_rect is None:
            self._dim_t0 = time.monotonic()
            self._ensure_anim()
        self.sel_rect = r
        self.tool = "select"
        self.toolbar.set_tool("select")
        self.toolbar.set_undo_state(bool(self.undo_stack), bool(self.redo_stack))
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._place_toolbar()
        self.toolbar.show()
        self.toolbar.raise_()
        self._place_props()
        self.update()
        if self.auto_mode:
            mode = self.auto_mode
            self.auto_mode = ""
            if mode == "translate":
                QTimer.singleShot(80, self._start_translation)
            else:
                QTimer.singleShot(80, lambda m=mode: self._start_ocr_scan(m))

    def _finish_new_selection(self):
        r = self._rubber.normalized() if self._rubber is not None else QRectF()
        self._rubber = None
        self._drag = None
        if r.width() < 8 or r.height() < 8:
            self.update()
            return
        r = r.intersected(QRectF(0, 0, self.width(), self.height()))
        if r.width() < 8 or r.height() < 8:
            self.update()
            return
        self._adopt_selection(r)

    def _place_toolbar(self):
        self.toolbar.adjustSize()
        tw = max(self.toolbar.sizeHint().width(), self.toolbar.minimumSizeHint().width(), 700)
        th = BAR_H
        if self.sel_rect is None:
            self.toolbar.hide()
            self.props.hide()
            return
        x = self.sel_rect.left() + 2.0
        x = min(max(x, 6.0), max(6.0, self.width() - tw - 6.0))
        y = self.sel_rect.bottom() + 8.0
        if y + th > self.height() - 8:
            y = self.sel_rect.top() - th - 8.0
        y = min(max(y, 6.0), max(6.0, self.height() - th - 6.0))
        self.toolbar.setFixedWidth(int(tw))
        self.toolbar.setFixedHeight(BAR_H)
        self.toolbar.move(int(round(x)), int(round(y)))
        self._place_props()

    def _place_props(self):
        show = (self.sel_rect is not None and self.tool not in ("select", "eraser")
                and self.toolbar.isVisible())
        if not show:
            self.props.hide()
            return
        self.props.adjustSize()
        pw = max(self.props.sizeHint().width(), 120)
        px = self.toolbar.x() + 8.0
        px = min(max(px, 6.0), max(6.0, self.width() - pw - 6.0))
        py = self.toolbar.y() - self.props.height() - 4.0
        if py < 6:
            py = self.toolbar.y() + self.toolbar.height() + 4.0
        py = min(max(py, 6.0), max(6.0, self.height() - self.props.height() - 6.0))
        self.props.move(int(round(px)), int(round(py)))
        self.props.show()
        self.props.raise_()
        self.toolbar.raise_()

    # ------------------------------------------------ 动效：扫描线 / 逐行扫框 / 结果淡入（仿 SnowAir ToolOcr）
    def _ensure_anim(self):
        if not self._anim.isActive():
            self._anim.start()

    def _stop_scan(self):
        self._scan_mode = None
        self._scan_rows = []
        self._reveal_slots = []
        if time.monotonic() - self._dim_t0 > 0.2:
            self._anim.stop()
        self.update()

    def _dim_alpha(self) -> float:
        if self._dim_t0 <= 0:
            return 1.0
        t = time.monotonic() - self._dim_t0
        return min(1.0, max(0.0, t / 0.14))

    def _on_anim_tick(self):
        now = time.monotonic()
        if self._scan_mode == "reveal" and now - self._scan_t0 >= self._reveal_end:
            self._scan_mode = None
            self._reveal_slots = []
        if self._scan_mode is None and now - self._dim_t0 > 0.2 and not self._ocr_busy:
            self._anim.stop()
        self.update()

    @staticmethod
    def _scan_step(n: int) -> float:
        return min(0.020, 0.200 / max(1, n - 1)) if n > 1 else 0.0

    def _begin_scan_line(self):
        self._scan_mode = "line"
        self._scan_t0 = time.monotonic()
        self._scan_rows = []
        self._reveal_slots = []
        self._ensure_anim()
        self.update()

    def _begin_scan_rows(self, rects: list[QRectF]):
        if not rects or self._scan_mode == "reveal":
            return
        self._scan_mode = "rows"
        self._scan_rows = rects
        self._scan_t0 = time.monotonic()
        self._ensure_anim()
        self.update()

    def _start_reveal(self, rects: list[QRectF]):
        self._scan_rows = []
        self._reveal_slots = list(rects)
        self._scan_t0 = time.monotonic()
        self._reveal_end = REVEAL_S
        self._scan_mode = "reveal" if rects else None
        if rects:
            self._ensure_anim()
        else:
            self._anim.stop()
        self.update()

    def _reveal_alpha(self, idx: int | None) -> float:
        if self._scan_mode != "reveal" or idx is None:
            return 1.0
        step = self._scan_step(len(self._reveal_slots))
        cd = 0.14 + idx * step
        t = time.monotonic() - self._scan_t0
        if t < cd:
            return 0.0
        return min(1.0, (t - cd) / 0.12)

    @staticmethod
    def _pulse_opacity(t: float, out_end: float) -> float:
        """SnowAir 关键帧：55ms 淡入、停留到 140ms、out_end 淡出。"""
        if t < 0.0:
            return 0.0
        if t < 0.055:
            return t / 0.055
        if t < 0.140:
            return 1.0
        if t < out_end:
            return max(0.0, 1.0 - (t - 0.140) / max(0.001, out_end - 0.140))
        return 0.0

    def _draw_scan_fx(self, p: QPainter):
        mode = self._scan_mode
        if not mode:
            return
        now = time.monotonic()
        p.save()
        if mode == "line":
            r = self.sel_rect
            if r is not None:
                p.setClipRect(r)
                H = r.height()
                if H > 2:
                    trail = min(H * 0.45, 100.0)
                    phase = ((now - self._scan_t0) % SCAN_SWEEP_S) / SCAN_SWEEP_S
                    head_y = r.top() - trail + phase * (H + trail)
                    g = QLinearGradient(0.0, head_y - trail, 0.0, head_y)
                    g.setColorAt(0.0, QColor(ACCENT_RGB[0], ACCENT_RGB[1], ACCENT_RGB[2], 0))
                    g.setColorAt(1.0, QColor(ACCENT_RGB[0], ACCENT_RGB[1], ACCENT_RGB[2], 255))
                    p.setOpacity(0.16)
                    p.fillRect(QRectF(r.left(), head_y - trail, r.width(), trail), QBrush(g))
                    # 扫描头亮线（横向两端渐隐，中间实）
                    head_x = r.left()
                    hg = QLinearGradient(head_x, 0.0, r.right(), 0.0)
                    base_c = QColor(ACCENT_RGB[0], ACCENT_RGB[1], ACCENT_RGB[2])
                    for pos_, a_ in ((0.0, 0), (0.06, 210), (0.94, 210), (1.0, 0)):
                        c_ = QColor(base_c); c_.setAlpha(a_)
                        hg.setColorAt(pos_, c_)
                    p.setOpacity(1.0)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QBrush(hg))
                    p.drawRect(QRectF(r.left(), head_y - 1.0, r.width(), 2.0))
        else:
            rects = self._scan_rows if mode == "rows" else self._reveal_slots
            n = len(rects)
            if n:
                step = self._scan_step(n)
                t0 = now - self._scan_t0
                for i, rr in enumerate(rects):
                    d = i * step
                    if mode == "rows":
                        t = (t0 - d) % SCAN_LOOP_S
                        o = self._pulse_opacity(t, 0.27)
                    else:
                        t = t0 - d
                        o = 0.0 if t > REVEAL_S else self._pulse_opacity(t, min(d + 0.27, REVEAL_S - 0.001))
                    if o <= 0.005:
                        continue
                    p.setPen(QPen(QColor(ACCENT_RGB[0], ACCENT_RGB[1], ACCENT_RGB[2], int(0xCC * o)), 1.0))
                    p.setBrush(QColor(ACCENT_RGB[0], ACCENT_RGB[1], ACCENT_RGB[2], int(0x1A * o)))
                    p.drawRoundedRect(QRectF(rr), 3, 3)
        p.restore()

    # ------------------------------------------------ 选区圆角 / 阴影 / 信息条
    def _sel_path(self, r: QRectF) -> QPainterPath:
        path = QPainterPath()
        rad = max(0.0, min(self.sel_radius, min(r.width(), r.height()) / 2.0))
        if rad > 0.5:
            path.addRoundedRect(r, rad, rad)
        else:
            path.addRect(r)
        return path

    def _draw_dim(self, p: QPainter, r: QRectF, alpha_frac: float):
        if alpha_frac <= 0.002:
            return
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        path.addRect(QRectF(0, 0, self.width(), self.height()))
        path.addPath(self._sel_path(r))
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        c = QColor(*DIM_RGBA)
        c.setAlpha(int(round(c.alpha() * alpha_frac)))
        p.setBrush(c)
        p.drawPath(path)
        p.restore()

    def _draw_sel_shadow(self, p: QPainter, r: QRectF):
        if self.sel_shadow <= 0:
            return
        w = float(self.sel_shadow)
        p.save()
        for i in range(12, 0, -1):
            grow = w * (i / 12.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 5))
            rr = r.adjusted(-grow, -grow * 0.7 + 2, grow, grow * 1.3)
            p.drawPath(self._sel_path(rr))
        p.restore()

    def _info_geom(self, r: QRectF, hover_mode: bool):
        f = QFont("Microsoft YaHei")
        f.setPixelSize(INFO_FONT)
        fm = QFontMetricsF(f)
        gx = round((self._geom.left() + r.left()) * self._sx)
        gy = round((self._geom.top() + r.top()) * self._sy)
        nw, nh = self._native_size(r)
        pos_txt = f"X:{gx}  Y:{gy}"
        size_txt = f"{nw}×{nh} px"
        pos_w = fm.horizontalAdvance(pos_txt)
        size_w = fm.horizontalAdvance(size_txt)
        icon_gap = 8.0
        split_gap = 10.0
        show_slider = self.sel_radius > 0
        show_swatch = self.sel_shadow > 0

        content = pos_w + icon_gap + INFO_ICON + icon_gap + size_w
        content += split_gap + 1.0 + split_gap + INFO_ICON
        if show_slider:
            content += icon_gap + 100.0 + 8.0 + 28.0
        content += icon_gap + INFO_ICON
        if show_swatch:
            content += 8.0 + 18.0
        bar_w = INFO_PADX + content + INFO_PADX

        gap = 4.0
        bar_x = r.left()
        bar_y = r.top() - gap - INFO_H
        if bar_y < 4.0:
            if hover_mode:
                by = r.bottom() + gap
                bar_y = by if by + INFO_H <= self.height() - 4.0 else r.top() + 4.0
            else:
                bar_y = r.top() + 4.0
        bar_x = min(max(bar_x, 4.0), max(4.0, self.width() - bar_w - 4.0))
        bar = QRectF(bar_x, bar_y, bar_w, INFO_H)

        x = bar.left() + INFO_PADX
        iy = bar.top() + (INFO_H - INFO_ICON) / 2.0
        parts: dict[str, QRectF] = {}
        parts["pos"] = QRectF(x, bar.top(), pos_w, INFO_H)
        x += pos_w + icon_gap
        parts["lock"] = QRectF(x, iy, INFO_ICON, INFO_ICON)
        x += INFO_ICON + icon_gap
        parts["size"] = QRectF(x, bar.top(), size_w, INFO_H)
        x += size_w + split_gap
        parts["sep"] = QRectF(x, bar.top() + (INFO_H - 16) / 2.0, 1, 16)
        x += 1.0 + split_gap
        parts["radius"] = QRectF(x, iy, INFO_ICON, INFO_ICON)
        x += INFO_ICON
        if show_slider:
            x += icon_gap
            parts["slider"] = QRectF(x, bar.top(), 100, INFO_H)
            x += 100 + 8.0
            parts["rval"] = QRectF(x, bar.top(), 28, INFO_H)
            x += 28
        x += icon_gap
        parts["shadow"] = QRectF(x, iy, INFO_ICON, INFO_ICON)
        x += INFO_ICON
        if show_swatch:
            x += 8.0
            parts["swatch"] = QRectF(x, bar.top() + (INFO_H - 18) / 2.0, 18, 18)
        return bar, parts, pos_txt, size_txt

    def _draw_info(self, p: QPainter, r: QRectF, hover_mode: bool):
        bar, parts, pos_txt, size_txt = self._info_geom(r, hover_mode)
        self._info_bar = bar
        self._info_hits = {k: v for k, v in parts.items() if k in ("lock", "radius", "shadow", "slider", "rval")}
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(INFO_BG)
        p.drawRoundedRect(bar, INFO_RADIUS, INFO_RADIUS)
        f = QFont("Microsoft YaHei")
        f.setPixelSize(INFO_FONT)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 230))
        p.drawText(parts["pos"], Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, pos_txt)
        p.drawText(parts["size"], Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, size_txt)

        muted = "#B3B3B3"
        icon("aspect", ACCENT if self._aspect_lock else muted, 20).paint(
            p, QRect(int(parts["lock"].left()), int(parts["lock"].top()), INFO_ICON, INFO_ICON),
            Qt.AlignmentFlag.AlignCenter)
        icon("radius", ACCENT if self.sel_radius > 0 else muted, 20).paint(
            p, QRect(int(parts["radius"].left()), int(parts["radius"].top()), INFO_ICON, INFO_ICON),
            Qt.AlignmentFlag.AlignCenter)
        icon("shadow", ACCENT if self.sel_shadow > 0 else muted, 20).paint(
            p, QRect(int(parts["shadow"].left()), int(parts["shadow"].top()), INFO_ICON, INFO_ICON),
            Qt.AlignmentFlag.AlignCenter)

        p.setBrush(QColor(255, 255, 255, 71))
        p.drawRect(parts["sep"])

        if "slider" in parts:
            sr = parts["slider"]
            ty = sr.center().y()
            tx0 = sr.left() + 7.0
            tx1 = sr.right() - 7.0
            t = (self.sel_radius - 1.0) / 255.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#4A4A4E"))
            p.drawRoundedRect(QRectF(tx0, ty - 2, tx1 - tx0, 4), 2, 2)
            p.setBrush(QColor(ACCENT))
            p.drawRoundedRect(QRectF(tx0, ty - 2, max(0.0, (tx1 - tx0) * t), 4), 2, 2)
            p.setBrush(QColor("#D9D9D9"))
            p.drawEllipse(QPointF(tx0 + (tx1 - tx0) * t, ty), 6.5, 6.5)
            p.setPen(QColor(230, 230, 230))
            p.drawText(parts["rval"], Qt.AlignmentFlag.AlignCenter, str(int(round(self.sel_radius))))
        if "swatch" in parts:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#D9D9D9"))
            p.drawRoundedRect(parts["swatch"], 3, 3)
        p.restore()

    def _info_hit(self, pos: QPointF) -> str | None:
        r = None
        hover_mode = False
        if self.sel_rect is not None:
            r = self.sel_rect
        elif self._rubber is not None and self._drag is not None and self._drag.get("mode") == "new":
            r = self._rubber
        elif self._hover_win is not None:
            r = self._hover_win
            hover_mode = True
        if r is None or r.width() < 2:
            return None
        bar, parts, *_ = self._info_geom(r, hover_mode)
        if not bar.contains(pos):
            return None
        for key in ("slider", "rval", "radius", "shadow", "lock"):
            if key in parts and parts[key].contains(pos):
                return "slider" if key == "rval" else key
        return "bar"

    def _set_radius_from_pos(self, pos: QPointF):
        r = self.sel_rect or self._rubber
        if r is None:
            return
        _bar, parts, *_ = self._info_geom(r, False)
        sr = parts.get("slider")
        if not sr or sr.width() <= 20:
            return
        t = (pos.x() - sr.left() - 7.0) / max(1.0, sr.width() - 14.0)
        v = int(round(1.0 + min(1.0, max(0.0, t)) * 255.0))
        self.sel_radius = float(v)
        self._last_radius = float(v)
        self.update()

    def _handle_info_press(self, pos: QPointF) -> bool:
        hit = self._info_hit(pos)
        if hit is None:
            return False
        if hit == "lock":
            self._aspect_lock = not self._aspect_lock
            if self._aspect_lock:
                base = self.sel_rect or self._hover_win
                if base is not None:
                    self._lock_ratio = max(0.05, base.height() / max(1.0, base.width()))
            self.update()
        elif hit == "radius":
            if self.sel_radius > 0:
                self._last_radius = self.sel_radius
                self.sel_radius = 0.0
            else:
                self.sel_radius = max(1.0, self._last_radius)
            self.update()
        elif hit == "shadow":
            if self.sel_shadow > 0:
                self._last_shadow = self.sel_shadow
                self.sel_shadow = 0.0
            else:
                self.sel_shadow = max(1.0, self._last_shadow)
            self.update()
        elif hit == "slider":
            self._radius_drag = True
            self._set_radius_from_pos(pos)
        return True

    # ------------------------------------------------ 悬停窗口 / 取色
    def _window_at(self, pos: QPointF) -> QRectF | None:
        if pos.x() < 0 or pos.y() < 0 or pos.x() >= self.width() or pos.y() >= self.height():
            return None
        for r in self._win_rects:
            if r.contains(pos):
                return QRectF(r)
        return None

    def _pixel_at(self, pos: QPointF) -> tuple[int, int, str]:
        cx = int(round(pos.x() * self._sx))
        cy = int(round(pos.y() * self._sy))
        W, H = self._qimg.width(), self._qimg.height()
        cx = max(0, min(W - 1, cx))
        cy = max(0, min(H - 1, cy))
        return cx, cy, self._qimg.pixelColor(cx, cy).name().upper()

    # ------------------------------------------------ 撤销 / 重做
    def _push_undo(self):
        self.undo_stack.append(copy.deepcopy(self.shapes))
        if len(self.undo_stack) > 80:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.toolbar.set_undo_state(True, False)

    def _undo(self):
        if not self.undo_stack:
            return
        self._commit_text_edit()
        self.redo_stack.append(copy.deepcopy(self.shapes))
        self.shapes = self.undo_stack.pop()
        self.toolbar.set_undo_state(bool(self.undo_stack), bool(self.redo_stack))
        self.update()

    def _redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(copy.deepcopy(self.shapes))
        if len(self.undo_stack) > 80:
            self.undo_stack.pop(0)
        self.shapes = self.redo_stack.pop()
        self.toolbar.set_undo_state(bool(self.undo_stack), bool(self.redo_stack))
        self.update()

    # ------------------------------------------------ 文本输入
    def _style_text_edit(self):
        ed = self._text_edit
        if ed is None:
            return
        f = QFont("Microsoft YaHei")
        f.setPixelSize(self._font_size())
        ed.setFont(f)
        ed.setStyleSheet(
            f"QLineEdit{{background:rgba(20,24,26,215);color:{self.color};"
            f"border:1px solid {ACCENT};border-radius:4px;padding:1px 4px;"
            f"selection-background-color:{ACCENT};selection-color:#FFFFFF;}}"
        )
        fm = QFontMetricsF(f)
        ed.setFixedWidth(int(min(420, max(140, fm.horizontalAdvance(ed.text()) + 30))))
        ed.setFixedHeight(int(self._font_size() * 1.65))

    def _start_text_edit(self, pos: QPointF):
        self._commit_text_edit()
        ed = QLineEdit(self)
        self._text_edit = ed
        self._text_pos = pos
        ed.move(int(pos.x()), int(pos.y()))
        self._style_text_edit()
        ed.textChanged.connect(lambda t: self._style_text_edit())
        ed.installEventFilter(self)
        ed.show()
        ed.setFocus()
        self.update()

    def _close_text_edit(self):
        ed = self._text_edit
        if ed is None:
            return None
        self._text_edit = None
        try:
            ed.hide()
            ed.setParent(None)
            ed.deleteLater()
        except Exception:
            pass
        return ed

    def _commit_text_edit(self):
        ed = self._text_edit
        if ed is None:
            return
        txt = ed.text().strip()
        pos = self._text_pos
        self._text_pos = None
        self._close_text_edit()
        if txt and pos is not None:
            self._push_undo()
            self.shapes.append({
                "kind": "text", "pos": QPointF(pos), "text": txt,
                "color": self.color, "size": self._font_size(), "width": self.stroke_width,
            })
        self.update()

    def _cancel_text_edit(self):
        if self._text_edit is None:
            return
        self._text_pos = None
        self._close_text_edit()
        self.update()

    def eventFilter(self, obj, ev):
        if obj is self._text_edit:
            if ev.type() == QEvent.Type.KeyPress:
                if ev.key() == Qt.Key.Key_Escape:
                    self._cancel_text_edit()
                    return True
                if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._commit_text_edit()
                    return True
            elif ev.type() == QEvent.Type.FocusOut:
                QTimer.singleShot(0, self._commit_text_edit)
        return super().eventFilter(obj, ev)

    # ------------------------------------------------ 合成导出（原生分辨率）
    def composite_native(self) -> QImage:
        """把当前选区 + 译文覆盖 + 标注按屏幕原生像素合成；按信息条设置附加圆角与阴影。"""
        sel = self.sel_rect or QRectF(0, 0, self.width(), self.height())
        box = self._sel_native_box()
        out = self._qimg.copy(QRect(box[0], box[1], box[2] - box[0], box[3] - box[1]))
        out = out.convertToFormat(QImage.Format.Format_ARGB32)
        kx = out.width() / max(1e-6, sel.width())
        ky = out.height() / max(1e-6, sel.height())

        def begin_painter() -> QPainter:
            pa = QPainter(out)
            pa.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pa.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            pa.scale(kx, ky)
            pa.translate(-sel.left(), -sel.top())
            if self.sel_radius > 0:
                pa.setClipPath(self._sel_path(sel))
            return pa

        p = begin_painter()
        if self.show_translations and self.tr_blocks:
            for b in self.tr_blocks:
                self._paint_tr_block(p, b)
        for sh in self.shapes + ([self._preview] if self._preview else []):
            if sh["kind"] in EFFECTS:
                p.end()
                self._apply_effect_export(out, sh, sel)
                p = begin_painter()
            else:
                _draw_shape(p, sh)
        p.end()

        if self.sel_radius > 0:
            rads = max(0.5, self.sel_radius * kx)
            p = QPainter(out)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, out.width(), out.height()), rads, rads)
            p.fillPath(path, QColor(0, 0, 0, 255))
            p.end()

        if self.sel_shadow <= 0:
            return out
        pad = int(round(self.sel_shadow * 2.0 * kx))
        canvas = QImage(out.width() + pad * 2, out.height() + pad * 2, QImage.Format.Format_ARGB32)
        canvas.fill(Qt.GlobalColor.transparent)
        pa = QPainter(canvas)
        pa.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rad = max(0.0, self.sel_radius * kx)
        steps = 24
        for i in range(steps, 0, -1):
            frac = i / steps
            grow = frac * pad * 0.5
            oy = pad * 0.12 * frac
            pa.setPen(Qt.PenStyle.NoPen)
            pa.setBrush(QColor(0, 0, 0, 3))
            pa.drawRoundedRect(QRectF(pad - grow, pad - grow + oy, out.width() + grow * 2, out.height() + grow * 2),
                               rad + grow, rad + grow)
        pa.drawImage(pad, pad, out)
        pa.end()
        return canvas

    def _apply_effect_export(self, out: QImage, sh: dict, sel: QRectF):
        kx = out.width() / max(1e-6, sel.width())
        ky = out.height() / max(1e-6, sel.height())
        r = QRectF(sh["rect"]).normalized().intersected(sel)
        if r.width() < 1 or r.height() < 1:
            return
        qr = QRect(int(round((r.left() - sel.left()) * kx)), int(round((r.top() - sel.top()) * ky)),
                   max(1, int(round(r.width() * kx))), max(1, int(round(r.height() * ky))))
        qr = qr.intersected(out.rect())
        if qr.width() < 2 or qr.height() < 2:
            return
        src = out.copy(qr)
        if sh["kind"] == "mosaic":
            block = max(2, int(round(float(sh.get("strength", 12)) * kx)))
            small = src.scaled(max(1, qr.width() // block), max(1, qr.height() // block),
                               Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
            big = small.scaled(qr.width(), qr.height(), Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.FastTransformation)
        else:
            div = max(2, int(round(float(sh.get("strength", 12)) * kx / 2.0)))
            small = src.scaled(max(1, qr.width() // div), max(1, qr.height() // div),
                               Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            big = small.scaled(qr.width(), qr.height(), Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        pa = QPainter(out)
        pa.drawImage(qr.topLeft(), big)
        pa.end()

    def _draw_effect_live(self, p: QPainter, sh: dict):
        sel = self.sel_rect or QRectF(0, 0, self.width(), self.height())
        r = QRectF(sh["rect"]).normalized().intersected(sel)
        if r.width() < 1 or r.height() < 1:
            return
        x0 = int(round(r.left() * self._sx))
        y0 = int(round(r.top() * self._sy))
        x1 = int(round(r.right() * self._sx))
        y1 = int(round(r.bottom() * self._sy))
        x0 = max(0, min(self._qimg.width() - 1, x0))
        y0 = max(0, min(self._qimg.height() - 1, y0))
        x1 = max(x0 + 1, min(self._qimg.width(), x1))
        y1 = max(y0 + 1, min(self._qimg.height(), y1))
        nw, nh = x1 - x0, y1 - y0
        if nw < 2 or nh < 2:
            return
        src = self._qimg.copy(QRect(x0, y0, nw, nh))
        if sh["kind"] == "mosaic":
            block = max(2, int(round(float(sh.get("strength", 12)) * self._sx)))
            small = src.scaled(max(1, nw // block), max(1, nh // block),
                               Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
            big = small.scaled(nw, nh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
            p.save()
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            p.drawImage(r, big, QRectF(0, 0, big.width(), big.height()))
            p.restore()
        else:
            div = max(2, int(round(float(sh.get("strength", 12)) * self._sx / 2.0)))
            small = src.scaled(max(1, nw // div), max(1, nh // div),
                               Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            big = small.scaled(nw, nh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p.save()
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(r, big, QRectF(0, 0, big.width(), big.height()))
            p.restore()

    # ------------------------------------------------ 鼠标交互
    def _inside_selection(self, pos: QPointF) -> bool:
        return self.sel_rect is not None and self.sel_rect.contains(pos)

    def _erase_at(self, pos: QPointF):
        removed = False
        keep = []
        radius = 9.0 + self.stroke_width
        for sh in self.shapes:
            hit = False
            k = sh["kind"]
            if k == "pen":
                for pt in sh.get("pts") or []:
                    if ((pt.x() - pos.x()) ** 2 + (pt.y() - pos.y()) ** 2) ** 0.5 <= radius + sh.get("width", 3) / 2:
                        hit = True
                        break
            elif k in ("arrow", "line"):
                p1, p2 = sh["p1"], sh["p2"]
                vx, vy = p2.x() - p1.x(), p2.y() - p1.y()
                ln2 = vx * vx + vy * vy
                t = 0.0 if ln2 == 0 else max(0.0, min(1.0, ((pos.x() - p1.x()) * vx + (pos.y() - p1.y()) * vy) / ln2))
                cx, cy = p1.x() + vx * t, p1.y() + vy * t
                if ((pos.x() - cx) ** 2 + (pos.y() - cy) ** 2) ** 0.5 <= radius + sh.get("width", 3):
                    hit = True
            else:
                b = _shape_bounds(sh)
                if b.adjusted(-4, -4, 4, 4).contains(pos):
                    hit = True
            if hit:
                removed = True
            else:
                keep.append(sh)
        if removed:
            self.shapes = keep

    def mousePressEvent(self, e):
        pos = e.position()
        if e.button() == Qt.MouseButton.RightButton:
            if self.sel_rect is None:
                self._cancel()
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._text_edit is not None:
            self._commit_text_edit()
        if self._handle_info_press(pos):
            return
        if self._ocr_busy:
            return
        self._hover = pos
        if self.sel_rect is None:
            if self._hover_win is not None and self._hover_win.contains(pos):
                self._drag = {"mode": "maybe", "start": pos, "target": QRectF(self._hover_win)}
                self.update()
            else:
                self._start_new_selection(pos)
            return
        if self.tool == "select":
            h = self._handle_at(pos)
            if h >= 0:
                self._drag = {"mode": "resize", "handle": h, "orig": QRectF(self.sel_rect), "start": pos}
                return
            if self.sel_rect.contains(pos):
                self._drag = {"mode": "move", "orig": QRectF(self.sel_rect), "start": pos, "last": pos}
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                return
            self._start_new_selection(pos)
            return

        if not self._inside_selection(pos):
            return
        self._drag = {"mode": "tool", "start": pos}
        self._preview = None
        if self.tool in ("rect", "ellipse", "mosaic", "blur"):
            self._preview = {"kind": self.tool, "rect": QRectF(pos, pos), "color": self.color,
                             "width": self.stroke_width, "fill": self.fill, "strength": 6 + self.stroke_width * 3}
        elif self.tool in ("arrow", "line"):
            self._preview = {"kind": self.tool, "p1": QPointF(pos), "p2": QPointF(pos),
                             "color": self.color, "width": self.stroke_width}
        elif self.tool == "pen":
            self._preview = {"kind": "pen", "pts": [QPointF(pos)], "color": self.color, "width": self.stroke_width}
        elif self.tool == "text":
            self._drag = None
            self._start_text_edit(pos)
            return
        elif self.tool == "number":
            self._drag = None
            nums = [s.get("n", 0) for s in self.shapes if s["kind"] == "number"]
            n = (max(nums) + 1) if nums else 1
            self._push_undo()
            self.shapes.append({"kind": "number", "pos": QPointF(pos), "n": n, "color": self.color,
                                "width": self.stroke_width, "r": self._num_radius()})
            self.update()
            return
        elif self.tool == "eraser":
            self._drag = {"mode": "eraser", "start": pos, "snap": copy.deepcopy(self.shapes), "changed": False}
            self._erase_at(pos)
            self.update()
            return
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        self._hover = pos
        if self._radius_drag:
            self._set_radius_from_pos(pos)
            return
        if self.sel_rect is None:
            if self._drag is None:
                self._hover_win = self._window_at(pos)
                self.setCursor(Qt.CursorShape.CrossCursor)
                self.update()
                return
            mode = self._drag.get("mode")
            if mode == "maybe":
                st = self._drag["start"]
                if abs(pos.x() - st.x()) + abs(pos.y() - st.y()) < 4:
                    self.update()
                    return
                self._start_new_selection(st)
            elif mode == "new":
                self._rubber = QRectF(self._drag["start"], pos).normalized()
                self.update()
                return
            else:
                return
        if self._drag is None:
            if self.sel_rect is not None:
                self.setCursor(self._cursor_for_pos(pos))
            self.update()
            return
        mode = self._drag["mode"]
        if mode == "new":
            self._rubber = QRectF(self._drag["start"], pos).normalized()
            self.update()
        elif mode == "tool":
            self._update_tool_drag(pos)
            self.update()
        elif mode == "eraser":
            self._erase_at(pos)
            if not self._drag.get("changed") and self.shapes != self._drag["snap"]:
                self._drag["changed"] = True
            self.update()
        elif mode == "move":
            orig = self._drag["orig"]
            dx = pos.x() - self._drag["start"].x()
            dy = pos.y() - self._drag["start"].y()
            dx = max(-orig.left(), min(dx, self.width() - orig.right()))
            dy = max(-orig.top(), min(dy, self.height() - orig.bottom()))
            last = self._drag["last"]
            nx, ny = orig.left() + dx, orig.top() + dy
            mdx, mdy = nx - last.x(), ny - last.y()
            if mdx or mdy:
                self.sel_rect = QRectF(nx, ny, orig.width(), orig.height())
                for sh in self.shapes:
                    self._translate_shape(sh, mdx, mdy)
                for b in self.tr_blocks:
                    for sl in b.get("slots", []):
                        sl["rect"] = sl["rect"].translated(mdx, mdy)
                self._drag["last"] = QPointF(nx, ny)
                self._place_toolbar()
                self.update()
        elif mode == "resize":
            if self.tr_blocks or self._translating:
                self._clear_translations()
            self.sel_rect = self._resized_rect(self._drag["orig"], self._drag["handle"], pos)
            self._place_toolbar()
            self.update()

    def _update_tool_drag(self, pos: QPointF):
        p = self._clamp_pt(pos)
        if self._preview is None:
            return
        k = self._preview["kind"]
        if k in ("rect", "ellipse", "mosaic", "blur"):
            self._preview["rect"] = QRectF(self._drag["start"], p).normalized()
        elif k in ("arrow", "line"):
            self._preview["p2"] = p
        elif k == "pen":
            pts = self._preview["pts"]
            if not pts or abs(pts[-1].x() - p.x()) + abs(pts[-1].y() - p.y()) >= 1.2:
                pts.append(p)

    def _resized_rect(self, orig: QRectF, handle: int, pos: QPointF) -> QRectF:
        x = min(max(pos.x(), 0.0), float(self.width()))
        y = min(max(pos.y(), 0.0), float(self.height()))
        l, t, r, b = orig.left(), orig.top(), orig.right(), orig.bottom()
        min_size = 16.0
        if handle in (0, 6, 7):
            l = min(x, r - min_size)
        if handle in (2, 3, 4):
            r = max(x, l + min_size)
        if handle in (0, 1, 2):
            t = min(y, b - min_size)
        if handle in (4, 5, 6):
            b = max(y, t + min_size)
        if not (self._aspect_lock and self._lock_ratio > 0):
            return QRectF(l, t, max(min_size, r - l), max(min_size, b - t)).intersected(
                QRectF(0, 0, self.width(), self.height()))
        ratio = self._lock_ratio  # h / w
        w = max(min_size, r - l)
        h = max(min_size, b - t)
        if handle in (1, 5):
            w = h / ratio
        elif handle in (3, 7):
            h = w * ratio
        else:
            if abs(w - orig.width()) / max(1.0, orig.width()) >= abs(h - orig.height()) / max(1.0, orig.height()):
                h = w * ratio
            else:
                w = h / ratio
        if handle in (0, 6, 7):
            nl, nr = orig.right() - w, orig.right()
        elif handle in (2, 3, 4):
            nl, nr = orig.left(), orig.left() + w
        else:
            cx = orig.center().x()
            nl, nr = cx - w / 2.0, cx + w / 2.0
        if handle in (0, 1, 2):
            nt, nb = orig.bottom() - h, orig.bottom()
        elif handle in (4, 5, 6):
            nt, nb = orig.top(), orig.top() + h
        else:
            cy = orig.center().y()
            nt, nb = cy - h / 2.0, cy + h / 2.0
        # 贴边时整体退回屏幕内，保持宽高比
        if nl < 0:
            nr -= nl
            nl = 0.0
        if nr > self.width():
            nl -= nr - self.width()
            nr = self.width()
            nl = max(0.0, nl)
        if nt < 0:
            nb -= nt
            nt = 0.0
        if nb > self.height():
            nt -= nb - self.height()
            nb = self.height()
            nt = max(0.0, nt)
        return QRectF(nl, nt, max(min_size, nr - nl), max(min_size, nb - nt))

    def _translate_shape(self, sh: dict, dx: float, dy: float):
        k = sh["kind"]
        if k in ("rect", "ellipse", "mosaic", "blur"):
            sh["rect"] = sh["rect"].translated(dx, dy)
        elif k in ("arrow", "line"):
            sh["p1"] = sh["p1"] + QPointF(dx, dy)
            sh["p2"] = sh["p2"] + QPointF(dx, dy)
        elif k == "pen":
            sh["pts"] = [p + QPointF(dx, dy) for p in sh.get("pts", [])]
        elif k in ("text", "number"):
            sh["pos"] = sh["pos"] + QPointF(dx, dy)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._radius_drag:
            self._radius_drag = False
            return
        if self._drag is None:
            return
        mode = self._drag["mode"]
        if mode == "maybe":
            target = self._drag.get("target")
            self._drag = None
            if target is not None and target.width() >= 8 and target.height() >= 8:
                self._adopt_selection(QRectF(target))
            else:
                self.update()
            return
        if mode == "new":
            self._finish_new_selection()
            return
        if mode in ("move", "resize"):
            self._drag = None
            self.setCursor(self._cursor_for_pos(e.position()))
            self._place_toolbar()
            self.update()
            return
        if mode == "eraser":
            if self._drag.get("changed"):
                self.undo_stack.append(self._drag["snap"])
                if len(self.undo_stack) > 80:
                    self.undo_stack.pop(0)
                self.redo_stack.clear()
                self.toolbar.set_undo_state(bool(self.undo_stack), False)
            self._drag = None
            self.update()
            return
        if mode == "tool":
            prev = self._preview
            self._preview = None
            self._drag = None
            if prev is None:
                self.update()
                return
            k = prev["kind"]
            ok = True
            if k in ("rect", "ellipse", "mosaic", "blur"):
                r = prev["rect"]
                ok = r.width() >= 3 and r.height() >= 3
            elif k in ("arrow", "line"):
                p1, p2 = prev["p1"], prev["p2"]
                ok = ((p2.x() - p1.x()) ** 2 + (p2.y() - p1.y()) ** 2) ** 0.5 >= 4
            elif k == "pen":
                ok = bool(prev.get("pts"))
            if ok:
                self._push_undo()
                self.shapes.append(prev)
            self.update()

    # ------------------------------------------------ 工具栏动作
    def _on_toolbar_action(self, act: str):
        self._commit_text_edit()
        if self._ocr_busy and act != "close":
            return
        if act == "undo":
            self._undo()
        elif act == "redo":
            self._redo()
        elif act == "copy":
            self._copy_done()
        elif act == "save":
            self._save()
        elif act == "pin":
            self._pin()
        elif act == "ocr":
            self._start_ocr_scan("ocr")
        elif act == "translate":
            self._on_translate_clicked()
        elif act == "close":
            self._cancel()

    def _copy_done(self):
        if self.sel_rect is None:
            return
        self._commit_text_edit()
        comp = self.composite_native()
        QApplication.clipboard().setImage(comp)
        self._done = True
        self.sig_notify.emit("已复制到剪贴板", f"{comp.width()} × {comp.height()} 像素")
        self.sig_finish.emit()
        self.close()

    def _default_save_path(self) -> Path:
        d = Path.home() / "Pictures" / "轻译"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except Exception:
            d = Path.home()
        return d / f"轻译截图_{datetime.now():%Y%m%d_%H%M%S}.png"

    def _save(self):
        if self.sel_rect is None:
            return False
        self._commit_text_edit()
        comp = self.composite_native()
        path, _ = QFileDialog.getSaveFileName(self, "保存截图", str(self._default_save_path()),
                                              "PNG 图片 (*.png);;JPEG 图片 (*.jpg)")
        if not path:
            return True
        p = Path(path)
        if p.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            p = p.with_suffix(".png")
        fmt = "JPEG" if p.suffix.lower() in (".jpg", ".jpeg") else "PNG"
        ok = comp.save(str(p), fmt, 95 if fmt == "JPEG" else -1)
        if ok:
            self._done = True
            self.sig_notify.emit("截图已保存", f"{p}（{comp.width()} × {comp.height()} 像素）")
            self.sig_finish.emit()
            self.close()
            return True
        self.sig_notify.emit("保存失败", f"无法写入：{p}")
        return False

    def save_to(self, path: str) -> bool:
        """按原生分辨率直接写入文件（不弹窗，供脚本与测试使用）。"""
        if self.sel_rect is None:
            return False
        self._commit_text_edit()
        comp = self.composite_native()
        p = Path(path)
        fmt = "JPEG" if p.suffix.lower() in (".jpg", ".jpeg") else "PNG"
        return bool(comp.save(str(p), fmt, 95 if fmt == "JPEG" else -1))

    def _pin(self):
        if self.sel_rect is None:
            return
        self._commit_text_edit()
        comp = self.composite_native()
        anchor = self._anchor_rect()
        self._done = True
        self.sig_pin.emit(comp, anchor)
        self.close()

    def _start_ocr_scan(self, mode: str = "ocr"):
        """点击「识别文字」：立即在选区播从上到下扫描线，后台 OCR；结果就绪后打开结果窗口。"""
        if self.sel_rect is None or self._ocr_busy:
            return
        self._commit_text_edit()
        box = self._sel_native_box()
        crop = self.pil_img.crop(box).copy()
        self._ocr_box = box
        self._ocr_token += 1
        token = self._ocr_token
        self._ocr_busy = True
        self._ocr_t0 = time.monotonic()
        self._ocr_mode = mode
        self._ocr_crop = crop
        self._ocr_anchor = self._anchor_rect()
        self._ocr_lines = None
        self._ocr_err = ""
        self.tr_error = False
        self.tr_status = "正在识别文字…"
        self.update()
        self._begin_scan_line()

        def work():
            try:
                lines = offline_engine.ocr_image(crop)
                self.sig_ocr_ready.emit(token, lines, "")
            except Exception as e:  # noqa
                self.sig_ocr_ready.emit(token, None, str(e) or "识别失败")

        threading.Thread(target=work, daemon=True).start()

    def _on_ocr_ready(self, token: int, lines, error: object):
        if token != self._ocr_token or not self._ocr_busy:
            return
        self._ocr_lines = lines
        self._ocr_err = str(error or "")
        if lines and not self._ocr_err and self._ocr_box is not None:
            self._ocr_cache = (self._ocr_box, lines)
        remain_ms = max(0, int(650 - (time.monotonic() - self._ocr_t0) * 1000))
        QTimer.singleShot(remain_ms, lambda t=token: self._finish_ocr(t))

    def _finish_ocr(self, token: int):
        if token != self._ocr_token or not self._ocr_busy:
            return
        self._ocr_busy = False
        self._stop_scan()
        self.tr_status = ""
        pre = {"lines": self._ocr_lines, "error": self._ocr_err}
        mode, crop, anchor = self._ocr_mode, self._ocr_crop, self._ocr_anchor
        self._done = True
        self.sig_ocr.emit(mode, crop, anchor, pre)
        self.close()

    def _emit_ocr(self, mode: str):
        self._start_ocr_scan(mode)

    def _cancel(self):
        if self._done:
            return
        self._ocr_token += 1
        self._ocr_busy = False
        self._done = True
        self.sig_cancel.emit()
        self.close()

    def closeEvent(self, e):
        self._ocr_token += 1
        self._ocr_busy = False
        self._tr_token += 1
        try:
            self._anim.stop()
        except Exception:
            pass
        if not self._done:
            self._done = True
            self.sig_cancel.emit()
        try:
            self.sig_closed.emit()
        except Exception:
            pass
        super().closeEvent(e)

    # ------------------------------------------------ 键盘
    def keyPressEvent(self, e: QKeyEvent):
        if self._text_edit is not None:
            return super().keyPressEvent(e)
        k = e.key()
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if k == Qt.Key.Key_Escape:
            if self._radius_drag:
                self._radius_drag = False
                return
            if self._drag is not None or self._preview is not None:
                self._drag = None
                self._preview = None
                self._rubber = None
                if self.sel_rect is None:
                    self._cancel()
                else:
                    self.update()
            else:
                self._cancel()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._copy_done()
            return
        if ctrl and k == Qt.Key.Key_Z:
            self._redo() if shift else self._undo()
            return
        if ctrl and k == Qt.Key.Key_Y:
            self._redo()
            return
        if ctrl and k == Qt.Key.Key_S:
            self._save()
            return
        if ctrl and k == Qt.Key.Key_C:
            if self.sel_rect is None:
                self._copy_color_under_cursor()
                return
            comp = self.composite_native()
            QApplication.clipboard().setImage(comp)
            self.sig_notify.emit("已复制到剪贴板", f"{comp.width()} × {comp.height()} 像素")
            return
        if ctrl or (mods & Qt.KeyboardModifier.AltModifier):
            return
        if self.sel_rect is None:
            return
        m = {
            Qt.Key.Key_R: "rect", Qt.Key.Key_O: "ellipse", Qt.Key.Key_A: "arrow",
            Qt.Key.Key_L: "line", Qt.Key.Key_P: "pen", Qt.Key.Key_T: "text",
            Qt.Key.Key_N: "number", Qt.Key.Key_M: "mosaic", Qt.Key.Key_B: "blur",
            Qt.Key.Key_E: "eraser", Qt.Key.Key_V: "select",
        }
        if k in m:
            self._set_tool(m[k])

    def _copy_color_under_cursor(self):
        pos = self.mapFromGlobal(QCursor.pos())
        if not self.rect().contains(pos):
            pos = self._hover
        _, _, hexcol = self._pixel_at(QPointF(pos))
        QApplication.clipboard().setText(hexcol)
        self._copied_color_text = hexcol
        self._color_copied_until = time.monotonic() + 1.2
        self._ensure_anim()
        self.update()

    # ------------------------------------------------ 原图覆盖翻译（参考轻雪 ToolOcr）
    def _sync_translate_btn(self):
        if hasattr(self, "toolbar"):
            self.toolbar.set_aux_checked(
                "translate", (self._translating or bool(self.tr_blocks)) and self.show_translations)

    def _clear_translations(self):
        self._tr_token += 1
        self._translating = False
        self.tr_blocks = []
        self.show_translations = True
        self.tr_status = ""
        self.tr_error = False
        self._stop_scan()
        if hasattr(self, "toolbar"):
            self._sync_translate_btn()
        self.update()

    def _on_translate_clicked(self):
        self._commit_text_edit()
        if self._ocr_busy:
            return
        if self._translating:
            self._sync_translate_btn()
            return
        if self.tr_blocks:
            self.show_translations = not self.show_translations
            self._sync_translate_btn()
            self.update()
            return
        self._start_translation()

    def _start_translation(self):
        if self.sel_rect is None or self._translating or self._ocr_busy:
            return
        self._commit_text_edit()
        self._tr_token += 1
        token = self._tr_token
        self._translating = True
        self.tr_error = False
        self.tr_blocks = []
        self.show_translations = True
        box = self._sel_native_box()
        crop = self.pil_img.crop(box).copy()
        # 同一选区之前识别过就直接复用，省掉一次离线 OCR（失败重试场景很常见）
        cached = None
        hit = self._ocr_cache
        if hit is not None and hit[0] == box and hit[1]:
            cached = [dict(l) for l in hit[1]]
        self.tr_status = "正在翻译…" if cached is not None else "正在识别文字…"
        self._sync_translate_btn()
        if cached is None:
            self._begin_scan_line()
        self.update()
        src = CONFIG.get("source_lang", "auto")
        tgt = CONFIG.get("target_lang", "auto")
        lock = tgt != "auto"

        def work():
            try:
                data = self._compute_translation(token, crop, src, tgt, lock, cached, box)
            except Exception as e:  # noqa
                data = {"error": str(e) or "翻译失败"}
            self.sig_tr_done.emit(token, data)

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------ 墨迹测量（参考 SnowAir OcrInk）
    @staticmethod
    def _line_ink_box(img: Image.Image, ln: dict) -> dict:
        W, H = img.size
        x = max(0, min(W - 1, int(round(float(ln["x"])))))
        y = max(0, min(H - 1, int(round(float(ln["y"])))))
        w = max(1, min(W - x, int(round(float(ln["w"])))))
        h = max(1, min(H - y, int(round(float(ln["h"])))))
        raw_h = float(h)
        fallback = {
            "x0": x + raw_h * 0.10, "x1": x + w - raw_h * 0.10, "raw_x0": float(x),
            "y0": y + raw_h * 0.12, "y1": y + h - raw_h * 0.08, "h": raw_h * 0.80,
        }
        if w < 4 or h < 4:
            return fallback
        sub = img.crop((x, y, x + w, y + h)).convert("RGB")
        px = sub.load()

        def glum(c):
            return (c[0] * 299 + c[1] * 587 + c[2] * 114) // 1000

        border = []
        for xx in range(w):
            border.append(glum(px[xx, 0]))
            border.append(glum(px[xx, h - 1]))
        for yy in range(1, h - 1):
            border.append(glum(px[0, yy]))
            border.append(glum(px[w - 1, yy]))
        border.sort()
        bg_l = border[len(border) // 2] if border else 255
        dark_text = bg_l > 128
        rows = [0] * h
        cols = [0] * w
        for yy in range(h):
            for xx in range(w):
                g = glum(px[xx, yy])
                if (dark_text and g < bg_l - 40) or ((not dark_text) and g > bg_l + 40):
                    rows[yy] += 1
                    cols[xx] += 1
        max_c = max(rows) if rows else 0
        if max_c < max(2, w // 40):
            return fallback
        thr = max(1, int(max_c * 0.10))
        ys = [i for i, c in enumerate(rows) if c >= thr]
        if not ys:
            return fallback
        top, bot = ys[0], ys[-1] + 1
        core_h = bot - top
        if core_h < 3:
            return fallback
        cthr = max(1, int(core_h * 0.06))
        xs = [i for i, c in enumerate(cols) if c >= cthr]
        if not xs:
            return fallback
        left, right = xs[0], xs[-1] + 1
        pad = max(1.5, core_h * 0.08) + (0.0 if _has_cjk(ln.get("text", "")) else 2.0)
        ink_h = core_h + pad
        if ink_h < raw_h * 0.30 or ink_h > raw_h * 1.08:
            return fallback
        y0 = float(y + top)
        y1 = y0 + ink_h
        x0 = float(x + left)
        x1 = float(x + right)
        # 行首图标排除：左起第一簇若“方块/圆形比例 + 与后簇间距明显”，判为图标或圆点，不作为文字起点
        clusters = []
        gl = gr = -1
        for i, c in enumerate(cols):
            if c < cthr:
                continue
            if gl < 0:
                gl = gr = i
            elif i - gr <= 2:
                gr = i
            else:
                clusters.append((gl, gr))
                gl = gr = i
        if gl >= 0:
            clusters.append((gl, gr))
        if len(clusters) >= 2:
            l0, r0 = clusters[0]
            l1, _ = clusters[1]
            ct0, cb0 = h, 0
            for yy in range(h):
                for xx in range(l0, r0 + 1):
                    g = glum(px[xx, yy])
                    if (dark_text and g < bg_l - 40) or ((not dark_text) and g > bg_l + 40):
                        ct0 = min(ct0, yy)
                        cb0 = max(cb0, yy)
                        break
            ch0 = max(1, cb0 - ct0 + 1)
            cw0 = r0 - l0 + 1
            gap0 = l1 - r0 - 1
            if (cw0 <= core_h * 1.6 and ch0 <= core_h * 1.45
                    and cw0 >= 0.30 * ch0 and gap0 >= max(4.0, core_h * 0.28)):
                x0 = float(x + l1)
        if x1 <= x0 + 1:
            x0, x1 = float(x), float(x + w)
        return {"x0": x0, "x1": x1, "y0": y0, "y1": y1, "h": ink_h, "raw_x0": float(x + left)}

    def _compute_translation(self, token: int, crop: Image.Image, src: str, tgt: str, lock: bool,
                             lines: list[dict] | None = None,
                             box: tuple[int, int, int, int] | None = None) -> dict:
        if lines is None:
            raw = offline_engine.ocr_image(crop)
            if box is not None and raw:
                # 存一份副本，后续 _ink 就地写回不会污染缓存
                self._ocr_box = box
                self._ocr_cache = (box, [dict(l) for l in raw])
            lines = raw
        lines = [l for l in lines if (l.get("text") or "").strip()]
        if not lines:
            return {"error": "未识别到文字，请框选更清晰的区域后重试"}
        # 识别完成 → 通知 UI 换成逐行循环扫框
        self.sig_tr_scan.emit(token, [{"x": l["x"], "y": l["y"], "w": l["w"], "h": l["h"]} for l in lines])
        self.sig_tr_progress.emit(token, "正在翻译…")

        for ln in lines:
            ln["_ink"] = self._line_ink_box(crop, ln)
        hs = sorted(max(1.0, float(l["h"])) for l in lines)
        med_h = hs[len(hs) // 2]
        paras: list[list[dict]] = []
        cur: list[dict] = []
        for ln in lines:
            if not cur:
                cur = [ln]
                continue
            px0 = min(l["x"] for l in cur)
            px1 = max(l["x"] + l["w"] for l in cur)
            py1 = max(l["y"] + l["h"] for l in cur)
            lh = sum(l["h"] for l in cur) / len(cur)
            gap = ln["y"] - py1
            same_col = not (ln["x"] > px1 + 2.2 * med_h or ln["x"] + ln["w"] < px0 - 2.2 * med_h)
            resized = not (0.6 <= (ln["h"] / max(1.0, lh)) <= 1.65)
            if gap <= max(4.0, 0.55 * min(ln["h"], lh)) and gap >= -0.75 * med_h and same_col and not resized:
                cur.append(ln)
            else:
                paras.append(cur)
                cur = [ln]
        if cur:
            paras.append(cur)

        pinfo = []
        for para in paras:
            if len(para) > 1:
                para = sorted(para, key=lambda l: (round(l["y"] / max(3.0, 0.5 * l["h"])), l["x"]))
            txt = ""
            for k, ln in enumerate(para):
                t = (ln["text"] or "").strip()
                if k == 0:
                    txt = t
                else:
                    prev = para[k - 1]
                    same_row = abs((ln["y"] + ln["h"] / 2) - (prev["y"] + prev["h"] / 2)) <= 0.55 * max(prev["h"], ln["h"])
                    if same_row:
                        sep = "" if (_is_cjk_text(prev["text"][-1:]) or _is_cjk_text(t[:1])) else " "
                    else:
                        sep = " "
                    txt += sep + t
            iks = [l["_ink"] for l in para]
            x0 = min(i["x0"] for i in iks)
            x1 = max(i["x1"] for i in iks)
            y0 = min(i["y0"] for i in iks)
            y1 = max(i["y1"] for i in iks)
            ih_sorted = sorted(i["h"] for i in iks)
            ink_h = ih_sorted[len(ih_sorted) // 2]
            # 行距：相邻行墨迹顶之差中位
            tops = sorted(i["y0"] for i in iks)
            diffs = [tops[k + 1] - tops[k] for k in range(len(tops) - 1) if tops[k + 1] - tops[k] > 2]
            pitch = sorted(diffs)[len(diffs) // 2] if diffs else ink_h * 1.4
            # 每行底色（按该行墨迹框采样，行间不同底色也能各自贴住）
            rows_out = []
            for ln, i in zip(para, iks):
                rbg = _sample_region_bg(crop, i["x0"], i["y0"], i["x1"], i["y1"])
                rows_out.append({"x0": i["x0"], "x1": i["x1"], "raw_x0": i.get("raw_x0", i["x0"]),
                                 "y0": i["y0"], "y1": i["y1"], "bg": rbg})
            bg = _sample_region_bg(crop, x0, y0, x1, y1)
            pinfo.append({"orig": txt, "x": x0, "y": y0, "w": max(1.0, x1 - x0), "h": max(1.0, y1 - y0),
                          "line_h": pitch, "ink_h": ink_h, "rows": rows_out, "bg": bg})

        full_text = "\n".join(p["orig"] for p in pinfo)
        provider = CONFIG.get("default_provider", "microsoft")
        rsrc, rtgt = providers.resolve_direction(src, tgt, full_text, keep_target=lock)
        if (src or "auto") == "auto" and (tgt or "auto") == "auto" and rsrc != "zh-CN" and providers._chinese_heavy(full_text):
            rsrc, rtgt = "zh-CN", "en"

        def tr_one(p: dict):
            try:
                req = providers.TRequest(p["orig"], rsrc if rsrc and rsrc != "auto" else "auto", rtgt, True, provider)
                res = providers.translate_text(req)
                if res.ok and (res.text or "").strip():
                    return (res.text or "").strip(), ""
                # 纯英文路径/代码段译回英文会触发“未含目标文字”检查：直连取一次原文比较，不算错误
                if (res.error or "") == "翻译结果未包含目标文字":
                    raw = providers.translate_once(req, provider, rsrc, rtgt)
                    if raw.ok and (raw.text or "").strip():
                        return (raw.text or "").strip(), ""
                return "", res.error or "翻译失败"
            except Exception as e:  # noqa
                return "", str(e)

        with ThreadPoolExecutor(max_workers=5) as ex:
            results = list(ex.map(tr_one, pinfo))
        out = []
        errs: list[str] = []
        for p, (tr, err) in zip(pinfo, results):
            if err:
                errs.append(err)
                continue
            if tr.strip() == p["orig"].strip():
                continue
            br, bgc, bb = p["bg"]
            lum = (br * 299 + bgc * 587 + bb * 114) / 1000.0
            fg = (20, 24, 28) if lum > 150 else (248, 251, 251)
            out.append({"x": p["x"], "y": p["y"], "w": p["w"], "h": p["h"], "line_h": p["line_h"],
                        "ink_h": p["ink_h"], "rows": p["rows"], "text": tr,
                        "bg": (br, bgc, bb), "fg": fg})
        if not out:
            if errs:
                return {"error": errs[0]}
            return {"note": "文字已是目标语言，无需翻译"}
        return {"paras": out, "err": (errs[0] if errs else "")}

    def _layout_translations(self, paras: list[dict]):
        sel = self.sel_rect
        if sel is None:
            self.tr_blocks = []
            return
        box = self._sel_native_box()
        crop_w = max(1, box[2] - box[0])
        crop_h = max(1, box[3] - box[1])
        kx = sel.width() / crop_w
        ky = sel.height() / crop_h
        items: list[dict] = []
        for p in paras:
            rows = []
            for rr in (p.get("rows") or []):
                rows.append({
                    "x0": sel.left() + rr["x0"] * kx, "x1": sel.left() + rr["x1"] * kx,
                    "raw_x0": sel.left() + rr.get("raw_x0", rr["x0"]) * kx,
                    "y0": sel.top() + rr["y0"] * ky, "y1": sel.top() + rr["y1"] * ky,
                    "bg": QColor(*rr["bg"]),
                })
            if not rows:
                rows = [{"x0": sel.left() + p["x"] * kx, "x1": sel.left() + (p["x"] + p["w"]) * kx,
                         "raw_x0": sel.left() + p["x"] * kx,
                         "y0": sel.top() + p["y"] * ky, "y1": sel.top() + (p["y"] + p["h"]) * ky,
                         "bg": QColor(*p["bg"])}]
            rows.sort(key=lambda r: (r["y0"], r["x0"]))
            # 段落左界取“首行”文字左（段首行有图标时不把图标左算进来；后续顶格续行可更靠左）
            x0 = min(r["x0"] for r in rows)
            x1 = max(r["x1"] for r in rows)
            y0 = rows[0]["y0"]
            y1 = rows[-1]["y1"]
            items.append({"rows": rows, "x0": x0, "x1": x1, "y0": y0, "y1": max(y0 + 2.0, y1),
                          "text": p["text"], "bg": QColor(*p["bg"]),
                          "ink_h": max(3.0, float(p.get("ink_h", 14)) * ky)})
        items.sort(key=lambda b: (b["y0"], b["x0"]))

        probe = QFont("Microsoft YaHei")
        probe.setPixelSize(100)
        blocks: list[dict] = []
        for i, it in enumerate(items):
            right_limit = sel.right() - 1.0
            next_top = sel.bottom() - 1.0
            for j, o in enumerate(items):
                if i == j:
                    continue
                v_over = min(o["y1"], it["y1"]) - max(o["y0"], it["y0"])
                if o["x0"] > it["x0"] + 2 and v_over > 1.0:
                    right_limit = min(right_limit, o["x0"] - 2.0)
                h_over = min(o["x1"], it["x1"]) - max(o["x0"], it["x0"])
                if o["y0"] > it["y0"] + 2 and h_over > 1.0:
                    next_top = min(next_top, o["y0"] - 3.0)

            n_rows = len(it["rows"])
            orig_w = max(6.0, it["x1"] - it["x0"])
            orig_h = max(4.0, it["y1"] - it["y0"])
            is_cjk = _has_cjk(it["text"])
            avail_right = max(12.0, right_limit - it["x0"])
            if is_cjk:
                block_w = min(orig_w, avail_right)
            else:
                cap = max(orig_w * 1.45, orig_w + 4.0 * it["ink_h"])
                block_w = min(max(orig_w, cap), avail_right)
            block_w = max(8.0, block_w)

            sample = "国" if is_cjk else "Hg"
            h100 = max(1.0, QFontMetricsF(probe).tightBoundingRect(sample).height())
            fs = min(max(7.0, it["ink_h"] * 100.0 / h100), 96.0)
            fit_h = max(orig_h, min(orig_h + max(0.0, next_top - it["y1"]), orig_h * 1.35))
            chosen = None
            for _ in range(44):
                if fs < 6.0:
                    break
                font = QFont("Microsoft YaHei")
                font.setPixelSize(max(6, int(round(fs))))
                fm = QFontMetricsF(font)
                lines = _wrap_text(it["text"], fm, block_w)
                m = len(lines)
                th = fm.tightBoundingRect(sample).height()
                lh = max(th, font.pixelSize() * 1.12)
                if m == n_rows and m >= 1:
                    ok = True
                    for k in range(m):
                        slot_h = it["rows"][k]["y1"] - it["rows"][k]["y0"]
                        if th > slot_h * 1.25:
                            ok = False
                            break
                    if ok:
                        chosen = (font, lines, "line", orig_h)
                        break
                if m * lh <= fit_h + 0.5:
                    chosen = (font, lines, "block", fit_h)
                    break
                fs = max(5.0, fs * 0.93 - 0.15)
            if chosen is None:
                font = QFont("Microsoft YaHei")
                font.setPixelSize(6)
                lines = _wrap_text(it["text"], QFontMetricsF(font), block_w)
                chosen = (font, lines, "block", max(orig_h, next_top - it["y0"]))

            font, lines, mode, span_h = chosen
            fm = QFontMetricsF(font)
            slots = []
            if mode == "line":
                for k, txt in enumerate(lines):
                    row = it["rows"][k]
                    r_h = max(4.0, row["y1"] - row["y0"])
                    pad_y = max(2.0, r_h * 0.12)
                    rt = row["y0"] - pad_y
                    rb = row["y1"] + pad_y
                    if k > 0:
                        rt = max(rt, (it["rows"][k - 1]["y1"] + row["y0"]) / 2.0 - 0.5)
                    if k < n_rows - 1:
                        rb = min(rb, (row["y1"] + it["rows"][k + 1]["y0"]) / 2.0 + 0.5)
                    # 宽度：该槽原文覆盖宽度与译文实际宽度取大，绝不多糊右侧区域
                    orig_line_w = row["x1"] - row["x0"]
                    txt_w = fm.horizontalAdvance(txt)
                    cover_w = max(orig_line_w, min(txt_w, block_w - (row["x0"] - it["x0"]) * 0)) + 2.0
                    cover_w = min(max(orig_line_w + 2.0, cover_w), max(orig_line_w + 2.0, right_limit - row["x0"]))
                    lx = row["x0"]
                    slots.append({"rect": QRectF(lx - 1.0, rt, cover_w, max(4.0, rb - rt)), "text": txt,
                                  "x": lx, "cy": (row["y0"] + row["y1"]) / 2.0, "bg": QColor(row["bg"])})
            else:
                slot_h = span_h / max(1, len(lines))
                for k, txt in enumerate(lines):
                    s_top = it["y0"] + k * slot_h
                    cy = s_top + slot_h / 2.0
                    # 槽内包含的原行（中心落在槽内）决定覆盖范围
                    in_rows = [r for r in it["rows"] if s_top <= (r["y0"] + r["y1"]) / 2 < s_top + slot_h]
                    if not in_rows:
                        in_rows = [min(it["rows"], key=lambda r: abs((r["y0"] + r["y1"]) / 2 - cy))]
                    lx = min(r["x0"] for r in in_rows)
                    rx = max(r["x1"] for r in in_rows)
                    rt = s_top - (2.0 if k == 0 else slot_h * 0.08)
                    rb = s_top + slot_h + (2.0 if k == len(lines) - 1 else slot_h * 0.08)
                    sr = QRectF(lx - 1.0, rt, max(8.0, rx - lx + 2.0), max(4.0, rb - rt))
                    bg_c = QColor(in_rows[0]["bg"])
                    slots.append({"rect": sr, "text": txt, "x": lx, "cy": cy, "bg": bg_c})
            # 宽度不足时把该槽文字盖住原文的底色按文本宽补齐（仅向不越界方向扩展）
            for sl in slots:
                txt = sl["text"]
                if txt:
                    tw = fm.horizontalAdvance(txt)
                    need_right = sl["x"] + tw + 2.0
                    cur_right = sl["rect"].right()
                    if cur_right < need_right:
                        lim = min(right_limit, sel.right() - 1.0)
                        nr = min(lim, need_right)
                        sl["rect"] = QRectF(sl["rect"].left(), sl["rect"].top(),
                                            max(4.0, nr - sl["rect"].left()), sl["rect"].height())
            for sl in slots:
                bc = sl["bg"]
                lum = (bc.red() * 299 + bc.green() * 587 + bc.blue() * 114) / 1000.0
                sl["fg"] = QColor(20, 24, 28) if lum > 150 else QColor(248, 251, 251)
            blocks.append({"font": font, "slots": slots})
        self.tr_blocks = blocks

    def _paint_tr_block(self, p: QPainter, b: dict):
        p.save()
        # 先画全部底色（避免后一行底色盖住上一行字）
        for sl in b["slots"]:
            a = self._reveal_alpha(sl.get("anim_i"))
            if a <= 0.004:
                continue
            p.save()
            p.setOpacity(a)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(sl["bg"])
            p.drawRect(sl["rect"])
            p.restore()
        for sl in b["slots"]:
            txt = sl.get("text") or ""
            if not txt:
                continue
            a = self._reveal_alpha(sl.get("anim_i"))
            if a <= 0.004:
                continue
            p.save()
            p.setOpacity(a)
            p.setFont(b["font"])
            p.setPen(sl["fg"])
            fm = QFontMetricsF(b["font"])
            tr = fm.tightBoundingRect(txt)
            x = sl["x"] - (tr.left() if tr.width() > 0 else 0.0)
            if tr.height() > 0.5:
                y = sl["cy"] - (tr.top() + tr.height() / 2.0)
            else:
                y = sl["cy"] + fm.ascent() * 0.5
            p.drawText(QPointF(x, y), txt)
            p.restore()
        p.restore()

    def _on_tr_scan(self, token: int, raw_lines):
        if token != self._tr_token or not self._translating or self.sel_rect is None:
            return
        box = self._sel_native_box()
        crop_w = max(1, box[2] - box[0])
        crop_h = max(1, box[3] - box[1])
        kx = self.sel_rect.width() / crop_w
        ky = self.sel_rect.height() / crop_h
        rects = [QRectF(self.sel_rect.left() + l["x"] * kx, self.sel_rect.top() + l["y"] * ky,
                        max(2.0, l["w"] * kx), max(2.0, l["h"] * ky)) for l in raw_lines]
        self._begin_scan_rows(rects)

    def _on_tr_progress(self, token: int, msg: str):
        if token != self._tr_token or not self._translating:
            return
        self.tr_status = msg
        self.update()

    def _on_tr_done(self, token: int, data):
        if token != self._tr_token:
            return
        self._translating = False
        if not isinstance(data, dict) or data.get("error"):
            self._stop_scan()
            self.tr_blocks = []
            self.tr_error = True
            err = data.get("error") if isinstance(data, dict) else "未知错误"
            self.tr_status = "翻译失败：" + str(err)[:60]
            self._sync_translate_btn()
            self.update()
            QTimer.singleShot(4500, lambda t=token: self._expire_status(t))
            return
        paras = data.get("paras") or []
        if not paras:
            self._stop_scan()
            self.tr_blocks = []
            self.tr_error = False
            self.tr_status = data.get("note") or "没有可覆盖的译文"
            self._sync_translate_btn()
            self.update()
            QTimer.singleShot(3500, lambda t=token: self._expire_status(t))
            return
        self._layout_translations(paras)
        self.show_translations = True
        self.tr_error = False
        self.tr_status = ""
        idx = 0
        rects = []
        for b in self.tr_blocks:
            for sl in b["slots"]:
                sl["anim_i"] = idx
                idx += 1
                rects.append(sl["rect"])
        self._sync_translate_btn()
        self._start_reveal(rects)

    def _expire_status(self, token: int):
        if token == self._tr_token:
            self.tr_status = ""
            self.tr_error = False
            self.update()

    def _draw_status(self, p: QPainter, sel: QRectF, text: str, error: bool):
        f = QFont("Microsoft YaHei")
        f.setPixelSize(13)
        p.save()
        p.setFont(f)
        fm = p.fontMetrics()
        tw = min(self.width() - 24, fm.horizontalAdvance(text) + 24)
        th = 28
        x = min(max(sel.right() - tw, 6.0), self.width() - tw - 6.0)
        y = sel.top() - th - 8.0
        if y < 6:
            y = sel.top() + 8.0
        bg = QColor(200, 40, 48, 236) if error else QColor(30, 30, 31, 220)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(x, y, tw, th), 8, 8)
        p.setPen(QColor("#FFFFFF"))
        el = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(tw - 20))
        p.drawText(QRectF(x + 10, y, tw - 20, th),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), el)
        p.restore()

    # ------------------------------------------------ 绘制
    def _draw_hint(self, p: QPainter, text: str):
        f = QFont("Microsoft YaHei")
        f.setPixelSize(14)
        p.save()
        p.setFont(f)
        fm = p.fontMetrics()
        tw = min(self.width() - 24, fm.horizontalAdvance(text) + 32)
        th = 36
        x = (self.width() - tw) / 2.0
        r = QRectF(x, 28, tw, th)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(INFO_BG)
        p.drawRoundedRect(r, 10, 10)
        p.setPen(QColor(255, 255, 255, 235))
        el = fm.elidedText(text, Qt.TextElideMode.ElideMiddle, int(tw - 24))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, el)
        p.restore()

    def _draw_magnifier(self, p: QPainter, pos: QPointF):
        cw = 144.0
        pad = 10.0
        prev = cw - 2 * pad
        ch = pad + prev + 6 + 20 + 20 + 4 + 18 + pad
        tx = pos.x() + 20
        ty = pos.y() + 20
        if tx + cw > self.width() - 6:
            tx = pos.x() - cw - 20
        if ty + ch > self.height() - 6:
            ty = pos.y() - ch - 20
        tx = min(max(tx, 4.0), max(4.0, self.width() - cw - 4.0))
        ty = min(max(ty, 4.0), max(4.0, self.height() - ch - 4.0))
        target = QRectF(tx, ty, cw, ch)
        cx, cy, hexcol = self._pixel_at(pos)

        W, H = self._qimg.width(), self._qimg.height()
        side = 11
        x0 = max(0, min(max(0, W - side), cx - side // 2))
        y0 = max(0, min(max(0, H - side), cy - side // 2))
        x1 = min(W, x0 + side)
        y1 = min(H, y0 + side)
        src = self._qimg.copy(QRect(x0, y0, max(1, x1 - x0), max(1, y1 - y0)))

        pr = QRectF(target.left() + pad, target.top() + pad, prev, prev)
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 28))
        p.drawRoundedRect(target.translated(0, 2), 12, 12)
        p.setBrush(QColor(30, 30, 31))
        p.drawRoundedRect(target, 12, 12)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(target, 12, 12)

        # 预览：11×11 物理像素，最近邻整数放大（网格状）
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        path = QPainterPath()
        path.addRoundedRect(pr, 5, 5)
        p.save()
        p.setClipPath(path)
        p.drawImage(pr, src, QRectF(0, 0, src.width(), src.height()))
        # 全幅绿色十字准星
        p.setPen(QPen(QColor(ACCENT), 1.6))
        midx, midy = pr.center().x(), pr.center().y()
        p.drawLine(QPointF(pr.left(), midy), QPointF(pr.right(), midy))
        p.drawLine(QPointF(midx, pr.top()), QPointF(midx, pr.bottom()))
        p.restore()

        # 信息文字
        f = QFont("Microsoft YaHei")
        f.setPixelSize(12)
        p.setFont(f)
        fm = QFontMetricsF(f)
        y1r = pr.bottom() + 6
        lx = target.left() + pad
        p.setPen(QColor("#9A9AA0"))
        p.drawText(QRectF(lx, y1r, prev, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "坐标")
        lw = fm.horizontalAdvance("坐标") + 8
        p.setPen(QColor("#EDEDF0"))
        p.drawText(QRectF(lx + lw, y1r, prev - lw, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{cx}, {cy}")
        y2r = y1r + 20
        p.setPen(QColor("#9A9AA0"))
        p.drawText(QRectF(lx, y2r, prev, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "色值")
        p.setPen(QColor("#EDEDF0"))
        p.drawText(QRectF(lx + lw, y2r, prev - lw, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, hexcol)
        f.setPixelSize(11)
        p.setFont(f)
        copied = time.monotonic() < self._color_copied_until
        p.setPen(QColor(ACCENT) if copied else QColor("#8E8E96"))
        p.drawText(QRectF(lx, y2r + 20 + 4, prev, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"已复制 {self._copied_color_text}" if copied else "按 Ctrl+C 复制色值")
        p.restore()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._bg_pm is not None:
            p.drawPixmap(0, 0, self._bg_pm)
        else:
            p.drawImage(QRectF(0, 0, self.width(), self.height()), self._qimg)

        if self.sel_rect is None:
            r = None
            is_drag = False
            if self._drag is not None and self._drag.get("mode") == "new" and self._rubber is not None:
                r = self._rubber.normalized()
                is_drag = True
            elif self._hover_win is not None and self._drag is None:
                r = self._hover_win
            if r is not None and r.width() > 1 and r.height() > 1:
                if is_drag:
                    self._draw_dim(p, r, self._dim_alpha())
                p.save()
                p.setPen(QPen(QColor(ACCENT), 2.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(self._sel_path(r))
                p.restore()
                if is_drag:
                    p.save()
                    p.setPen(QPen(QColor(ACCENT), 1.0))
                    p.setBrush(QColor("#FFFFFF"))
                    for hp in self._handle_points(r):
                        p.drawRect(QRectF(hp.x() - 4.0, hp.y() - 4.0, 8.0, 8.0))
                    p.restore()
                self._draw_info(p, r, hover_mode=not is_drag)
            if self._drag is None:
                self._draw_hint(p, "拖动鼠标框选，松开后标注 / 识别 / 翻译　·　Esc / 右键取消")
            self._draw_magnifier(p, self._hover)
            p.end()
            return

        sel = self.sel_rect
        self._draw_dim(p, sel, self._dim_alpha())
        self._draw_sel_shadow(p, sel)

        if self.show_translations and self.tr_blocks:
            p.save()
            p.setClipPath(self._sel_path(sel))
            for b in self.tr_blocks:
                self._paint_tr_block(p, b)
            p.restore()

        # 扫描框压在译文之上、标注之下（SnowAir 同一层级口径）
        self._draw_scan_fx(p)

        p.save()
        p.setClipPath(self._sel_path(sel))
        for sh in self.shapes + ([self._preview] if self._preview else []):
            if sh["kind"] in EFFECTS:
                self._draw_effect_live(p, sh)
            else:
                _draw_shape(p, sh)
        p.restore()

        # 边框（内沿画，绿 2px）
        p.setPen(QPen(QColor(ACCENT), 2.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self._sel_path(sel.adjusted(1.0, 1.0, -1.0, -1.0)))

        if self.tool == "select":
            p.setPen(QPen(QColor(ACCENT), 1.0))
            p.setBrush(QColor("#FFFFFF"))
            for hp in self._handle_points(sel):
                p.drawRect(QRectF(hp.x() - 4.0, hp.y() - 4.0, 8.0, 8.0))

        self._draw_info(p, sel, hover_mode=False)
        if self.tr_status and not self._scan_mode:
            self._draw_status(p, sel, self.tr_status, self.tr_error)
        if self._drag is not None and self._drag.get("mode") in ("move", "resize"):
            self._draw_magnifier(p, self._hover)
        p.end()


# ---------------------------------------------------------------- 贴图窗口
class PinWindow(QWidget):
    def __init__(self, image: QImage, logical_size: QSize, pos: QPoint):
        super().__init__(None)
        self._img = image.convertToFormat(QImage.Format.Format_ARGB32)
        self._base = QSize(max(40, logical_size.width()), max(30, logical_size.height()))
        self._zoom = 1.0
        self._drag_off: QPoint | None = None
        self.setWindowFlags(
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("轻译")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.resize(self._base)
        self.move(pos)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawImage(QRectF(0, 0, self.width(), self.height()), self._img)
        p.setPen(QPen(QColor(0, 0, 0, 60), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_off = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif e.button() == Qt.MouseButton.RightButton:
            m = RoundMenu(self)
            m.addAction("复制图片", self._copy)
            m.addAction("另存为…", self._save)
            m.addSeparator()
            m.addAction("关闭", self.close)
            m.exec(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._drag_off is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag_off)

    def mouseReleaseEvent(self, e):
        self._drag_off = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.close()

    def wheelEvent(self, e):
        step = 1 if e.angleDelta().y() > 0 else -1
        self._zoom = min(4.0, max(0.2, self._zoom * (1.1 ** step)))
        c = self.frameGeometry().center()
        self.resize(int(self._base.width() * self._zoom), int(self._base.height() * self._zoom))
        self.move(c - QPoint(self.width() // 2, self.height() // 2))
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()

    def _copy(self):
        QApplication.clipboard().setImage(self._img)

    def _save(self):
        d = Path.home() / "Pictures" / "轻译"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except Exception:
            d = Path.home()
        path, _ = QFileDialog.getSaveFileName(
            self, "保存图片", str(d / f"轻译贴图_{datetime.now():%Y%m%d_%H%M%S}.png"), "PNG 图片 (*.png)")
        if path:
            self._img.save(path, "PNG")


# ---------------------------------------------------------------- 结果窗口（OCR / 翻译）
class ShotResultWindow(QWidget):
    sig_local_trans_done = Signal(int, object)

    def __init__(self, mode: str, anchor: QRect, original_text: str = "", image=None):
        super().__init__(None)
        self.mode = mode
        self.anchor = anchor
        self.original = original_text
        self.show_original = False
        self.busy = True
        self._drag_off = None
        self.translated_text = ""
        self.showing_translation = False
        self._tr_busy = False
        self._tr_req_id = 0
        self.setWindowFlags(
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(500)
        self.setWindowTitle("轻译")
        self._build()
        self.sig_local_trans_done.connect(self._on_local_trans_done)
        self._place()
        self.setWindowOpacity(0.0)

    def _build(self):
        p = current_palette()
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        logo = QLabel()
        from theme import make_logo_pixmap
        logo.setPixmap(make_logo_pixmap(20))
        logo.setFixedSize(22, 22)
        logo.setScaledContents(True)
        self.title_lbl = QLabel("截图翻译" if self.mode == "translate" else "文字识别")
        self.title_lbl.setObjectName("CardTitle")
        head.addWidget(logo)
        head.addWidget(self.title_lbl)
        head.addStretch(1)
        self.close_btn = QPushButton()
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setIcon(icon("close", p["subtext"], 15))
        self.close_btn.setStyleSheet("QPushButton{border:none;border-radius:6px;background:transparent;}"
                                     f"QPushButton:hover{{background:{p['hover']};}}")
        self.close_btn.clicked.connect(self.close)
        head.addWidget(self.close_btn)
        root.addLayout(head)

        self.src_caption = QLabel("识别到的原文")
        self.src_caption.setObjectName("Muted")
        root.addWidget(self.src_caption)
        self.src_lbl = QLabel(self.original)
        self.src_lbl.setWordWrap(True)
        self.src_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.src_lbl.setStyleSheet(
            f"color:{p['subtext']}; font-size:13px; background:{p['field']};"
            f"border-radius:8px; padding:8px 10px;"
        )
        self.src_lbl.setMaximumHeight(96)
        root.addWidget(self.src_lbl)
        self.src_caption.hide()
        self.src_lbl.hide()

        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.text.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.text.setStyleSheet(
            f"QTextEdit{{background:transparent;border:none;color:{p['text']};font-size:16px;padding:0;}}"
        )
        self.text.setMinimumHeight(64)
        self.text.setMaximumHeight(320)
        root.addWidget(self.text)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("Muted")
        foot.addWidget(self.status_lbl)
        foot.addStretch(1)
        self.toggle_btn = QPushButton("查看原文")
        self.toggle_btn.setObjectName("Ghost")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(self._toggle_original)
        foot.addWidget(self.toggle_btn)
        self.translate_btn = QPushButton("翻译")
        self.translate_btn.setObjectName("Ghost")
        self.translate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.translate_btn.setToolTip("翻译识别出的文字")
        self.translate_btn.clicked.connect(self._on_translate_clicked)
        foot.addWidget(self.translate_btn)
        self.copy_btn = QPushButton("复制译文" if self.mode == "translate" else "复制文字")
        self.copy_btn.setObjectName("Primary")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy)
        foot.addWidget(self.copy_btn)
        root.addLayout(foot)
        if self.mode != "translate":
            self.toggle_btn.hide()
        if self.mode != "ocr":
            self.translate_btn.hide()
        self.status_lbl.hide()

    def _place(self):
        self.adjustSize()
        scr = QGuiApplication.screenAt(self.anchor.center()) or QGuiApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        w, h = self.width(), self.height()
        x = self.anchor.center().x() - w // 2
        y = self.anchor.bottom() + 14
        if y + h > geo.bottom() - 10:
            y = self.anchor.top() - h - 14
        if y < geo.top() + 10:
            y = geo.top() + 10
        x = min(max(x, geo.left() + 10), geo.right() - w - 10)
        y = min(max(y, geo.top() + 10), max(geo.top() + 10, geo.bottom() - h - 10))
        self.move(x, y)

    def _fade_in(self):
        self.setWindowOpacity(1.0)

    def _refit(self):
        doc = self.text.document()
        doc.setTextWidth(self.text.viewport().width() or 450)
        h = int(doc.size().height()) + 14
        h = max(64, min(320, h))
        self.text.setFixedHeight(h)
        self.adjustSize()
        self._place()

    def set_status(self, msg: str):
        self.status_lbl.setText(msg)
        self.status_lbl.setVisible(bool(msg))
        self.busy = False
        self._refit()

    def show_loading(self, msg: str):
        p = current_palette()
        self.busy = True
        self.text.setStyleSheet(
            f"QTextEdit{{background:transparent;border:none;color:{p['muted']};font-size:14px;padding:0;}}"
        )
        self.text.setPlainText(msg)
        self.copy_btn.setEnabled(False)
        if self.mode == "ocr":
            self.translate_btn.setEnabled(False)
        self._refit()

    def set_result(self, text: str):
        p = current_palette()
        self.busy = False
        self.text.setStyleSheet(
            f"QTextEdit{{background:transparent;border:none;color:{p['text']};font-size:16px;padding:0;}}"
        )
        self.text.setPlainText(text)
        self.copy_btn.setEnabled(bool(text))
        if self.mode == "ocr":
            self.translate_btn.setEnabled(bool(self.original) and not self._tr_busy)
        self._refit()

    def set_error(self, msg: str):
        p = current_palette()
        self.busy = False
        self.text.setStyleSheet(
            f"QTextEdit{{background:transparent;border:none;color:{p['danger']};font-size:14px;padding:0;}}"
        )
        self.text.setPlainText(msg)
        self.copy_btn.setEnabled(False)
        if self.mode == "ocr":
            self.translate_btn.setEnabled(bool(self.original) and not self._tr_busy)
        self._refit()

    def set_original(self, text: str):
        self.original = text
        self.src_lbl.setText(text)

    def _toggle_original(self):
        self.show_original = not self.show_original
        self.src_caption.setVisible(self.show_original)
        self.src_lbl.setVisible(self.show_original)
        self.toggle_btn.setText("隐藏原文" if self.show_original else "查看原文")
        self._refit()

    def _sync_tr_ui(self):
        if self.mode != "ocr":
            return
        if self.showing_translation:
            self.translate_btn.setText("原文")
            self.translate_btn.setToolTip("查看识别原文")
            self.copy_btn.setText("复制译文")
        else:
            self.translate_btn.setText("翻译")
            self.translate_btn.setToolTip("翻译识别出的文字")
            self.copy_btn.setText("复制文字")

    def _on_translate_clicked(self):
        if self.mode != "ocr" or self._tr_busy or not self.original:
            return
        if self.showing_translation:
            self.showing_translation = False
            self.set_result(self.original)
            self.set_status(f"共 {len(self.original)} 个字符")
            self._sync_tr_ui()
            return
        if self.translated_text:
            self.showing_translation = True
            self.set_result(self.translated_text)
            self._sync_tr_ui()
            return
        self._tr_busy = True
        self._tr_req_id += 1
        req_id = self._tr_req_id
        self.show_loading("正在翻译…")
        src = self.original
        source = CONFIG.get("source_lang", "auto")
        target = CONFIG.get("target_lang", "auto")
        lock = target != "auto"

        def work():
            try:
                res = providers.translate_plain(src, source, target, lock_target=lock)
            except Exception as e:  # noqa
                res = providers.TResult(ok=False, error=f"翻译异常：{e}")
            self.sig_local_trans_done.emit(req_id, res)

        threading.Thread(target=work, daemon=True).start()

    def _on_local_trans_done(self, req_id: int, res):
        if req_id != self._tr_req_id:
            return
        self._tr_busy = False
        if not self.isVisible():
            return
        if res.ok and (res.text or "").strip():
            self.translated_text = res.text
            self.showing_translation = True
            self.set_result(self.translated_text)
            if res.provider and res.provider != "—" and res.detected:
                self.set_status(f"由 {providers.provider_label(res.provider)} 翻译")
            else:
                self.set_status("")
        else:
            self.showing_translation = False
            err = res.error or ("未获得译文" if res.ok else "未知错误")
            self.set_error(f"翻译失败：{err}")
        self._sync_tr_ui()

    def _copy(self):
        txt = self.text.toPlainText()
        if not txt:
            return
        QApplication.clipboard().setText(txt)
        old = self.copy_btn.text()
        self.copy_btn.setText("已复制")

        def _restore_copy_lbl(btn=self.copy_btn, prev=old):
            if not btn.isVisible():
                return
            if self.mode == "ocr":
                self._sync_tr_ui()
            else:
                btn.setText(prev)

        QTimer.singleShot(1000, _restore_copy_lbl)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < 46:
            self._drag_off = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag_off is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_off)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag_off = None

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(p["card_border"]), 1))
        painter.setBrush(QColor(p["card"]))
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 14, 14)
        painter.end()


# ---------------------------------------------------------------- 控制器
class ScreenshotController(QObject):
    sig_ocr_done = Signal(int, str, str)     # token, text, error
    sig_trans_done = Signal(int, object)     # token, TResult

    def __init__(self, parent=None):
        super().__init__(parent)
        self._overlay: ScreenshotOverlay | None = None
        self._wins: dict[int, ShotResultWindow] = {}
        self._pins: list[PinWindow] = []
        self._token = 0
        self.sig_ocr_done.connect(self._on_ocr_done)
        self.sig_trans_done.connect(self._on_trans_done)

    def start(self, mode: str = "shot", notify=None):
        if self._overlay is not None:
            return
        try:
            img = grab_screens(all_screens=True)
        except Exception as e:
            if notify:
                notify("截图失败", f"无法抓取屏幕：{e}")
            return
        vg = QRect()
        for s in QGuiApplication.screens():
            vg = vg.united(s.geometry())
        if vg.isNull():
            vg = QRect(0, 0, img.width, img.height)
        ov = ScreenshotOverlay(img, vg, mode if mode in ("ocr", "translate") else "shot",
                               win_rects=_enum_visible_windows())
        self._overlay = ov
        ov.sig_finish.connect(self._clear_overlay)
        ov.sig_cancel.connect(self._clear_overlay)
        ov.sig_closed.connect(self._clear_overlay)
        ov.sig_ocr.connect(self._on_overlay_ocr)
        ov.sig_pin.connect(self._on_overlay_pin)
        if notify:
            ov.sig_notify.connect(notify)
        ov.show()
        ov.activateWindow()
        ov.setFocus()

    def capture_full(self, notify=None, save: bool = True):
        """静默截取全屏：原生分辨率复制到剪贴板并按需保存到 图片/轻译。"""
        try:
            img = grab_screens(all_screens=True)
        except Exception as e:
            if notify:
                notify("截取全屏失败", f"无法抓取屏幕：{e}")
            return
        qimg = _pil_to_qimage(img)
        QApplication.clipboard().setImage(qimg)
        msg = f"已复制到剪贴板（{img.width} × {img.height} 像素）"
        if save:
            d = Path.home() / "Pictures" / "轻译"
            try:
                d.mkdir(parents=True, exist_ok=True)
                p = d / f"轻译全屏_{datetime.now():%Y%m%d_%H%M%S}.png"
                img.save(p)
                msg += f"\n已保存：{p}"
            except Exception as e:
                msg += f"\n保存失败：{e}"
        if notify:
            notify("已截取全屏", msg, 4000)

    def is_overlay_active(self) -> bool:
        try:
            return self._overlay is not None and self._overlay.isVisible()
        except RuntimeError:
            self._overlay = None
            return False

    def _clear_overlay(self, *args):
        self._overlay = None
        self._release_heavy()

    def _release_heavy(self, attempt: int = 0):
        """截图流程收尾：立刻归还 DXGI 会话（约 150MB）与离线 OCR 引擎（约 700MB）。

        OCR 引擎若正被后台识别/翻译线程占着（原位覆盖翻译在关窗后还要跑一会儿），
        非阻塞地跳过并稍后重试，绝不卡 UI；最多重试 8 次（约 10 秒）。
        """
        try:
            release_sessions()
        except Exception:
            pass
        try:
            if offline_engine.ocr_unload("截图流程结束", wait=False):
                return
        except Exception:
            import traceback
            traceback.print_exc()
            return
        if attempt < 8:
            QTimer.singleShot(1200, lambda a=attempt: self._release_heavy(a + 1))

    def close_all(self):
        if self._overlay is not None:
            try:
                self._overlay._done = True
                self._overlay.close()
            except Exception:
                pass
            self._overlay = None
        for w in list(self._wins.values()):
            try:
                w.close()
            except Exception:
                pass
        self._wins.clear()
        for pin in list(self._pins):
            try:
                pin.close()
            except Exception:
                pass
        self._pins.clear()

    def _on_overlay_ocr(self, mode: str, pil_crop, anchor: QRect, pre=None):
        self._overlay = None
        self._start_ocr(mode, pil_crop, anchor, pre)

    def _on_overlay_pin(self, qimage: QImage, anchor: QRect):
        self._overlay = None
        try:
            pin = PinWindow(qimage, anchor.size(), anchor.topLeft())
        except Exception:
            return
        self._pins.append(pin)
        pin.destroyed.connect(lambda *_: self._forget_pin(pin))
        pin.show()

    def _forget_pin(self, pin):
        try:
            self._pins.remove(pin)
        except Exception:
            pass

    def _start_ocr(self, mode: str, pil_img: Image.Image, rect: QRect, pre=None):
        self._token += 1
        token = self._token
        win = ShotResultWindow(mode, rect)
        self._wins[token] = win
        win.destroyed.connect(lambda *_: self._wins.pop(token, None))
        win.show()
        win._fade_in()
        win.show_loading("正在识别文字…")
        # 覆盖层已预识别：直接复用结果，不再重复跑 OCR
        if isinstance(pre, dict):
            err = str(pre.get("error") or "")
            lines = pre.get("lines")
            if err:
                QTimer.singleShot(0, lambda w=win, e=err: w.set_error(f"识别失败：{e}"))
                return
            if lines is not None:
                try:
                    txt = offline_engine.lines_to_text(lines)
                except Exception as e:  # noqa
                    QTimer.singleShot(0, lambda w=win, e=str(e): w.set_error(f"识别失败：{e}"))
                    return
                QTimer.singleShot(0, lambda t=token, tx=txt: self._on_ocr_done(t, tx, ""))
                return
        img_copy = pil_img.copy()

        def work():
            try:
                lines = offline_engine.ocr_image(img_copy)
                text = offline_engine.lines_to_text(lines)
                self.sig_ocr_done.emit(token, text, "")
            except Exception as e:  # noqa
                self.sig_ocr_done.emit(token, "", str(e) or "识别失败")

        threading.Thread(target=work, daemon=True).start()

    def _on_ocr_done(self, token: int, text: str, error: str):
        win = self._wins.get(token)
        if win is None:
            return
        if error:
            win.set_error(f"识别失败：{error}")
            return
        text = (text or "").strip()
        if not text:
            win.set_error("未识别到文字，请框选更清晰的区域后重试")
            return
        win.set_original(text)
        if win.mode == "ocr":
            win.set_result(text)
            win.set_status(f"共 {len(text)} 个字符")
            return
        win.show_loading("正在翻译…")
        source = CONFIG.get("source_lang", "auto")
        target = CONFIG.get("target_lang", "auto")
        lock = target != "auto"

        def work():
            try:
                res = providers.translate_plain(text, source, target, lock_target=lock)
            except Exception as e:  # noqa
                res = providers.TResult(ok=False, error=f"翻译异常：{e}")
            self.sig_trans_done.emit(token, res)

        threading.Thread(target=work, daemon=True).start()

    def _on_trans_done(self, token: int, res):
        win = self._wins.get(token)
        if win is None:
            return
        if res.ok:
            win.set_result(res.text)
            used = res.provider
            label = providers.provider_label(used) if used != "—" else "原文即目标语言"
            if res.detected:
                win.set_status(f"由 {label} 翻译")
            else:
                win.set_status("")
        else:
            win.set_error(f"翻译失败：{res.error or '未知错误'}")
