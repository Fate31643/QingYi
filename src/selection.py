"""划词翻译：轮询检测划词 → 浮动双图标（翻译 / 复制）→ 只显示译文的翻译弹窗。"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal, QObject
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget,
)

import providers
import winutil
from config import CONFIG
from theme import current_palette, icon

user32 = ctypes.WinDLL("user32", use_last_error=True)

VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
VK_ESCAPE = 0x1B


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


def _cursor_pos() -> tuple[int, int]:
    pt = _POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def _lbutton_down() -> bool:
    return bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)


def _escape_down() -> bool:
    return bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)


def _root_hwnd_at(x: int, y: int) -> int:
    pt = _POINT(x, y)
    hwnd = user32.WindowFromPoint(pt)
    if not hwnd:
        return 0
    root = user32.GetAncestor(hwnd, 2)
    return int(root or hwnd)


# ---------------------------------------------------------------- 选区读取
_uia_lock = threading.Lock()
_uia_mod = None


def _uia_get_selection(max_len: int = 5000) -> str:
    """用 UI Automation TextPattern 读取前台控件当前选区（不改剪贴板）。失败返回空串。"""
    global _uia_mod
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            with _uia_lock:
                if _uia_mod is None:
                    from uia_gen import UIAutomationClient as _m

                    _uia_mod = _m
                UIA = _uia_mod
            uia = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
            el = uia.GetFocusedElement()
            if not el:
                return ""
            pattern = el.GetCurrentPattern(UIA.UIA_TextPatternId)
            if not pattern:
                return ""
            tp = pattern.QueryInterface(UIA.IUIAutomationTextPattern)
            if not tp:
                return ""
            sels = tp.GetSelection()
            if not sels or sels.Length == 0:
                return ""
            parts = []
            for i in range(sels.Length):
                try:
                    t = sels.GetElement(i).GetText(-1)
                except Exception:
                    t = ""
                if t:
                    parts.append(t)
            text = "\n".join(parts).strip()
            if text and len(text) <= max_len:
                return text
        finally:
            pass
    except Exception:
        return ""
    return ""


def _pasteboard_get_selection(fg_hwnd: int, fg_class: str, max_len: int = 5000) -> str:
    """兜底：等修饰键松开后模拟 Ctrl+C 读取选区；不碰终端类窗口。"""
    if not fg_hwnd or winutil.is_console_class(fg_class or ""):
        return ""
    if not winutil.wait_modifiers_released(650):
        return ""
    time.sleep(0.03)
    if user32.GetForegroundWindow() != fg_hwnd:
        return ""
    prev_has_text = winutil.clipboard_has_text()
    prev_text = winutil.clipboard_get_text() if prev_has_text else ""
    prev_seq = winutil.clipboard_sequence()
    winutil.send_ctrl_c()
    text = ""
    deadline = time.time() + 0.55
    while time.time() < deadline:
        time.sleep(0.02)
        if winutil.clipboard_sequence() != prev_seq:
            text = winutil.clipboard_get_text()
            if text:
                break
            time.sleep(0.02)
            text = winutil.clipboard_get_text()
            if text:
                break
    text = (text or "").strip()
    if prev_has_text and prev_text and text and text != prev_text:
        winutil.clipboard_set_text(prev_text)
    if not text or len(text) > max_len:
        return ""
    return text


def _capture_selection(fg_hwnd: int, fg_class: str) -> str:
    text = ""
    try:
        if user32.GetForegroundWindow() != fg_hwnd:
            return ""
        text = _uia_get_selection()
    except Exception:
        text = ""
    if text:
        return text.strip()
    try:
        return _pasteboard_get_selection(fg_hwnd, fg_class)
    except Exception:
        return ""


# ---------------------------------------------------------------- 浮动双图标
class SelectionToolbar(QWidget):
    translate_clicked = Signal(str)
    copy_clicked = Signal(str)

    W, H = 68, 32

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.W, self.H)
        self.setMouseTracking(True)
        self.text = ""
        self.hover = -1
        self._enabled = True

    # 两个按钮的命中矩形（窗口坐标，逻辑像素）
    def _btn_rect(self, idx: int) -> QRectF:
        x = 4 + idx * 31
        return QRectF(x, 4, 29, 24)

    def show_at(self, x: int, y: int, text: str):
        self.text = text
        self.hover = -1
        scr = QGuiApplication.screenAt(QPoint(x, y)) or QGuiApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        px = min(max(x + 12, geo.left() + 4), geo.right() - self.W - 4)
        py = min(max(y + 14, geo.top() + 4), geo.bottom() - self.H - 4)
        self.move(px, py)
        self.show()
        try:
            winutil.set_noactivate(int(self.winId()), True)
        except Exception:
            pass
        self.update()

    def mouseMoveEvent(self, e):
        idx = -1
        for i in range(2):
            if self._btn_rect(i).contains(e.position()):
                idx = i
        if idx != self.hover:
            self.hover = idx
            self.update()

    def leaveEvent(self, e):
        if self.hover != -1:
            self.hover = -1
            self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        for i in range(2):
            if self._btn_rect(i).contains(e.position()):
                text = self.text
                self.hide()
                if i == 0:
                    self.translate_clicked.emit(text)
                else:
                    self.copy_clicked.emit(text)
                return

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.W - 1, self.H - 1)
        painter.setPen(QPen(QColor(p["card_border"]), 1))
        painter.setBrush(QColor(p["card"]))
        painter.drawRoundedRect(r, 16, 16)
        # hover 背景
        if self.hover >= 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["hover"]))
            painter.drawRoundedRect(self._btn_rect(self.hover), 7, 7)
        # 按钮 1：翻译（黑「译」字，无底色）
        br = self._btn_rect(0)
        f = QFont("Microsoft YaHei")
        f.setPixelSize(18)
        f.setWeight(QFont.Weight.DemiBold)
        painter.setFont(f)
        painter.setPen(QColor(p["accent_text"] if self.hover == 0 else p["text"]))
        painter.drawText(br, Qt.AlignmentFlag.AlignCenter, "译")
        # 按钮 2：复制（两个叠加圆角框，与「译」字视觉大小相近）
        br2 = self._btn_rect(1)
        cx, cy = br2.center().x(), br2.center().y()
        pen_color = QColor(p["accent_text"] if self.hover == 1 else p["text"])
        back = QRectF(cx - 9, cy - 4.75, 12.5, 13.5)
        front = QRectF(cx - 3.5, cy - 9, 12.5, 13.5)
        painter.setPen(QPen(pen_color, 1.7))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(back, 2.8, 2.8)
        # 用卡片色遮住后面那个框的中间重叠部分，形成前后关系
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["hover"] if self.hover == 1 else p["card"]))
        painter.drawRect(front.adjusted(1.5, 1.5, -1.5, -1.5))
        painter.setPen(QPen(pen_color, 1.7))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(front, 2.8, 2.8)
        painter.end()


class _Toast(QWidget):
    """复制成功的小提示（只短暂显示，不抢焦点）。"""

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.resize(78, 34)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def pop(self, x: int, y: int):
        self.move(x, y)
        self.show()
        self.raise_()
        self._timer.start(750)

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["text"]))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 10, 10)
        painter.setPen(QColor(p["bg"]))
        f = QFont("Microsoft YaHei")
        f.setPixelSize(13)
        painter.setFont(f)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "✓ 已复制")
        painter.end()


class _CopyIconButton(QAbstractButton):
    """译文弹窗右下角的复制图标按钮：点击复制译文，短暂变为对勾。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("复制译文")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hover = False
        self._done = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._reset_done)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def flash_done(self):
        self._done = True
        self.update()
        self._timer.start(1200)

    def _reset_done(self):
        self._done = False
        self.update()

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg_under = QColor(p["hover"] if self._hover else p["card"])
        if self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["hover"]))
            painter.drawRoundedRect(self.rect(), 7, 7)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        col = QColor(p["accent_text"] if (self._done or self._hover) else p["text"])
        if self._done:
            pen = QPen(col, 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(int(cx - 6), int(cy), int(cx - 1.5), int(cy + 4.5))
            painter.drawLine(int(cx - 1.5), int(cy + 4.5), int(cx + 6.5), int(cy - 4.5))
        else:
            pen = QPen(col, 1.6)
            back = QRectF(cx - 8.0, cy - 4.5, 11.0, 12.0)
            front = QRectF(cx - 3.0, cy - 8.0, 11.0, 12.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(back, 2.4, 2.4)
            # 用按钮底色遮住重叠区域，形成前后层次
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg_under)
            painter.drawRect(front.adjusted(1.3, 1.3, -1.3, -1.3))
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(front, 2.4, 2.4)
        painter.end()


# ---------------------------------------------------------------- 译文弹窗（只显示译文）
class TranslationPopup(QWidget):
    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._anchor = (0, 0)
        self._state = "idle"
        self._last_text = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self.scroll.viewport().setStyleSheet("background:transparent;")
        self.scroll.setWidgetResizable(True)
        self.holder = QWidget()
        self.holder.setStyleSheet("background:transparent;")
        hl = QVBoxLayout(self.holder)
        hl.setContentsMargins(16, 13, 16, 13)
        hl.setSpacing(0)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setStyleSheet("background:transparent;")
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(self.label)
        self.scroll.setWidget(self.holder)
        lay.addWidget(self.scroll, 1)
        # 右下角复制按钮
        self.foot = QWidget(self)
        self.foot.setStyleSheet("background:transparent;")
        fl = QHBoxLayout(self.foot)
        fl.setContentsMargins(0, 0, 10, 6)
        fl.setSpacing(0)
        fl.addStretch(1)
        self.copy_btn = _CopyIconButton(self.foot)
        self.copy_btn.clicked.connect(self._copy_result)
        fl.addWidget(self.copy_btn)
        self.foot.setFixedHeight(32)
        lay.addWidget(self.foot)
        self._apply_text_style()

    def _apply_text_style(self):
        p = current_palette()
        f = QFont("Microsoft YaHei")
        f.setPixelSize(16)
        f.setWeight(QFont.Weight.Medium)
        self.label.setFont(f)
        self.label.setStyleSheet(f"background:transparent; color:{p['text']}; font-size:16px;")

    def _relayout(self):
        p = current_palette()
        if self._state in ("loading",):
            self.label.setStyleSheet(f"background:transparent; color:{p['muted']}; font-size:14px;")
        elif self._state in ("error",):
            self.label.setStyleSheet(f"background:transparent; color:{p['danger']}; font-size:14px;")
        else:
            self._apply_text_style()
        show_copy = self._state == "ok" and bool(self._last_text)
        self.foot.setVisible(show_copy)
        scr = QGuiApplication.screenAt(QPoint(*self._anchor)) or QGuiApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        text = self.label.text()
        fm = QFontMetrics(self.label.font())
        max_w = min(430, max(180, geo.width() - 40))
        # 估算合适宽度：按实际行宽（上限 max_w-32）
        lines = text.split("\n") or [""]
        desired = 0
        for ln in lines:
            desired = max(desired, fm.horizontalAdvance(ln))
        w = int(min(max_w, max(140, desired + 34)))
        if self._state == "loading":
            w = 118
        inner_w = w - 32
        self.label.setFixedWidth(inner_w)
        h_needed = self.label.heightForWidth(inner_w)
        if h_needed <= 0:
            h_needed = fm.height() * max(1, len(lines))
        max_h = min(520, geo.height() - 60)
        foot_h = 32 if show_copy else 0
        total_h = min(max_h, h_needed + 26 + foot_h + 6)
        self.resize(w, total_h)
        ax, ay = self._anchor
        px = min(max(ax, geo.left() + 6), geo.right() - w - 6)
        py = ay + 14
        if py + total_h > geo.bottom() - 6:
            py = ay - total_h - 14
        py = min(max(py, geo.top() + 6), geo.bottom() - total_h - 6)
        self.move(px, py)

    def show_loading(self, ax: int, ay: int):
        self._anchor = (ax, ay)
        self._state = "loading"
        self._last_text = ""
        self.label.setText("翻译中…")
        self._relayout()
        self.show()
        self.raise_()
        try:
            winutil.set_noactivate(int(self.winId()), True)
        except Exception:
            pass

    def show_result(self, text: str):
        self._state = "ok"
        self._last_text = text
        self.label.setText(text)
        self._relayout()
        self.scroll.verticalScrollBar().setValue(0)
        self.update()

    def _copy_result(self):
        if not self._last_text:
            return
        winutil.clipboard_set_text(self._last_text)
        self.copy_btn.flash_done()

    def show_error(self, msg: str):
        self._state = "error"
        self._last_text = ""
        self.label.setText(msg or "翻译失败")
        self._relayout()
        self.update()

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(p["card_border"]), 1))
        painter.setBrush(QColor(p["card"]))
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 12, 12)
        painter.end()


# ---------------------------------------------------------------- 划词服务
class SelectionService(QObject):
    sig_found = Signal(int, int, int, str)       # token, x, y, text
    sig_translated = Signal(int, object)          # token, TResult

    def __init__(self, parent=None):
        super().__init__(parent)
        self.token = 0
        self._down = False
        self._down_pos = (0, 0)
        self._down_on_own = False
        self._down_hwnd = 0
        self._max_move = 0
        self._last_click_t = 0.0
        self._last_click_pos = (0, 0)
        self._esc_down = False
        self._capture_pending = False
        self._shown_hwnd = 0
        self._suppress_hide = False
        self.pause_check = None
        self._toolbar_shown_at = 0.0
        self._toolbar_away_px = 240      # 鼠标离开图标超过该逻辑像素即自动隐藏
        self._toolbar_grace_s = 0.18     # 出现后的保护时间，避免刚弹出就被收起

        self.toolbar = SelectionToolbar()
        self.toolbar.translate_clicked.connect(self._on_translate_clicked)
        self.toolbar.copy_clicked.connect(self._on_copy_clicked)
        self.popup = TranslationPopup()
        self.toast = _Toast()

        self._popups: list[QWidget] = [self.toolbar, self.popup]
        self.sig_found.connect(self._on_found)
        self.sig_translated.connect(self._on_translated)

        self._timer = QTimer(self)
        self._timer.setInterval(35)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ---------- 开关
    def enabled(self) -> bool:
        return bool(CONFIG.get("selection.enabled", True))

    def hide_all(self):
        try:
            self.toolbar.hide()
            self.popup.hide()
        except Exception:
            pass

    def _is_popup_hwnd(self, hwnd: int) -> bool:
        if not hwnd:
            return False
        for w in (self.toolbar, self.popup):
            if w.isVisible():
                try:
                    if int(w.winId()) == hwnd:
                        return True
                except Exception:
                    pass
        return False

    def _point_in_popup(self, x: int, y: int) -> bool:
        for w in (self.toolbar, self.popup):
            if w.isVisible():
                g = w.frameGeometry()
                if g.contains(x, y):
                    return True
        return False

    # ---------- 轮询
    def _tick(self):
        try:
            if self.pause_check is not None and self.pause_check():
                # 截图框选 / 结果窗口流程期间，暂停划词检测
                if self.toolbar.isVisible() or self.popup.isVisible():
                    self.hide_all()
                self._down = False
                return
            down = _lbutton_down()
            x, y = _cursor_pos()
            now = time.time()

            # Esc 收起
            esc = _escape_down()
            if esc and not self._esc_down:
                if self.toolbar.isVisible() or self.popup.isVisible():
                    self.hide_all()
            self._esc_down = esc

            if down and not self._down:
                # 鼠标按下
                self._down = True
                self._down_pos = (x, y)
                self._max_move = 0
                lpos = QCursor.pos()
                self._down_hwnd = _root_hwnd_at(x, y)
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(self._down_hwnd, ctypes.byref(pid))
                own_window = int(pid.value) == os.getpid()
                in_popup = self._point_in_popup(lpos.x(), lpos.y()) or self._suppress_hide
                if not in_popup and (self.toolbar.isVisible() or self.popup.isVisible()):
                    self.hide_all()
                self._down_on_own = in_popup or own_window or self._suppress_hide
            elif down and self._down:
                dx = x - self._down_pos[0]
                dy = y - self._down_pos[1]
                self._max_move = max(self._max_move, int((dx * dx + dy * dy) ** 0.5))
            elif (not down) and self._down:
                # 鼠标抬起
                self._down = False
                if self._down_on_own:
                    self._suppress_hide = False
                    return
                fg = winutil.get_foreground_info()
                if fg[3] == os.getpid():
                    return
                sel_conf = CONFIG.get("selection", {})
                moved = self._max_move >= 5
                is_double = False
                if not moved:
                    if now - self._last_click_t <= 0.55 and \
                            abs(x - self._last_click_pos[0]) <= 6 and abs(y - self._last_click_pos[1]) <= 6:
                        is_double = True
                    self._last_click_t = now
                    self._last_click_pos = (x, y)
                if not self.enabled():
                    return
                trigger = (moved and sel_conf.get("drag", True)) or (is_double and sel_conf.get("double_click", True))
                if trigger:
                    self._schedule_capture(x, y, fg)
            # 鼠标远离划词图标时自动收起图标（译文弹窗不受影响）
            if self.toolbar.isVisible() and not down and not self._suppress_hide:
                if now - self._toolbar_shown_at >= self._toolbar_grace_s:
                    lpos = QCursor.pos()
                    g = self.toolbar.frameGeometry()
                    dx = max(g.left() - lpos.x(), 0, lpos.x() - g.right())
                    dy = max(g.top() - lpos.y(), 0, lpos.y() - g.bottom())
                    if (dx * dx + dy * dy) ** 0.5 > self._toolbar_away_px:
                        self.toolbar.hide()
            # 前台窗口切换时收起
            if (self.toolbar.isVisible() or self.popup.isVisible()) and self._shown_hwnd:
                fg = winutil.get_foreground_info()
                if fg[3] != os.getpid() and fg[0] and fg[0] != self._shown_hwnd:
                    self.hide_all()
        except Exception:
            pass

    def _schedule_capture(self, x: int, y: int, fg: tuple):
        self.token += 1
        token = self.token
        self.hide_all()
        delay = 130 if self._max_move >= 5 else 170
        QTimer.singleShot(delay, lambda: self._spawn_capture(token, x, y, fg))

    def _spawn_capture(self, token: int, x: int, y: int, fg: tuple):
        if token != self.token:
            return
        fg_hwnd, fg_title, fg_class, fg_pid = fg
        if not fg_hwnd or fg_pid == os.getpid():
            return
        if user32.GetForegroundWindow() != fg_hwnd:
            return

        def work():
            try:
                text = _capture_selection(fg_hwnd, fg_class)
            except Exception:
                text = ""
            if text and token == self.token:
                self.sig_found.emit(token, x, y, text)

        threading.Thread(target=work, daemon=True).start()

    def _on_found(self, token: int, x: int, y: int, text: str):
        if token != self.token or not self.enabled():
            return
        self.popup.hide()
        pos = QCursor.pos()
        self.toolbar.show_at(pos.x(), pos.y(), text)
        self._toolbar_shown_at = time.time()
        self._shown_hwnd = user32.GetForegroundWindow()

    # ---------- 点击动作
    def _on_copy_clicked(self, text: str):
        self._suppress_hide = True
        winutil.clipboard_set_text(text)
        pos = QCursor.pos()
        x, y = pos.x(), pos.y()
        scr = QGuiApplication.screenAt(QPoint(x, y)) or QGuiApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        tx = min(max(x + 14, geo.left() + 4), geo.right() - 82)
        ty = min(max(y + 18, geo.top() + 4), geo.bottom() - 38)
        self.toast.pop(tx, ty)

    def _on_translate_clicked(self, text: str):
        self._suppress_hide = True
        self.token += 1
        token = self.token
        pos = QCursor.pos()
        self._shown_hwnd = user32.GetForegroundWindow()
        self.popup.show_loading(pos.x(), pos.y())
        source = CONFIG.get("source_lang", "auto")
        target = CONFIG.get("target_lang", "auto")
        lock = target != "auto"

        def work():
            try:
                res = providers.translate_plain(text, source, target, lock_target=lock)
            except Exception as e:  # noqa
                res = providers.TResult(ok=False, error=f"翻译异常：{e}")
            self.sig_translated.emit(token, res)

        threading.Thread(target=work, daemon=True).start()

    def _on_translated(self, token: int, res):
        if token != self.token or not self.popup.isVisible():
            return
        if res.ok:
            self.popup.show_result(res.text)
        else:
            self.popup.show_error(res.error or "翻译失败")
        self.popup.raise_()
