"""配色、全局 QSS 与 SVG 图标。"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

import winutil

FONT_FAMILY = "Microsoft YaHei"
FONT_STACK = '"Microsoft YaHei", "Microsoft YaHei UI", "Segoe UI", "Segoe UI Emoji", sans-serif'

LIGHT = {
    "bg": "#F4F6F5",
    "sidebar": "#EEF1EF",
    "card": "#FFFFFF",
    "card_border": "#E5EAE7",
    "text": "#1B2024",
    "subtext": "#68746E",
    "muted": "#98A29D",
    "field": "#F4F6F5",
    "field_border": "#DCE3DF",
    "accent": "#2DBE60",
    "accent_hover": "#26AC55",
    "accent_soft": "#E7F7ED",
    "accent_text": "#1B8F45",
    "on_accent": "#FFFFFF",
    "hover": "#F0F3F1",
    "danger": "#E5484D",
    "danger_soft": "#FDECEC",
    "bubble_src": "#F1F4F2",
    "bubble_dst": "#E9F8EF",
    "bubble_err": "#FDECEC",
    "shadow": "#1A000000",
    "overlay": "#0D000000",
    "tip_bg": "#FFFFFF",
    "tip_text": "#1B2024",
    "tip_border": "#C5D0CA",
}

DARK = {
    "bg": "#15191B",
    "sidebar": "#101416",
    "card": "#1E2427",
    "card_border": "#2C3438",
    "text": "#E9EFEB",
    "subtext": "#9AA7A0",
    "muted": "#6F7C76",
    "field": "#252C30",
    "field_border": "#343E43",
    "accent": "#35C96A",
    "accent_hover": "#45D67A",
    "accent_soft": "#17351F",
    "accent_text": "#5BD88A",
    "on_accent": "#FFFFFF",
    "hover": "#262E31",
    "danger": "#FF6B6F",
    "danger_soft": "#3A2224",
    "bubble_src": "#262E31",
    "bubble_dst": "#16331F",
    "bubble_err": "#3A2224",
    "shadow": "#66000000",
    "overlay": "#33000000",
    "tip_bg": "#2B3337",
    "tip_text": "#F2F6F4",
    "tip_border": "#46535A",
}

_current = {"name": "light", "palette": dict(LIGHT)}


def current_palette() -> dict:
    return _current["palette"]


def is_dark() -> bool:
    return _current["name"] == "dark"


def set_palette(name: str) -> dict:
    _current["name"] = name
    _current["palette"] = dict(DARK if name == "dark" else LIGHT)
    return _current["palette"]


_TIP_PAD_H = 10  # 左右内边距（逻辑像素）
_TIP_PAD_V = 4   # 上下视觉留白（逻辑像素）
_TIP_MAX_TEXT_W = 380


def tooltip_qss(p: dict | None = None) -> str:
    """QTipLabel 控件级样式表（背景与文字色显式指定，圆角与窗口裁剪半径一致）。"""
    if p is None:
        p = current_palette()
    return (
        f"background-color: {p['tip_bg']}; color: {p['tip_text']}; "
        f"border: 1px solid {p['tip_border']}; border-radius: 6px; "
        f"padding: 2px {_TIP_PAD_H}px; margin: 0px; font-size: 12px; font-family: {FONT_STACK};"
    )


def _tip_font() -> QFont:
    f = QFont(FONT_FAMILY)
    f.setPixelSize(12)
    return f


def _calc_tip_size(txt: str, font: QFont) -> tuple[int, int]:
    """按 12px 字体的真实行高计算紧凑外框尺寸（避免 Qt 默认 sizeHint 高达 54px 的问题）。"""
    import math
    from PySide6.QtGui import QFontMetricsF

    fm = QFontMetricsF(font)
    lh = max(13, math.ceil(fm.height()))
    lines = 0
    max_w = 0.0
    for para in (txt or "").split("\n"):
        if not para:
            lines += 1
            continue
        cur = 0.0
        cnt = 0
        for ch in para:
            cw = fm.horizontalAdvance(ch)
            if cur > 0 and cur + cw > _TIP_MAX_TEXT_W:
                lines += 1
                max_w = max(max_w, cur)
                cur = cw
                cnt = 1
            else:
                cur += cw
                cnt += 1
        if cnt > 0:
            lines += 1
            max_w = max(max_w, cur)
    if lines <= 0:
        lines = 1
    w = int(math.ceil(max_w)) + 2 * _TIP_PAD_H + 2
    h = lines * lh + 2 * _TIP_PAD_V + 2
    return max(48, w), max(26, h)


def _apply_tip_rgn(t) -> None:
    """用 Win32 SetWindowRgn 把顶层提示窗口裁剪成圆角矩形。

    QTipLabel 是不透明顶层原生窗口，圆角外四个小三角会露出窗口擦除的直角矩形底色；
    裁掉窗口区域后，圆角外直接透出背后的界面，彻底消除「矩形底色 + 圆角描边」两层框感。
    """
    try:
        import ctypes
        from ctypes import wintypes as wt

        hwnd = int(t.winId())
        if not hwnd:
            return
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        g32 = ctypes.WinDLL("gdi32", use_last_error=True)
        u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        u32.GetWindowRect.restype = wt.BOOL
        u32.SetWindowRgn.argtypes = [wt.HWND, wt.HANDLE, wt.BOOL]
        u32.SetWindowRgn.restype = ctypes.c_int
        g32.DeleteObject.argtypes = [wt.HANDLE]
        g32.DeleteObject.restype = wt.BOOL
        g32.CreateRoundRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        g32.CreateRoundRectRgn.restype = wt.HANDLE

        r = wt.RECT()
        if not u32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(r)):
            return
        pw, ph = r.right - r.left, r.bottom - r.top
        if pw <= 4 or ph <= 4:
            return
        dpr = t.devicePixelRatioF() or 1.0
        # region 半径（5.5 逻辑像素）略小于 QSS 圆角（6px），QSS 抗锯齿圆角不被硬裁，四角矩形底色被切干净
        diam = max(4, int(round(11 * dpr)))
        rgn = g32.CreateRoundRectRgn(0, 0, pw + 1, ph + 1, diam, diam)
        if rgn:
            # SetWindowRgn 成功后系统接管 rgn 所有权，不能 DeleteObject
            if not u32.SetWindowRgn(wt.HWND(hwnd), rgn, True):
                g32.DeleteObject(wt.HANDLE(rgn))
    except Exception:
        pass


class _TooltipStyleFilter(QObject):
    """在 QTipLabel 每次显示周期内把当前主题样式、紧凑尺寸与圆角窗口区域写到该实例上（幂等防重入）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._watch = (
            QEvent.Type.Polish,
            QEvent.Type.Show,
            QEvent.Type.Resize,
            QEvent.Type.StyleChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.FontChange,
        )

    def eventFilter(self, obj, ev):
        if self._busy:
            return False
        try:
            if obj.metaObject().className() != "QTipLabel":
                return False
            et = ev.type()
            if et in self._watch:
                self._busy = True
                try:
                    _style_tip_widget(obj, resize=True)
                finally:
                    self._busy = False
                if et == QEvent.Type.Show:
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(0, lambda o=obj: self._after_show(o))
        except Exception:
            pass
        return False

    def _after_show(self, obj) -> None:
        try:
            if not obj.isVisible():
                return
            self._busy = True
            try:
                _style_tip_widget(obj, resize=True)
                _apply_tip_rgn(obj)
            finally:
                self._busy = False
        except Exception:
            pass


def _style_tip_widget(t, p: dict | None = None, resize: bool = True) -> None:
    from PySide6.QtGui import QPalette

    if p is None:
        p = current_palette()
    f = _tip_font()
    if t.font().pixelSize() != 12:
        t.setFont(f)
    if t.autoFillBackground():
        t.setAutoFillBackground(False)
    if not t.testAttribute(Qt.WidgetAttribute.WA_StyledBackground):
        t.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    if t.margin() != 0:
        t.setMargin(0)
    if t.indent() not in (0, -1):
        t.setIndent(0)
    if not t.wordWrap():
        t.setWordWrap(True)

    pal = t.palette()
    bg = QColor(p["tip_bg"])
    fg = QColor(p["tip_text"])
    changed_pal = False
    for role in (QPalette.ColorRole.ToolTipBase, QPalette.ColorRole.Window, QPalette.ColorRole.Base):
        if pal.color(QPalette.ColorGroup.All, role) != bg:
            pal.setColor(QPalette.ColorGroup.All, role, bg)
            changed_pal = True
    for role in (QPalette.ColorRole.ToolTipText, QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
        if pal.color(QPalette.ColorGroup.All, role) != fg:
            pal.setColor(QPalette.ColorGroup.All, role, fg)
            changed_pal = True
    if changed_pal:
        t.setPalette(pal)

    qss = tooltip_qss(p)
    if t.styleSheet() != qss:
        t.setStyleSheet(qss)
    if resize:
        w, h = _calc_tip_size(t.text(), f)
        if t.width() != w or t.height() != h:
            t.resize(w, h)


def apply_tooltip_palette(app, p: dict | None = None) -> None:
    """注册 tooltip 样式过滤器（幂等）并刷新已存在的 QTipLabel。

    每次主题切换调用本函数即可，运行中再弹出 tooltip 会自动取最新 current_palette()。
    """
    if p is None:
        p = current_palette()
    try:
        f = getattr(app, "_qy_tooltip_filter", None)
        if f is None:
            f = _TooltipStyleFilter(app)
            app._qy_tooltip_filter = f
            app.installEventFilter(f)
        for w in app.allWidgets():
            if w.metaObject().className() == "QTipLabel":
                _style_tip_widget(w, p, resize=w.isVisible())
                if w.isVisible():
                    _apply_tip_rgn(w)
    except Exception:
        pass


def _chevron_url(color: str) -> str:
    """为下拉框箭头生成 PNG（QSS 的 image 只认文件），返回正斜杠路径。"""
    try:
        from pathlib import Path
        import config as _cfg

        d = _cfg.CACHE_DIR / "UI"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"chevron_{color.lstrip('#')}.png"
        if not f.exists():
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="36" height="36">'
                f'<path d="M6 9l6 6 6-6" stroke="{color}" stroke-width="2.4" stroke-linecap="round" '
                'stroke-linejoin="round" fill="none"/></svg>'
            )
            r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
            pm = QPixmap(36, 36)
            pm.fill(Qt.GlobalColor.transparent)
            pa = QPainter(pm)
            pa.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r.render(pa, QRectF(0, 0, 36, 36))
            pa.end()
            pm.save(str(f), "PNG")
        return str(f).replace("\\", "/")
    except Exception:
        return ""


class _ComboPopupFilter(QObject):
    """下拉列表弹窗只画一层圆角背景 + 边框，跟随当前主题。"""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Paint:
            try:
                p = current_palette()
                painter = QPainter(obj)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                r = QRectF(0.5, 0.5, obj.width() - 1, obj.height() - 1)
                painter.setPen(QPen(QColor(p["card_border"]), 1))
                painter.setBrush(QColor(p["card"]))
                painter.drawRoundedRect(r, 8, 8)
                painter.end()
            except Exception:
                pass
            return True
        return False


def polish_combo(combo) -> None:
    """去掉下拉列表弹窗的原生直角边框，只保留自绘的一层圆角边框。"""
    try:
        view = combo.view()
        if view is None:
            return
        if view.frameShape() != QFrame.Shape.NoFrame:
            view.setFrameShape(QFrame.Shape.NoFrame)
        cont = view.parentWidget()
        if cont is not None and cont is not combo:
            cont.setObjectName("comboPopup")
            cont.setStyleSheet("QWidget#comboPopup{background:transparent;border:none;}")
            cont.setWindowFlags(
                Qt.WindowType.Popup
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.NoDropShadowWindowHint
            )
            cont.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            if getattr(cont, "_qy_popup_filter", None) is None:
                flt = _ComboPopupFilter(cont)
                cont.installEventFilter(flt)
                cont._qy_popup_filter = flt
    except Exception:
        pass



class RoundMenu(QMenu):
    """自绘单层圆角边框的菜单：窗口透明无系统边框，避免原生框 + QSS 描边形成双层框。"""

    def __init__(self, parent=None, white: bool = False):
        super().__init__(parent)
        self._white = white
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._apply_style()

    def _colors(self) -> dict:
        if self._white:
            return {
                "bg": "#FFFFFF", "border": "#DCE3DF", "text": "#1B2024",
                "hover": "#EEF3F0", "muted": "#A6B0AB", "sep": "#E5EAE7",
            }
        p = current_palette()
        return {
            "bg": p["card"], "border": p["card_border"], "text": p["text"],
            "hover": p["hover"], "muted": p["muted"], "sep": p["card_border"],
        }

    def _apply_style(self):
        c = self._colors()
        self.setStyleSheet(
            "QMenu { background: transparent; border: none; padding: 5px; }"
            f"QMenu::item {{ padding: 7px 26px 7px 14px; border-radius: 5px; font-size: 13px;"
            f" color: {c['text']}; background: transparent; }}"
            f"QMenu::item:selected {{ background: {c['hover']}; color: {c['text']}; }}"
            f"QMenu::item:disabled {{ color: {c['muted']}; background: transparent; }}"
            f"QMenu::separator {{ height: 1px; background: {c['sep']}; margin: 4px 6px; }}"
        )
        f = QFont(FONT_FAMILY)
        f.setPixelSize(13)
        self.setFont(f)

    def refresh_theme(self):
        self._apply_style()
        self.update()

    def paintEvent(self, e):
        c = self._colors()
        pa = QPainter(self)
        pa.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        pa.setPen(QPen(QColor(c["border"]), 1))
        pa.setBrush(QColor(c["bg"]))
        pa.drawRoundedRect(r, 8, 8)
        pa.end()
        super().paintEvent(e)


def build_qss(p: dict) -> str:
    chevron = _chevron_url(p["subtext"])
    arrow_qss = f"image: url({chevron}); width: 12px; height: 12px;" if chevron else ""
    return f"""
* {{
    font-family: {FONT_STACK};
    color: {p['text']};
    outline: none;
}}
QWidget#SettingsRoot {{
    background: transparent;
}}
QDialog {{
    background: {p['bg']};
}}
QWidget#SettingsFrame {{
    background: {p['bg']};
    border: 1px solid {p['card_border']};
    border-radius: 10px;
}}
QWidget#SettingsRoot[maxed="true"] QWidget#SettingsFrame {{
    border-radius: 0px;
    border: none;
}}
QWidget#Sidebar {{
    background: {p['sidebar']};
    border-right: 1px solid {p['card_border']};
    border-top-left-radius: 9px;
    border-bottom-left-radius: 9px;
}}
QWidget#SettingsRoot[maxed="true"] QWidget#Sidebar {{
    border-top-left-radius: 0px;
    border-bottom-left-radius: 0px;
}}
QLabel#AppTitle {{
    font-size: 17px;
    font-weight: 700;
}}
QLabel#AppSub {{
    color: {p['muted']};
    font-size: 12px;
}}
QLabel#PageTitle {{
    font-size: 21px;
    font-weight: 700;
}}
QLabel#PageDesc {{
    color: {p['subtext']};
    font-size: 13px;
}}
QLabel#CardTitle {{
    font-size: 14px;
    font-weight: 700;
}}
QLabel#RowTitle {{
    font-size: 14px;
    font-weight: 600;
}}
QLabel#Sub {{
    color: {p['subtext']};
    font-size: 13px;
}}
QLabel#Muted {{
    color: {p['muted']};
    font-size: 12px;
}}
QFrame#Card {{
    background: {p['card']};
    border: 1px solid {p['card_border']};
    border-radius: 12px;
}}
QFrame#Divider {{
    background: {p['card_border']};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QPushButton#NavBtn {{
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 8px;
    background: transparent;
    font-size: 14px;
}}
QPushButton#NavBtn:hover {{
    background: {p['hover']};
}}
QPushButton#NavBtn:checked {{
    background: {p['accent_soft']};
    color: {p['accent_text']};
    font-weight: 700;
}}
QPushButton {{
    font-size: 13px;
}}
QPushButton#Primary {{
    background: {p['accent']};
    color: {p['on_accent']};
    border: none;
    border-radius: 7px;
    padding: 7px 16px;
    font-weight: 600;
}}
QPushButton#Primary:hover {{
    background: {p['accent_hover']};
}}
QPushButton#Primary:disabled {{
    background: {p['field_border']};
    color: {p['muted']};
}}
QPushButton#Ghost {{
    background: {p['card']};
    border: 1px solid {p['field_border']};
    border-radius: 7px;
    padding: 6px 14px;
}}
QPushButton#Ghost:hover {{
    background: {p['hover']};
}}
QPushButton#Chip {{
    background: {p['field']};
    border: 1px solid {p['field_border']};
    border-radius: 13px;
    padding: 4px 11px;
    font-size: 12px;
    color: {p['subtext']};
}}
QPushButton#Chip:hover {{
    background: {p['accent_soft']};
    border-color: {p['accent']};
    color: {p['accent_text']};
}}
QPushButton#Danger {{
    background: {p['card']};
    border: 1px solid {p['danger']};
    border-radius: 7px;
    padding: 6px 14px;
    color: {p['danger']};
}}
QPushButton#Danger:hover {{
    background: {p['danger_soft']};
}}
QPushButton#Link {{
    background: transparent;
    border: none;
    color: {p['accent_text']};
    padding: 2px 0;
    text-align: left;
}}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox {{
    background: {p['field']};
    border: 1px solid {p['field_border']};
    border-radius: 7px;
    padding: 6px 9px;
    font-size: 13px;
    selection-background-color: {p['accent']};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus {{
    border-color: {p['accent']};
    background: {p['card']};
}}
QLineEdit:disabled {{
    color: {p['muted']};
}}
QComboBox {{
    background: {p['field']};
    border: 1px solid {p['field_border']};
    border-radius: 7px;
    padding: 5px 28px 5px 10px;
    font-size: 13px;
    min-height: 20px;
}}
QComboBox:hover, QComboBox:focus {{
    border-color: {p['accent']};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox::down-arrow {{
    {arrow_qss}
}}
QComboBox QAbstractItemView {{
    background: transparent;
    border: none;
    padding: 4px;
    selection-background-color: {p['accent_soft']};
    selection-color: {p['accent_text']};
    outline: none;
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    width: 8px;
    background: transparent;
    margin: 2px 0;
}}
QScrollBar::handle:vertical {{
    background: {p['field_border']};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: {p['muted']};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    height: 0;
    width: 0;
}}
QScrollBar:horizontal {{
    height: 8px;
    background: transparent;
}}
QScrollBar::handle:horizontal {{
    background: {p['field_border']};
    border-radius: 4px;
    min-width: 28px;
}}
QMenu {{
    background: {p['card']};
    border: 1px solid {p['card_border']};
    border-radius: 8px;
    padding: 5px;
}}
QMenu::item {{
    padding: 7px 22px 7px 12px;
    border-radius: 5px;
    font-size: 13px;
}}
QMenu::item:selected {{
    background: {p['hover']};
}}
QMenu::item:disabled {{
    color: {p['muted']};
}}
QMenu::separator {{
    height: 1px;
    background: {p['card_border']};
    margin: 4px 6px;
}}
QMenu::indicator {{
    width: 14px;
    height: 14px;
}}
QToolTip {{
    background-color: {p['tip_bg']};
    color: {p['tip_text']};
    border: 1px solid {p['tip_border']};
    border-radius: 6px;
    padding: 2px 10px;
    margin: 0px;
    font-size: 12px;
    font-family: {FONT_STACK};
}}
QMessageBox {{
    background: {p['card']};
}}
QMessageBox QLabel {{
    color: {p['text']};
    font-size: 13px;
}}
"""


# ---------------------------------------------------------------- 图标
_ICON_SVG = {
    "close": '<path d="M6 6 L18 18 M18 6 L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
    "pin": '<path d="M9 3h6l-1 6 3.2 2.6v1.9h-4.7V21h-1V13.5H6.8v-1.9L10 9z" fill="currentColor"/>',
    "history": '<path d="M4 6h16M4 12h16M4 18h10" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
    "swap": '<path d="M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "send": '<path d="M12 19V5M6 11l6-6 6 6" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2.5" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M16 8V6.5A2.5 2.5 0 0 0 13.5 4h-8A2.5 2.5 0 0 0 3 6.5v8A2.5 2.5 0 0 0 5.5 17H8" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "trash": '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 12.5h9l1-12.5M10 11v5M14 11v5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "plus": '<path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>',
    "chevron-down": '<path d="M6 9l6 6 6-6" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "chevron-up": '<path d="M6 15l6-6 6 6" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "external": '<path d="M13 5h6v6M19 5l-8 8M10 5H6.5A1.5 1.5 0 0 0 5 6.5v11A1.5 1.5 0 0 0 6.5 19h11a1.5 1.5 0 0 0 1.5-1.5V14" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "camera": '<path d="M4 8.5A2.5 2.5 0 0 1 6.5 6h1.7l1.2-2h5.2l1.2 2h1.7A2.5 2.5 0 0 1 20 8.5v8A2.5 2.5 0 0 1 17.5 19h-11A2.5 2.5 0 0 1 4 16.5z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/><circle cx="12" cy="12.5" r="3.2" stroke="currentColor" stroke-width="1.8" fill="none"/>',
    "scan": '<path d="M4 9V6.5A2.5 2.5 0 0 1 6.5 4H9M15 4h2.5A2.5 2.5 0 0 1 20 6.5V9M20 15v2.5a2.5 2.5 0 0 1-2.5 2.5H15M9 20H6.5A2.5 2.5 0 0 1 4 17.5V15M8 12h8" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/>',
    "eye": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/><circle cx="12" cy="12" r="3" stroke="currentColor" stroke-width="1.8" fill="none"/>',
    "eye-off": '<path d="M3 3l18 18M10.6 6.1A9.8 9.8 0 0 1 12 6c6 0 9.5 6 9.5 6a17 17 0 0 1-3.2 3.9M6.2 6.9A17 17 0 0 0 2.5 12S6 18 12 18c1.3 0 2.5-.3 3.6-.7" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" stroke="currentColor" stroke-width="1.8" fill="none"/>',
    "folder": '<path d="M3.5 7A2 2 0 0 1 5.5 5h4l2 2h7a2 2 0 0 1 2 2v8.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linejoin="round"/>',
    "globe": '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M3.5 12h17M12 3.5c2.5 2.4 3.8 5.3 3.8 8.5s-1.3 6.1-3.8 8.5c-2.5-2.4-3.8-5.3-3.8-8.5S9.5 5.9 12 3.5z" stroke="currentColor" stroke-width="1.6" fill="none"/>',
    "info": '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M12 11v5M12 7.8v.4" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>',
    "cursor": '<path d="M6 3l12 6.5-5.2 1.8L15 18l-2.6 1.1-2.2-6.6L6 16.5z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="none"/>',
    "rect": '<rect x="4" y="5" width="16" height="14" rx="2" stroke="currentColor" stroke-width="2" fill="none"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="8.2" ry="6.8" stroke="currentColor" stroke-width="2" fill="none"/>',
    "arrow": '<path d="M5 19L19 5M19 5h-7M19 5v7" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "line": '<path d="M5 19L19 5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="5" cy="19" r="1.8" fill="currentColor"/><circle cx="19" cy="5" r="1.8" fill="currentColor"/>',
    "pen": '<path d="M4.5 19.5l1-4.6L16.6 3.8a2 2 0 0 1 2.8 0l.8.8a2 2 0 0 1 0 2.8L9.1 18.5z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="none"/><path d="M14.4 6l3.6 3.6" stroke="currentColor" stroke-width="1.6"/>',
    "text": '<path d="M5 6h14M12 6v13M9 19h6" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/>',
    "number": '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.9" fill="none"/><path d="M10 9.6l2.2-1.6v8M10 16.2h4.4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "mosaic": '<rect x="4" y="4" width="6.2" height="6.2" rx="1" fill="currentColor"/><rect x="13.8" y="13.8" width="6.2" height="6.2" rx="1" fill="currentColor"/><rect x="13.8" y="4" width="6.2" height="6.2" rx="1" stroke="currentColor" stroke-width="1.7" fill="none"/><rect x="4" y="13.8" width="6.2" height="6.2" rx="1" stroke="currentColor" stroke-width="1.7" fill="none"/>',
    "blur": '<circle cx="12" cy="12" r="7.2" stroke="currentColor" stroke-width="1.8" stroke-dasharray="2.4 3.2" fill="none"/><path d="M8.4 12.2a3.6 3.6 0 0 1 7.2 0" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/>',
    "eraser": '<path d="M8.5 19H20M5.2 15.2l8.6-8.6a2 2 0 0 1 2.8 0l2.3 2.3a2 2 0 0 1 0 2.8L12 18.8H9.2z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="none"/><path d="M9.6 10.8l5.3 5.3" stroke="currentColor" stroke-width="1.6"/>',
    "undo": '<path d="M8.5 7.5H4.5v-4M4.8 7.4A8 8 0 1 1 4 15.6" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "redo": '<path d="M15.5 7.5h4v-4M19.2 7.4A8 8 0 1 0 20 15.6" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "save": '<path d="M5 4h11l3 3v13H5z" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" fill="none"/><path d="M8 4v5h7V4M8 20v-6h8v6" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" fill="none"/>',
    "ocr": '<path d="M4 8.5V6a2 2 0 0 1 2-2h2.5M15.5 4H18a2 2 0 0 1 2 2v2.5M20 15.5V18a2 2 0 0 1-2 2h-2.5M8.5 20H6a2 2 0 0 1-2-2v-2.5" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" fill="none"/><path d="M8 9h8M8 12h8M8 15h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/>',
    "aspect": '<path d="M10.6 13.4a4.2 4.2 0 0 0 5.94 0l2.1-2.1a4.2 4.2 0 0 0-5.94-5.94l-1.2 1.2" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/><path d="M13.4 10.6a4.2 4.2 0 0 0-5.94 0l-2.1 2.1a4.2 4.2 0 0 0 5.94 5.94l1.2-1.2" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/>',
    "radius": '<rect x="4.5" y="4.5" width="15" height="15" rx="5.2" stroke="currentColor" stroke-width="1.9" stroke-dasharray="3.2 2.7" fill="none"/>',
    "shadow": '<rect x="8.5" y="3.8" width="11.7" height="11.7" rx="2" stroke="currentColor" stroke-width="1.8" fill="none"/><path d="M4 8.5v9.5a2 2 0 0 0 2 2h10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/><path d="M9.6 10L14.6 15M12.6 10L14.6 12" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" opacity=".55"/>',
    "save-tray": '<path d="M12 4v11M8 11l4 4 4-4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/><path d="M4 16v2.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V16" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/>',
    "select": '<path d="M4.5 3L20.2 10.4L12.7 12.5L16.8 20L13.7 21.5L9.6 14L4.5 17.6Z" fill="currentColor"/>',

}

_icon_cache: dict[tuple, QIcon] = {}


def icon(name: str, color: str, size: int = 18) -> QIcon:
    key = (name, color, size)
    if key in _icon_cache:
        return _icon_cache[key]
    if name == "translate":
        # 直接用系统已安装的字体绘制文本「译」，不内嵌字体文件、不提取字体字形轮廓（规避商业字体字形版权）
        scale = 3
        s = size * scale
        pm = QPixmap(s, s)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        f = QFont(FONT_FAMILY)
        f.setPixelSize(max(6, int(round(s * 0.78))))
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(QRectF(0, -s * 0.02, s, s), Qt.AlignmentFlag.AlignCenter, "译")
        p.end()
        pm.setDevicePixelRatio(scale)
        ic = QIcon(pm)
        _icon_cache[key] = ic
        return ic
    body = _ICON_SVG.get(name, _ICON_SVG["info"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">'
        f'<g color="{color}">{body.replace("currentColor", color)}</g></svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    scale = 3
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    pm.setDevicePixelRatio(scale)
    ic = QIcon(pm)
    _icon_cache[key] = ic
    return ic


def make_logo_pixmap(size: int) -> QPixmap:
    """绿色圆角方块 + 白色「译」，用作应用/托盘图标（不依赖外部文件）。"""
    scale = 3
    s = size * scale
    pm = QPixmap(s, s)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    from PySide6.QtGui import QLinearGradient

    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0.0, QColor("#3CD273"))
    g.setColorAt(1.0, QColor("#1FA555"))
    p.setBrush(g)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.24, s * 0.24)
    f = QFont(FONT_FAMILY)
    f.setPixelSize(int(s * 0.60))
    f.setWeight(QFont.Weight.Bold)
    p.setFont(f)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRectF(0, -s * 0.03, s, s), Qt.AlignmentFlag.AlignCenter, "译")
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def app_icon() -> QIcon:
    ic = QIcon()
    for sz in (16, 20, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(make_logo_pixmap(sz))
    return ic


# ---------------------------------------------------------------- SnowAir 风格下拉框
class _SnowComboPopup(QWidget):
    """与轻雪一致的下拉浮层：整块圆角面板盖住触发框，首行复刻当前值，下面列出其余选项。"""

    picked = Signal(int)
    closed = Signal()
    SH = 1          # 仅留 1px 透明边避免抗锯齿裁切，不画阴影
    HEADER_H = 32
    ROW_H = 32
    GAP = 4
    PAD = 4

    def __init__(self, items, current: int):
        super().__init__(None)
        self.items = list(items)
        self.current = current
        self._order = [i for i in range(len(self.items)) if i != current]
        self._placeholder = not bool(self._order)
        self._hover = -1
        self._hover_header = False
        self._panel_w = 200.0
        self._panel_h = 80.0
        self._panel = QRectF()
        self._header_rect = QRectF()
        self._rects: list[QRectF] = []
        self.setWindowFlags(
            Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        rows = len(self._order) if not self._placeholder else 1
        self._row_count = rows
        self._panel_h = self.HEADER_H + self.PAD + rows * self.ROW_H + max(0, rows - 1) * self.GAP + self.PAD
        self._build_rects()

    def _build_rects(self):
        sh = self.SH
        self._panel = QRectF(sh, sh, self._panel_w, self._panel_h)
        inner = self._panel.adjusted(1, 1, -1, -1)
        self._header_rect = QRectF(inner.left(), inner.top(), inner.width(), self.HEADER_H)
        x = inner.left() + self.PAD
        rw = max(10.0, inner.width() - 2 * self.PAD)
        y = inner.top() + self.HEADER_H + self.PAD
        self._rects = []
        for _ in range(self._row_count):
            self._rects.append(QRectF(x, y, rw, self.ROW_H))
            y += self.ROW_H + self.GAP

    def open_for(self, combo: QWidget):
        self._panel_w = float(max(120, combo.width()))
        self._build_rects()
        self.setFixedSize(int(self._panel_w + 2 * self.SH), int(self._panel_h + 2 * self.SH))
        gp = combo.mapToGlobal(QPoint(0, 0))
        scr = QGuiApplication.screenAt(gp) or QGuiApplication.primaryScreen()
        avail = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        x = gp.x()
        y = gp.y()
        if x + self.width() > avail.right() + 1:
            x = avail.right() + 1 - self.width()
        if y + self.height() > avail.bottom() + 1:
            y = max(avail.top(), avail.bottom() + 1 - self.height())
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def _option_at(self, pos: QPoint) -> int:
        for k, r in enumerate(self._rects):
            if r.contains(pos):
                return k
        return -1

    def mouseMoveEvent(self, e):
        pos = e.position()
        oh = self._header_rect.contains(pos)
        k = self._option_at(pos)
        if oh != self._hover_header or k != self._hover:
            self._hover_header = oh
            self._hover = k
            self.update()
        self.setCursor(Qt.CursorShape.PointingHandCursor if (oh or k >= 0) else Qt.CursorShape.ArrowCursor)

    def leaveEvent(self, e):
        if self._hover != -1 or self._hover_header:
            self._hover = -1
            self._hover_header = False
            self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            self.close()
            return
        pos = e.position()
        if self._header_rect.contains(pos):
            self.close()
            return
        k = self._option_at(pos)
        if k >= 0 and not self._placeholder:
            self.picked.emit(self._order[k])
        self.close()

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.close()
        elif k == Qt.Key.Key_Down:
            if self._order:
                self._hover = (self._hover + 1) % len(self._order) if self._hover >= 0 else 0
                self.update()
        elif k == Qt.Key.Key_Up:
            if self._order:
                self._hover = (self._hover - 1) % len(self._order) if self._hover >= 0 else len(self._order) - 1
                self.update()

    def closeEvent(self, e):
        self.closed.emit()
        super().closeEvent(e)

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        panel = self._panel
        # 1px 外环 + 内底
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["field_border"]))
        painter.drawRoundedRect(panel, 8, 8)
        inner = panel.adjusted(1, 1, -1, -1)
        painter.setBrush(QColor(p["card"]))
        painter.drawRoundedRect(inner, 7, 7)

        # 首行（原触发框位置）：选中底色，覆盖触发框
        path = QPainterPath()
        path.addRoundedRect(inner, 7, 7)
        painter.save()
        painter.setClipPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["hover"]))
        painter.drawRect(self._header_rect)
        painter.restore()

        f = QFont(FONT_FAMILY)
        f.setPixelSize(14)
        painter.setFont(f)
        painter.setPen(QColor(p["text"]))
        fm = painter.fontMetrics()
        cur_text = self.items[self.current][0] if 0 <= self.current < len(self.items) else ""
        el = fm.elidedText(cur_text, Qt.TextElideMode.ElideRight, int(self._header_rect.width() - 38))
        painter.drawText(self._header_rect.adjusted(10, 0, -30, 0),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), el)
        pm = icon("chevron-up", p["subtext"], 14).pixmap(14, 14)
        painter.drawPixmap(int(self._header_rect.right() - 25), int(self._header_rect.center().y() - 7), pm)

        f2 = QFont(FONT_FAMILY)
        f2.setPixelSize(14)
        painter.setFont(f2)
        fm2 = painter.fontMetrics()
        for k, r in enumerate(self._rects):
            if self._hover == k and not self._placeholder:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(p["hover"]))
                painter.drawRoundedRect(r, 6, 6)
            if self._placeholder:
                label, col = "无", QColor(p["muted"])
            else:
                label, col = self.items[self._order[k]][0], QColor(p["text"])
            painter.setPen(col)
            el2 = fm2.elidedText(label, Qt.TextElideMode.ElideRight, int(r.width() - 16))
            painter.drawText(r.adjusted(8, 0, -8, 0),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), el2)
        painter.end()


class SnowComboBox(QWidget):
    """设置页下拉选择：外观与交互对齐轻雪（圆角触发框 + 盖住触发框的整块浮层）。"""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[tuple[str, object]] = []
        self._current = -1
        self._hover = False
        self._popup: _SnowComboPopup | None = None
        self._popup_open = False
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

    # ---- QComboBox 兼容子集
    def addItem(self, text: str, userData=None):
        self._items.append((str(text), userData))
        if self._current < 0:
            self._current = 0
        self.update()

    def count(self) -> int:
        return len(self._items)

    def findData(self, data):
        for i, (_, d) in enumerate(self._items):
            if d == data:
                return i
        return -1

    def setCurrentIndex(self, i: int):
        if 0 <= i < len(self._items):
            self._current = i
            self.update()

    def currentIndex(self) -> int:
        return self._current

    def currentData(self):
        if 0 <= self._current < len(self._items):
            return self._items[self._current][1]
        return None

    def currentText(self) -> str:
        if 0 <= self._current < len(self._items):
            return self._items[self._current][0]
        return ""

    # ---- 事件
    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._toggle_popup()
        else:
            super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down, Qt.Key.Key_F4):
            self._toggle_popup()
            e.accept()
            return
        super().keyPressEvent(e)

    def _toggle_popup(self):
        if self._popup is not None:
            self._popup.close()
            return
        if not self._items:
            return
        pop = _SnowComboPopup(self._items, self._current)
        pop.picked.connect(self._on_picked)
        pop.closed.connect(self._on_popup_closed)
        self._popup = pop
        self._popup_open = True
        self.update()
        pop.open_for(self)

    def _on_picked(self, idx: int):
        if idx != self._current:
            self._current = idx
            self.update()
            self.currentIndexChanged.emit(idx)

    def _on_popup_closed(self):
        self._popup = None
        self._popup_open = False
        self.update()

    def closeEvent(self, e):
        if self._popup is not None:
            try:
                self._popup.close()
            except Exception:
                pass
            self._popup = None
        super().closeEvent(e)

    def paintEvent(self, e):
        if self._popup_open:
            return
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        painter.setPen(QPen(QColor(p["field_border"]), 1))
        painter.setBrush(QColor(p["hover"] if self._hover else p["card"]))
        painter.drawRoundedRect(r, 8, 8)
        f = QFont(FONT_FAMILY)
        f.setPixelSize(13)
        painter.setFont(f)
        painter.setPen(QColor(p["text"]))
        fm = painter.fontMetrics()
        el = fm.elidedText(self.currentText(), Qt.TextElideMode.ElideRight, max(10, self.width() - 36))
        painter.drawText(QRectF(10, 0, self.width() - 32, self.height()),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), el)
        pm = icon("chevron-down", p["subtext"], 14).pixmap(14, 14)
        painter.drawPixmap(int(self.width() - 12 - 14), int((self.height() - 14) / 2), pm)
        painter.end()


class _ConfirmTitleBar(QFrame):
    def __init__(self, win, title: str):
        super().__init__(win.frame)
        self._win = win
        self.setFixedHeight(30)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lbl = QLabel(title)
        f = QFont(FONT_FAMILY)
        f.setPixelSize(15)
        f.setWeight(QFont.Weight.DemiBold)
        lbl.setFont(f)
        p = current_palette()
        lbl.setStyleSheet(f"background:transparent;color:{p['text']};")
        lay.addWidget(lbl)
        lay.addStretch(1)
        close_btn = QToolButton()
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip("关闭")
        close_btn.setIcon(icon("close", p["subtext"], 12))
        close_btn.setStyleSheet(
            f"QToolButton{{border:none;background:transparent;border-radius:5px;}}"
            f"QToolButton:hover{{background:{p['hover']};}}"
        )
        close_btn.clicked.connect(win.reject)
        lay.addWidget(close_btn)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            wh = self._win.windowHandle()
            if wh is not None:
                wh.startSystemMove()
                return
        super().mousePressEvent(e)


class ConfirmDialog(QDialog):
    """轻译风格中文确认框。

    修复要点：快捷翻译浮层带 WindowStaysOnTopHint，普通 QMessageBox 没有置顶且 Win32 owner 为空，
    会被压在主浮层下面（模态已禁用主界面却看不到弹窗）。本框同时保证：
    1) 自身带 WindowStaysOnTopHint（进入置顶带）；
    2) 显式绑定 Win32 owner（GWLP_HWNDPARENT），让 Windows 维持“从属窗口在归属窗口之上”；
    3) 显示时强制 raise + 前台激活，并将主浮层保持原状（不调用它的 raise_ 抢 Z 序）。
    """

    def __init__(self, parent=None, title: str = "提示", text: str = "",
                 ok_text: str = "确定", cancel_text: str = "取消", danger: bool = False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._centered_once = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 22)
        outer.setSpacing(0)

        self.frame = QFrame(self)
        self.frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        outer.addWidget(self.frame)

        fl = QVBoxLayout(self.frame)
        fl.setContentsMargins(20, 16, 20, 18)
        fl.setSpacing(0)
        fl.addWidget(_ConfirmTitleBar(self, title))
        fl.addSpacing(8)

        p = current_palette()
        self.msg_lbl = QLabel(text)
        self.msg_lbl.setWordWrap(True)
        self.msg_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.msg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f = QFont(FONT_FAMILY)
        f.setPixelSize(14)
        self.msg_lbl.setFont(f)
        self.msg_lbl.setMinimumWidth(300)
        self.msg_lbl.setMaximumWidth(420)
        self.msg_lbl.setStyleSheet(f"background:transparent;color:{p['text']};")
        fl.addWidget(self.msg_lbl)

        fl.addSpacing(16)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addStretch(1)

        self.cancel_btn = None
        if cancel_text:
            self.cancel_btn = QPushButton(cancel_text)
            self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.cancel_btn.setMinimumHeight(32)
            self.cancel_btn.setStyleSheet(
                f"QPushButton{{background:{p['card']};border:1px solid {p['field_border']};border-radius:7px;"
                f"padding:5px 16px;color:{p['text']};font-size:13px;}}"
                f"QPushButton:hover{{background:{p['hover']};}}"
                f"QPushButton:pressed{{background:{p['field']};}}"
            )
            self.cancel_btn.clicked.connect(self.reject)
            row.addWidget(self.cancel_btn)

        self.ok_btn = QPushButton(ok_text)
        self.ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ok_btn.setMinimumHeight(32)
        bg = "#E5484D" if danger else p["accent"]
        bg_h = "#D4383D" if danger else p["accent_hover"]
        bg_p = "#BC2C31" if danger else p["accent"]
        self.ok_btn.setStyleSheet(
            f"QPushButton{{background:{bg};border:none;border-radius:7px;padding:6px 16px;"
            f"color:#FFFFFF;font-size:13px;font-weight:600;}}"
            f"QPushButton:hover{{background:{bg_h};}}"
            f"QPushButton:pressed{{background:{bg_p};}}"
        )
        self.ok_btn.clicked.connect(self.accept)
        row.addWidget(self.ok_btn)
        fl.addLayout(row)

        if self.cancel_btn is not None:
            self.cancel_btn.setDefault(True)
            self.cancel_btn.setAutoDefault(True)
            self.ok_btn.setDefault(False)
            self.ok_btn.setAutoDefault(False)
        else:
            self.ok_btn.setDefault(True)

    def paintEvent(self, e):
        import math
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        base = QRectF(self.frame.geometry())
        # 柔和外阴影
        steps = 28
        spread = 12.0
        off = 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 1))
        for i in range(1, steps + 1):
            grow = spread * (1.0 - math.sqrt(1.0 - i / steps))
            r = base.adjusted(-grow, -grow + off, grow, grow + off)
            painter.drawRoundedRect(r, 10.0 + grow, 10.0 + grow)
        # 圆角卡片本体
        painter.setPen(QPen(QColor(p["card_border"]), 1))
        painter.setBrush(QColor(p["card"]))
        painter.drawRoundedRect(base, 10.0, 10.0)
        painter.end()

    def _owner_hwnd(self) -> int:
        pw = self.parentWidget()
        if pw is None:
            return 0
        try:
            top = pw.window()
            return int(top.winId()) if top is not None and top.isVisible() else 0
        except Exception:
            return 0

    def _center_on_parent(self):
        pw = self.parentWidget()
        ref = None
        if pw is not None and pw.isVisible():
            ref = pw.frameGeometry()
        if ref is not None and ref.isValid():
            x = ref.center().x() - self.width() // 2
            y = ref.center().y() - self.height() // 2
        else:
            pos = QGuiApplication.primaryScreen().availableGeometry().center() if QGuiApplication.primaryScreen() else self.geometry().center()
            x = pos.x() - self.width() // 2
            y = pos.y() - self.height() // 2
        scr = QGuiApplication.screenAt(QPoint(x + self.width() // 2, y + self.height() // 2)) or QGuiApplication.primaryScreen()
        if scr is not None:
            geo = scr.availableGeometry()
            x = max(geo.left() + 4, min(x, geo.right() - self.width() - 3))
            y = max(geo.top() + 4, min(y, geo.bottom() - self.height() - 3))
        self.move(x, y)

    def _ensure_front(self):
        if not self.isVisible():
            return
        self.raise_()
        try:
            winutil.force_window_front(int(self.winId()), self._owner_hwnd())
        except Exception:
            pass

    def showEvent(self, e):
        super().showEvent(e)
        if not self._centered_once:
            self._centered_once = True
            self.adjustSize()
            self._center_on_parent()
        self._ensure_front()
        QTimer.singleShot(0, self._focus_default_safe)
        QTimer.singleShot(80, self._ensure_front)

    def _focus_default_safe(self):
        if not self.isVisible():
            return
        if self.cancel_btn is not None:
            self.cancel_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.ok_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    @staticmethod
    def confirm(parent, title: str, text: str, ok_text: str = "确定",
                cancel_text: str = "取消", danger: bool = False) -> bool:
        dlg = ConfirmDialog(parent, title, text, ok_text, cancel_text, danger)
        return dlg.exec() == QDialog.DialogCode.Accepted

    @staticmethod
    def alert(parent, title: str, text: str, ok_text: str = "确定") -> None:
        dlg = ConfirmDialog(parent, title, text, ok_text, "", False)
        dlg.exec()
