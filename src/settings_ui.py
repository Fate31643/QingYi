"""设置中心：通用 / 翻译服务 / 划词翻译 / 快捷键 / 关于。"""
from __future__ import annotations

import ctypes
import math
import threading
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen,
)
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QComboBox, QFrame,
    QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

import providers
import winutil
from config import (
    CACHE_DIR, CONFIG, CONFIG_FILE, DEFAULT_CONFIG, LLM_PRESETS, LOCAL_FILE,
    PLUGIN_DIR, PORTABLE, reset_config,
)
from runlog import LOG_DIR
from theme import ConfirmDialog, SnowComboBox, current_palette, icon, make_logo_pixmap

VERSION = "1.0.0"


# ================================================================ 通用小组件
class ToggleSwitch(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(44, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        on = self.isChecked()
        bg = QColor(p["accent"] if on else p["field_border"])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(0, 0, self.width(), self.height(), 12, 12)
        d = 18
        x = self.width() - d - 3 if on else 3
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(x, 3, d, d)
        painter.end()


class Segmented(QWidget):
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str, parent=None):
        super().__init__(parent)
        self._buttons: dict[str, QPushButton] = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for val, label in options:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(30)
            b.setMinimumWidth(74)
            b.setProperty("seg_value", val)
            b.clicked.connect(lambda _=False, v=val: self._choose(v))
            self._group.addButton(b)
            self._buttons[val] = b
            lay.addWidget(b)
        self.set_value(value)
        self._style()

    def _style(self):
        p = current_palette()
        for val, b in self._buttons.items():
            b.setStyleSheet(
                f"QPushButton{{border:1px solid {p['field_border']};border-radius:7px;padding:5px 12px;"
                f"background:{p['field']};color:{p['subtext']};font-size:13px;}}"
                f"QPushButton:hover{{background:{p['hover']};}}"
                f"QPushButton:checked{{background:{p['accent_soft']};border-color:{p['accent']};"
                f"color:{p['accent_text']};font-weight:700;}}"
            )

    def set_value(self, value: str):
        for val, b in self._buttons.items():
            b.setChecked(val == value)

    def value(self) -> str:
        for val, b in self._buttons.items():
            if b.isChecked():
                return val
        return ""

    def _choose(self, val: str):
        self.changed.emit(val)


class HotkeyEdit(QLineEdit):
    committed = Signal(str)

    _SPECIAL = {
        Qt.Key.Key_Space: "Space", Qt.Key.Key_Insert: "Insert", Qt.Key.Key_Delete: "Delete",
        Qt.Key.Key_Home: "Home", Qt.Key.Key_End: "End", Qt.Key.Key_PageUp: "PageUp",
        Qt.Key.Key_PageDown: "PageDown", Qt.Key.Key_Pause: "Pause", Qt.Key.Key_Print: "PrintScreen",
    }

    def __init__(self, value: str, parent=None):
        super().__init__(parent)
        self._value = value
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedWidth(168)
        self.setMinimumHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setText(value)
        self.setToolTip("点击后按下新的组合键；Esc 取消，Backspace 清除")

    def _display(self):
        self.setText(self._value if self._value else "未设置")

    def keyPressEvent(self, e):
        key = e.key()
        mods = e.modifiers()
        if key == Qt.Key.Key_Escape:
            self._display()
            self.clearFocus()
            return
        if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) and mods == Qt.KeyboardModifier.NoModifier:
            self._value = ""
            self.setText("未设置")
            self.clearFocus()
            self.committed.emit("")
            return
        if key in (Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Shift, Qt.Key.Key_Meta,
                   Qt.Key.Key_unknown):
            return
        name = None
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            name = chr(int(key))
        elif Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            name = chr(int(key))
        elif Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
            name = f"F{int(key) - int(Qt.Key.Key_F1) + 1}"
        elif key in self._SPECIAL:
            name = self._SPECIAL[key]
        if not name:
            return
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        win = bool(mods & Qt.KeyboardModifier.MetaModifier)
        is_fkey = name.startswith("F") and name[1:].isdigit()
        if not (ctrl or alt or shift or win) and not is_fkey:
            return
        parts = []
        if ctrl:
            parts.append("Ctrl")
        if alt:
            parts.append("Alt")
        if shift:
            parts.append("Shift")
        if win:
            parts.append("Win")
        parts.append(name)
        self._value = "+".join(parts)
        self.setText(self._value)
        self.clearFocus()
        self.committed.emit(self._value)

    def set_value(self, v: str):
        self._value = v
        self._display()


def _card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(20, 16, 20, 16)
    lay.setSpacing(12)
    if title:
        lbl = QLabel(title)
        lbl.setObjectName("CardTitle")
        lay.addWidget(lbl)
    return card, lay


def _row(title: str, desc: str, widget: QWidget | None = None, wrap: bool = False) -> QWidget:
    w = QWidget()
    w.setStyleSheet("background:transparent;")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(16)
    left = QVBoxLayout()
    left.setSpacing(3)
    t = QLabel(title)
    t.setObjectName("RowTitle")
    left.addWidget(t)
    if desc:
        d = QLabel(desc)
        d.setObjectName("Sub")
        d.setWordWrap(True)
        left.addWidget(d)
    lay.addLayout(left, 1)
    if widget is not None:
        lay.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
    return w


def _divider() -> QFrame:
    f = QFrame()
    f.setObjectName("Divider")
    f.setFrameShape(QFrame.Shape.NoFrame)
    return f


def _label(text: str, name: str = "Sub", wrap: bool = True) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    lbl.setTextFormat(Qt.TextFormat.PlainText)
    return lbl


def _open_dir(path) -> None:
    try:
        from pathlib import Path
        p = Path(path)
        p.mkdir(parents=True, exist_ok=True)
        winutil.open_path(p)
    except Exception:
        pass


def _field(placeholder: str = "", password: bool = False, text: str = "") -> QLineEdit:
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setText(text)
    e.setMinimumHeight(32)
    if password:
        e.setEchoMode(QLineEdit.EchoMode.Password)
    return e


class _EyeAction(QObject):
    """给密码输入框右侧加一个显示/隐藏按钮（以输入框为父对象，避免被回收后点击无效）。"""

    def __init__(self, edit: QLineEdit):
        super().__init__(edit)
        self.edit = edit
        self.action = edit.addAction(icon("eye", current_palette()["muted"], 16), QLineEdit.ActionPosition.TrailingPosition)
        self.action.setToolTip("显示 / 隐藏")
        self.action.triggered.connect(self._toggle)

    def _toggle(self):
        if self.edit.echoMode() == QLineEdit.EchoMode.Password:
            self.edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.action.setIcon(icon("eye-off", current_palette()["subtext"], 16))
        else:
            self.edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.action.setIcon(icon("eye", current_palette()["muted"], 16))


class _Bridge(QObject):
    done = Signal(object)


def run_async(owner, fn, callback):
    bridge = _Bridge(owner)
    if not hasattr(owner, "_workers"):
        owner._workers = set()
    owner._workers.add(bridge)

    def _done(res):
        try:
            owner._workers.discard(bridge)
        except Exception:
            pass
        callback(res)

    bridge.done.connect(_done)

    def work():
        try:
            r = fn()
        except Exception as e:  # noqa
            r = providers.TResult(ok=False, error=f"异常：{e}")
        bridge.done.emit(r)

    threading.Thread(target=work, daemon=True).start()



# ================================================================ 自定义标题栏（无边框、无阴影）
class _WinBtn(QAbstractButton):
    def __init__(self, kind: str, tip: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(46, 38)
        self.setToolTip(tip)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_kind(self, kind: str):
        self.kind = kind
        self.update()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        hovered = self.underMouse()
        is_close = self.kind == "close"
        if hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["danger"] if is_close else p["hover"]))
            painter.drawRoundedRect(2, 3, self.width() - 4, self.height() - 6, 6, 6)
        if is_close and hovered:
            col = QColor("#FFFFFF")
        else:
            col = QColor(p["text"] if hovered else p["subtext"])
        pen = QPen(col, 1.35)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        if self.kind == "min":
            painter.drawLine(int(cx - 5), int(cy), int(cx + 5), int(cy))
        elif self.kind == "max":
            painter.drawRoundedRect(int(cx - 4.5), int(cy - 4.5), 9, 9, 1.2, 1.2)
        elif self.kind == "restore":
            painter.drawRoundedRect(int(cx - 5.5), int(cy - 3.5), 8, 8, 1.2, 1.2)
            painter.drawLine(int(cx - 2.5), int(cy - 3.5), int(cx - 2.5), int(cy - 5.5))
            painter.drawLine(int(cx - 2.5), int(cy - 5.5), int(cx + 4.5), int(cy - 5.5))
            painter.drawLine(int(cx + 4.5), int(cy - 5.5), int(cx + 4.5), int(cy + 1.5))
            painter.drawLine(int(cx + 2.5), int(cy + 1.5), int(cx + 2.5), int(cy - 3.5))
            painter.drawLine(int(cx + 2.5), int(cy - 3.5), int(cx - 3), int(cy - 3.5))
        else:  # close
            painter.drawLine(int(cx - 4.5), int(cy - 4.5), int(cx + 4.5), int(cy + 4.5))
            painter.drawLine(int(cx + 4.5), int(cy - 4.5), int(cx - 4.5), int(cy + 4.5))
        painter.end()


class _TitleBar(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self._win = win
        self.setFixedHeight(38)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 0, 0)
        lay.setSpacing(0)
        title = QLabel("轻译")
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        f = QFont("Microsoft YaHei")
        f.setPixelSize(14)
        f.setWeight(QFont.Weight.DemiBold)
        title.setFont(f)
        title.setStyleSheet(f"color:{current_palette()['subtext']};background:transparent;")
        self._title_lbl = title
        lay.addWidget(title)
        lay.addStretch(1)
        self.btn_min = _WinBtn("min", "最小化")
        self.btn_max = _WinBtn("max", "最大化")
        self.btn_close = _WinBtn("close", "关闭")
        for b in (self.btn_min, self.btn_max, self.btn_close):
            lay.addWidget(b)
        self.btn_min.clicked.connect(lambda: self._win.showMinimized())
        self.btn_max.clicked.connect(self._win.toggle_max)
        self.btn_close.clicked.connect(self._win.close)

    def refresh_theme(self):
        self._title_lbl.setStyleSheet(f"color:{current_palette()['subtext']};background:transparent;")
        self.update()

    def set_max(self, maximized: bool):
        self.btn_max.set_kind("restore" if maximized else "max")
        self.btn_max.setToolTip("还原" if maximized else "最大化")

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, self.width(), self.height() + 12), 9, 9)
        painter.setClipPath(path)
        painter.fillRect(self.rect(), QColor(p["sidebar"]))
        painter.setPen(QPen(QColor(p["card_border"]), 1))
        painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        painter.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self._win._is_maximized:
            wh = self._win.windowHandle()
            if wh is not None:
                wh.startSystemMove()
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._win.toggle_max()
        super().mouseDoubleClickEvent(e)


# ================================================================ 设置窗口
class SettingsWindow(QWidget):
    def __init__(self, controller):
        super().__init__(None)
        self.controller = controller
        self._workers: set = set()
        self._is_maximized = False
        self._normal_geo = None
        self.setObjectName("SettingsRoot")
        self.setWindowTitle("轻译")
        self.setWindowIcon(controller.app_icon)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(940, 700)
        self.setMinimumSize(880, 620)

        # 预留外圈自绘阴影空间（阴影随窗口自身绘制，不受下拉弹窗抢焦点影响）
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 24)
        outer.setSpacing(0)
        self._outer_layout = outer
        self.frame = QWidget(self)
        self.frame.setObjectName("SettingsFrame")
        fl = QVBoxLayout(self.frame)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        outer.addWidget(self.frame)
        self.title_bar = _TitleBar(self)
        fl.addWidget(self.title_bar)
        body = QWidget()
        body.setObjectName("SettingsBody")
        body.setStyleSheet("QWidget#SettingsBody{background:transparent;}")
        root = QHBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        fl.addWidget(body, 1)

        # 侧栏
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(200)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(16, 22, 16, 16)
        sl.setSpacing(4)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(make_logo_pixmap(34))
        logo.setFixedSize(36, 36)
        logo.setScaledContents(True)
        brand.addWidget(logo)
        bt = QVBoxLayout()
        bt.setSpacing(1)
        t1 = QLabel("轻译")
        t1.setObjectName("AppTitle")
        t2 = QLabel("QingYi Translate")
        t2.setObjectName("AppSub")
        bt.addWidget(t1)
        bt.addWidget(t2)
        brand.addLayout(bt)
        brand.addStretch(1)
        sl.addLayout(brand)
        sl.addSpacing(22)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self._nav_btns: list[QPushButton] = []
        for idx, (name, _) in enumerate(self.PAGES):
            b = QPushButton(name)
            b.setObjectName("NavBtn")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=idx: self.switch_page(i))
            self.nav_group.addButton(b)
            self._nav_btns.append(b)
            sl.addWidget(b)
        sl.addStretch(1)
        ver = QLabel(f"轻译 v{VERSION}")
        ver.setObjectName("Muted")
        sl.addWidget(ver)
        root.addWidget(side)

        # 内容
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.current_index = 0
        self.build_pages()

    PAGES = [
        ("通用", ""),
        ("翻译服务", ""),
        ("划词翻译", ""),
        ("快捷键", ""),
        ("关于", ""),
    ]

    # ---------------------------------------------------------------- 页面构建
    def build_pages(self):
        while self.stack.count():
            w = self.stack.widget(0)
            self.stack.removeWidget(w)
            w.deleteLater()
        self._page_common()
        self._page_services()
        self._page_selection()
        self._page_hotkeys()
        self._page_about()
        try:
            self.title_bar.refresh_theme()
        except Exception:
            pass
        if 0 <= self.current_index < len(self._nav_btns):
            self._nav_btns[self.current_index].setChecked(True)
        self.stack.setCurrentIndex(self.current_index)

    def switch_page(self, idx: int):
        self.current_index = idx
        self.stack.setCurrentIndex(idx)

    def _new_page(self, title: str, desc: str) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}"
                             "QScrollArea > QWidget > QWidget{background:transparent;}")
        inner = QWidget()
        inner.setStyleSheet("background:transparent;")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(30, 26, 30, 26)
        lay.setSpacing(14)
        t = QLabel(title)
        t.setObjectName("PageTitle")
        lay.addWidget(t)
        if desc:
            d = QLabel(desc)
            d.setObjectName("PageDesc")
            d.setWordWrap(True)
            lay.addWidget(d)
            lay.addSpacing(2)
        scroll.setWidget(inner)
        return scroll, lay

    # ================================================================ 通用
    def _page_common(self):
        page, lay = self._new_page("通用", "外观、托盘与开机启动")

        # 外观
        card, cl = _card("外观")
        theme = CONFIG.get("theme", "system")
        seg = Segmented([("system", "跟随系统"), ("light", "浅色"), ("dark", "深色")], theme)

        def on_theme(v):
            CONFIG.set("theme", v)
            self.controller.apply_theme()

        seg.changed.connect(on_theme)
        cl.addWidget(_row("主题", "跟随系统会在 Windows 切换深浅色时自动变化", seg))
        lay.addWidget(card)

        # 托盘
        card, cl = _card("托盘")
        combo = SnowComboBox()
        combo.setFixedWidth(200)
        for val, label in (
            ("settings", "打开设置"),
            ("quick", "打开快捷翻译"),
            ("selection_toggle", "开关划词翻译"),
            ("screenshot", "截图"),
            ("none", "无操作"),
        ):
            combo.addItem(label, val)
        i = combo.findData(CONFIG.get("tray_click", "screenshot"))
        combo.setCurrentIndex(i if i >= 0 else 0)
        combo.currentIndexChanged.connect(lambda: (CONFIG.set("tray_click", combo.currentData()),
                                                   self.controller.refresh_tray_menu()))
        cl.addWidget(_row("单击托盘图标", "右键托盘菜单：打开快捷翻译 / 启用划词翻译 / 截图 / 翻译引擎（微软、百度、大模型三选一）/ 设置 / 退出", combo))
        lay.addWidget(card)

        # 启动
        card, cl = _card("启动")
        auto = ToggleSwitch()
        auto.setChecked(bool(CONFIG.get("auto_start", False)))
        status = QLabel("")
        status.setObjectName("Muted")

        def on_auto(on: bool):
            ok, err = winutil.set_autostart(on)
            if not ok:
                auto.blockSignals(True)
                auto.setChecked(not on)
                auto.blockSignals(False)
                status.setText(err)
                return
            CONFIG.set("auto_start", on)
            status.setText("已开启：登录 Windows 后在托盘自动运行" if on else "已关闭开机自启")

        auto.toggled.connect(on_auto)
        row = _row("开机自启", "登录 Windows 后自动在托盘待命（写入当前用户启动项，不需要管理员权限）", auto)
        cl.addWidget(row)
        cl.addWidget(status)
        if not getattr(__import__("sys"), "frozen", False):
            status.setText("当前为源码运行，打包为 exe 后才能注册开机自启")
        lay.addWidget(card)
        lay.addStretch(1)
        self.stack.addWidget(page)

    # ================================================================ 翻译服务
    def _page_services(self):
        page, lay = self._new_page("翻译服务", "选择默认引擎；微软免费使用，百度与大模型使用你自己的额度。")

        # 默认服务
        card, cl = _card("默认翻译服务")
        combo = SnowComboBox()
        combo.setFixedWidth(330)
        self._provider_combo = combo
        for pid in providers.PROVIDER_ORDER:
            name, desc = providers.PROVIDERS[pid]
            combo.addItem(f"{name}　·　{desc}", pid)
        cur = CONFIG.get("default_provider", "microsoft")
        i = combo.findData(cur)
        combo.setCurrentIndex(i if i >= 0 else 0)
        cl.addWidget(_row("翻译引擎", "划词翻译、快捷翻译、截图翻译共用这个设置", combo))

        test_row = QWidget()
        test_row.setStyleSheet("background:transparent;")
        tr = QHBoxLayout(test_row)
        tr.setContentsMargins(0, 0, 0, 0)
        tr.setSpacing(10)
        self.svc_status = QLabel("")
        self.svc_status.setObjectName("Sub")
        tr.addWidget(self.svc_status, 1)
        btn_test = QPushButton("测试当前服务")
        btn_test.setObjectName("Ghost")
        btn_test.setCursor(Qt.CursorShape.PointingHandCursor)
        tr.addWidget(btn_test)
        cl.addWidget(test_row)

        def on_provider():
            pid = combo.currentData()
            CONFIG.set("default_provider", pid)
            self.controller.on_provider_changed()
            self.svc_status.setText(f"已选择：{providers.provider_label(pid)}")

        combo.currentIndexChanged.connect(lambda _: on_provider())

        def do_test():
            pid = combo.currentData()
            self.svc_status.setText(f"正在测试「{providers.provider_label(pid)}」…")
            btn_test.setEnabled(False)

            def done(res):
                try:
                    btn_test.setEnabled(True)
                except RuntimeError:
                    return
                if res.ok:
                    self.svc_status.setText(f"测试通过：Hello, world! → {res.text}（{providers.provider_label(pid)}）")
                else:
                    self.svc_status.setText(f"测试失败：{res.error or '未知错误'}")

            run_async(self, lambda: providers.test_provider(pid), done)

        btn_test.clicked.connect(do_test)
        lay.addWidget(card)

        # 百度
        card, cl = _card("百度翻译开放平台")
        hint = _label("使用你自己的 AppID 与密钥调用百度通用翻译 API（标准版）。[仅选中「百度翻译开放平台」时调用]",
                      "Sub")
        cl.addWidget(hint)
        b = CONFIG.get("baidu", {})
        dlg = QWidget()
        dlg.setStyleSheet("background:transparent;")
        form = QHBoxLayout(dlg)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(12)
        ed_appid = _field("AppID", text=b.get("appid", ""))
        ed_secret = _field("密钥", password=True, text=b.get("secret", ""))
        _EyeAction(ed_secret)
        form.addWidget(ed_appid, 1)
        form.addWidget(ed_secret, 1)
        cl.addWidget(dlg)
        link = QPushButton("前往百度翻译开放平台申请 AppID / 密钥 →")
        link.setObjectName("Link")
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        link.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        link.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://fanyi-api.baidu.com/")))
        cl.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
        st_baidu = QLabel("")
        st_baidu.setObjectName("Sub")
        st_baidu.setWordWrap(True)
        cl.addWidget(st_baidu)

        def save_baidu():
            CONFIG.set("baidu", {"appid": ed_appid.text().strip(), "secret": ed_secret.text().strip()})

        ed_appid.editingFinished.connect(save_baidu)
        ed_secret.editingFinished.connect(save_baidu)

        def test_baidu():
            save_baidu()
            st_baidu.setText("正在测试百度翻译…")
            run_async(self, lambda: providers.test_provider("baidu"),
                      lambda res: self._set_status_label(st_baidu, res, "百度翻译"))

        lay.addWidget(card)

        # 大模型
        card, cl = _card("大模型 API（OpenAI 兼容）")
        llm = CONFIG.get("llm", {})
        cl.addWidget(_label("兼容 OpenAI Chat Completions 协议的接口：DeepSeek、通义千问、智谱、Kimi、硅基流动、OpenAI、本地 Ollama 等。", "Sub"))
        chips = QWidget()
        chips.setStyleSheet("background:transparent;")
        chl = QHBoxLayout(chips)
        chl.setContentsMargins(0, 0, 0, 0)
        chl.setSpacing(6)
        ed_base = _field("https://api.deepseek.com/v1", text=llm.get("base_url", ""))
        ed_key = _field("sk-…", password=True, text=llm.get("api_key", ""))
        _EyeAction(ed_key)
        ed_model = _field("deepseek-chat", text=llm.get("model", ""))
        ed_prompt = QPlainTextEdit()
        ed_prompt.setPlainText(llm.get("system_prompt", ""))
        ed_prompt.setFixedHeight(64)
        ed_prompt.setStyleSheet("QPlainTextEdit{font-size:13px;}")

        for pid, (label, url, model) in LLM_PRESETS.items():
            b = QPushButton(label)
            b.setObjectName("Chip")
            b.setCursor(Qt.CursorShape.PointingHandCursor)

            def fill(_=False, u=url, m=model, pid=pid):
                ed_base.setText(u)
                ed_model.setText(m)
                save_llm(pid)

            b.clicked.connect(fill)
            chl.addWidget(b)
        chl.addStretch(1)
        cl.addWidget(chips)

        grid = QWidget()
        grid.setStyleSheet("background:transparent;")
        gl = QHBoxLayout(grid)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(12)
        gl.addWidget(ed_base, 2)
        gl.addWidget(ed_key, 2)
        gl.addWidget(ed_model, 1)
        cl.addWidget(grid)
        lbl_p = _label("系统提示词", "Muted")
        cl.addWidget(lbl_p)
        cl.addWidget(ed_prompt)
        st_llm = QLabel("")
        st_llm.setObjectName("Sub")
        st_llm.setWordWrap(True)
        cl.addWidget(st_llm)

        def save_llm(preset: str | None = None):
            cur_llm = dict(CONFIG.get("llm", {}))
            cur_llm.update({
                "base_url": ed_base.text().strip(),
                "api_key": ed_key.text().strip(),
                "model": ed_model.text().strip(),
                "system_prompt": ed_prompt.toPlainText().strip(),
            })
            if preset:
                cur_llm["preset"] = preset
            CONFIG.set("llm", cur_llm)

        for ed in (ed_base, ed_key, ed_model):
            ed.editingFinished.connect(lambda: save_llm())
        ed_prompt.installEventFilter(self)
        ed_prompt.setProperty("save_cb", True)
        self._llm_saver = lambda: save_llm()

        def test_llm():
            save_llm()
            st_llm.setText("正在测试大模型 API…")
            run_async(self, lambda: providers.test_provider("llm"),
                      lambda res: self._set_status_label(st_llm, res, "大模型"))
        rowt = QWidget()
        rowt.setStyleSheet("background:transparent;")
        rtl = QHBoxLayout(rowt)
        rtl.setContentsMargins(0, 0, 0, 0)
        rtl.addStretch(1)
        btn_llm = QPushButton("测试大模型连接")
        btn_llm.setObjectName("Ghost")
        btn_llm.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_llm.clicked.connect(test_llm)
        rtl.addWidget(btn_llm)
        cl.addWidget(rowt)
        lay.addWidget(card)

        # 回退规则
        card, cl = _card("回退规则")
        cl.addWidget(_label(
            "微软翻译为免费引擎，无需密钥；百度翻译开放平台与大模型 API 消耗你的额度，"
            "只在被选为默认服务时调用，失败会直接提示原因，不会静默回退到其他服务。",
            "Sub",
        ))
        lay.addWidget(card)
        lay.addStretch(1)
        self.stack.addWidget(page)

    def _set_status_label(self, lbl: QLabel, res, name: str):
        try:
            if res.ok:
                lbl.setText(f"测试通过：Hello, world! → {res.text}（{name}）")
            else:
                lbl.setText(f"测试失败：{res.error or '未知错误'}")
        except RuntimeError:
            pass

    def eventFilter(self, obj, e):
        # 提示词编辑框失焦时保存
        try:
            from PySide6.QtCore import QEvent
            if obj is not None and obj.property("save_cb") and e.type() == QEvent.Type.FocusOut:
                saver = getattr(self, "_llm_saver", None)
                if saver:
                    saver()
        except Exception:
            pass
        return super().eventFilter(obj, e)

    # ================================================================ 划词翻译
    def _page_selection(self):
        page, lay = self._new_page("划词翻译", "在任何程序里选中文字后，旁边浮出「翻译」与「复制」两个图标。")

        card, cl = _card("划词翻译")
        sw = ToggleSwitch()
        sw.setChecked(bool(CONFIG.get("selection.enabled", True)))
        sw.toggled.connect(lambda v: (CONFIG.set("selection.enabled", v), self.controller.on_selection_changed()))
        cl.addWidget(_row("启用划词翻译", "关闭后仍可用快捷键呼出快捷翻译与截图翻译", sw))
        lay.addWidget(card)

        card, cl = _card("触发方式")
        sel = CONFIG.get("selection", {})
        sw_drag = ToggleSwitch()
        sw_drag.setChecked(bool(sel.get("drag", True)))
        sw_drag.toggled.connect(lambda v: self._save_sel("drag", v))
        cl.addWidget(_row("拖动鼠标划选", "按住左键拖选一段文字后松开，立即出现图标", sw_drag))
        cl.addWidget(_divider())
        sw_dbl = ToggleSwitch()
        sw_dbl.setChecked(bool(sel.get("double_click", True)))
        sw_dbl.toggled.connect(lambda v: self._save_sel("double_click", v))
        cl.addWidget(_row("双击选词", "在单词或句子上双击（或三击选段）后出现图标", sw_dbl))
        lay.addWidget(card)

        card, cl = _card("交互说明")
        for line in (
            "· 两个图标：默认均为黑色且大小相近——「译」执行翻译，右侧叠框复制图标把选中的文字复制到剪贴板；鼠标悬停在图标上时变为主题绿色。",
            "· 翻译弹窗只显示译文，不显示原文；点击弹窗外的任意位置或按 Esc 收起。",
            "· 优先通过 Windows 无障碍接口读取选区，不改动剪贴板；浏览器等不支持的程序会临时模拟 Ctrl+C 读取，并恢复你原有的剪贴板文本。",
            "· 终端窗口（cmd / PowerShell / Windows Terminal 等）不会模拟 Ctrl+C，避免中断正在运行的程序；如需翻译终端文字，请用截图翻译或快捷翻译。",
        ):
            cl.addWidget(_label(line, "Sub"))
        lay.addWidget(card)
        lay.addStretch(1)
        self.stack.addWidget(page)

    def _save_sel(self, key: str, val: bool):
        sel = dict(CONFIG.get("selection", {}))
        sel[key] = val
        CONFIG.set("selection", sel)
        self.controller.on_selection_changed()

    # ================================================================ 快捷键
    HK_ROWS = [
        ("screenshot", "截图", "框选屏幕区域 → 标注 / 复制 / 保存 / 贴图 / 识别 / 翻译"),
        ("quick_translate", "快捷翻译", "呼出 / 收起快捷翻译浮层，并自动翻译当前选中的文字"),
        ("screenshot_translate", "截图翻译", "框选屏幕区域 → 识别文字 → 翻译为译文"),
        ("screenshot_ocr", "截图识字", "框选屏幕区域 → 仅识别并提取文字"),
        ("selection_toggle", "划词翻译开关", "在开启 / 关闭划词翻译之间切换（与右键托盘菜单「启用划词翻译」同步）"),
    ]

    def _page_hotkeys(self):
        page, lay = self._new_page("快捷键", "全局热键在任何程序中生效。点击输入框后直接按下新的组合键；点右侧「删除」清除该项快捷键。")

        card, cl = _card("全局热键")
        hk = CONFIG.get("hotkeys", {})
        self._hk_edits: dict[str, HotkeyEdit] = {}
        for key, title, desc in self.HK_ROWS:
            ed = HotkeyEdit(hk.get(key, ""))
            ed.committed.connect(lambda val, k=key: self._on_hotkey_changed(k, val))
            self._hk_edits[key] = ed

            right = QWidget()
            right.setStyleSheet("background:transparent;")
            rl = QHBoxLayout(right)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(8)
            rl.addWidget(ed)
            btn_del = QPushButton("删除")
            btn_del.setObjectName("Ghost")
            btn_del.setFixedSize(64, 32)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setToolTip(f"清除「{title}」快捷键（也可在输入框按 Backspace / Delete）")
            btn_del.clicked.connect(lambda _=False, k=key, t=title, e=ed: self._on_clear_hotkey(k, e, t))
            rl.addWidget(btn_del)

            cl.addWidget(_row(title, desc, right))
        status = QLabel("")
        status.setObjectName("Sub")
        status.setWordWrap(True)
        cl.addWidget(status)
        self._hk_status = status

        def reset_defaults():
            defaults = DEFAULT_CONFIG["hotkeys"]
            CONFIG.set("hotkeys", dict(defaults))
            ok_flag, fails = self.controller.reload_hotkeys()
            for k, ed in self._hk_edits.items():
                ed.set_value(defaults.get(k, ""))
            status.setText("已恢复默认快捷键" + (("；以下热键注册失败：" + "、".join(fails)) if fails else ""))

        btn = QPushButton("恢复默认")
        btn.setObjectName("Ghost")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(reset_defaults)
        rowr = QWidget()
        rowr.setLayout(QHBoxLayout())
        rowr.layout().setContentsMargins(0, 0, 0, 0)
        rowr.layout().addStretch(1)
        rowr.layout().addWidget(btn)
        cl.addWidget(rowr)
        lay.addWidget(card)

        card, cl = _card("说明")
        cl.addWidget(_label("· 热键冲突（被其他软件占用或与本软件其它热键重复）时不会保存，并恢复为修改前的设置。", "Sub"))
        cl.addWidget(_label("· 点「删除」（或在输入框按 Backspace / Delete）可清除该项快捷键，显示「未设置」，不再绑定全局按键。", "Sub"))
        cl.addWidget(_label("· 默认：截图 F1，快捷翻译 Alt+C，截图翻译 Alt+X，截图识字 Alt+S，划词翻译开关 Alt+Q。", "Sub"))
        lay.addWidget(card)
        lay.addStretch(1)
        self.stack.addWidget(page)

    def _on_clear_hotkey(self, key: str, ed: "HotkeyEdit", title: str):
        ed.set_value("")
        self._on_hotkey_changed(key, "", ok_text=f"已清除「{title}」的快捷键")

    def _on_hotkey_changed(self, key: str, val: str, ok_text: str = "已保存并生效"):
        old = dict(CONFIG.get("hotkeys", {}))
        new = dict(old)
        new[key] = val
        val_norm = (val or "").strip().upper()
        if val_norm:
            titles = {k: t for k, t, _ in self.HK_ROWS}
            for other_k, other_v in new.items():
                if other_k != key and str(other_v or "").strip().upper() == val_norm:
                    if key in self._hk_edits:
                        self._hk_edits[key].set_value(old.get(key, ""))
                    self._hk_status.setText(f"未保存：{val} 已被「{titles.get(other_k, other_k)}」使用，请换一个组合键")
                    return
        CONFIG.set("hotkeys", new)
        ok, fails = self.controller.reload_hotkeys()
        if not ok:
            CONFIG.set("hotkeys", old)
            self.controller.reload_hotkeys()
            for k, ed in self._hk_edits.items():
                ed.set_value(old.get(k, ""))
            self._hk_status.setText("保存失败：" + "；".join(fails))
        else:
            self._hk_status.setText(ok_text)

    # ================================================================ 关于
    def _page_about(self):
        page, lay = self._new_page("关于", "")
        head = QWidget()
        head.setStyleSheet("background:transparent;")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 6)
        hl.setSpacing(14)
        logo = QLabel()
        logo.setPixmap(make_logo_pixmap(52))
        logo.setFixedSize(56, 56)
        logo.setScaledContents(True)
        hl.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(2)
        t = QLabel("轻译")
        f = QFont("Microsoft YaHei")
        f.setPixelSize(23)
        f.setWeight(QFont.Weight.Bold)
        t.setFont(f)
        col.addWidget(t)
        sub = QLabel(f"版本 {VERSION}　·　轻量划词 / 快捷 / 截图翻译工具")
        sub.setObjectName("Sub")
        col.addWidget(sub)
        hl.addLayout(col, 1)
        lay.addWidget(head)

        card, cl = _card("数据与配置")
        mode_txt = "便携模式（使用程序目录下的 config.json）" if PORTABLE else "标准模式（配置存用户目录，程序单文件可分发）"
        cl.addWidget(_label(
            f"{mode_txt}\n"
            f"用户设置：{CONFIG_FILE}\n"
            f"翻译历史：{LOCAL_FILE}（仅快捷翻译记录，最多100个会话；划词与截图翻译不记历史）\n"
            f"缓存目录：{CACHE_DIR}（仅界面下拉箭头小图标，不含截图或译文）\n"
            f"截图文件：仅手动点「保存」时写入你选择的目录（默认 图片\\轻译；完成复制与翻译不落盘）\n"
            f"日志目录：{LOG_DIR}\n"
            f"离线识别组件：已内置，首次识别时自动释放至 {PLUGIN_DIR}",
            "Sub",
        ))
        row = QWidget()
        row.setStyleSheet("background:transparent;")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        b_open = QPushButton("打开配置目录")
        b_open.setObjectName("Ghost")
        b_open.setCursor(Qt.CursorShape.PointingHandCursor)
        b_open.clicked.connect(lambda: _open_dir(CONFIG_FILE.parent))
        b_log = QPushButton("打开日志目录")
        b_log.setObjectName("Ghost")
        b_log.setCursor(Qt.CursorShape.PointingHandCursor)
        b_log.clicked.connect(lambda: _open_dir(LOG_DIR))
        b_cache = QPushButton("打开缓存目录")
        b_cache.setObjectName("Ghost")
        b_cache.setCursor(Qt.CursorShape.PointingHandCursor)
        b_cache.setToolTip("打开缓存文件夹（历史文件 local.json 位于「打开配置目录」文件夹内）")
        b_cache.clicked.connect(lambda: _open_dir(CACHE_DIR))
        b_reset = QPushButton("重置配置")
        b_reset.setObjectName("Danger")
        b_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        b_reset.clicked.connect(self._reset_config)
        rl.addWidget(b_open)
        rl.addWidget(b_log)
        rl.addWidget(b_cache)
        rl.addWidget(b_reset)
        rl.addStretch(1)
        cl.addWidget(row)
        lay.addWidget(card)

        card, cl = _card("第三方组件与致谢")
        cl.addWidget(_label(
            "· 交互与功能参考 SnowAir（作者：CM-idea，https://github.com/CM-idea/SnowAir，开源许可：Apache License 2.0）："
            "快捷翻译浮层、翻译历史、全局热键、托盘与主题；截图的框选/窗口高亮/信息条/放大镜/工具栏外观、"
            "识别与翻译的扫描动效、原图覆盖翻译及 HDR 抓屏色调映射（ScreenCapture.cpp，另基于 MIT 许可的 xland ScreenCapture）亦参考其设计。\n"
            "· 划词按钮与划词弹窗感谢 manggo（作者：Pylogmon，https://manggo.pylogmon.cn）的交互设计。\n"
            "· 一并致谢 MyGo 界面框架（作者：egoist，MIT 许可，https://github.com/egoist/mygo ，参考版本 v1.0.0-beta.15）——manggo 即基于它构建。\n"
            "· 离线 OCR（内嵌组件）：lw.PPOCR.C 推理引擎（MIT 许可）与 PaddleOCR PP-OCRv6 模型及字典（Apache License 2.0 许可）；"
            "本机离线识别，不上传图片。\n"
            "· 界面框架：PySide6 / Shiboken6 与 Qt 6（6.12.1，LGPL-3.0 许可，以独立动态链接库 DLL 形式随包加载，未静态链接进主程序；"
            "附带的软件渲染库 Mesa3D 为 MIT 许可）。\n"
            "· 图标与字体：全部界面图标为代码自绘几何矢量；Logo 图形由思源黑体 Noto Sans SC Bold（SIL OFL 1.1，© Adobe）离线生成位图，"
            "程序内不含任何字体文件；界面字体运行时调用系统已装字体（Microsoft YaHei 等）渲染。\n"
            "· 运行环境：Python 3.13 运行时（PSF License 2.0）与 OpenSSL 3（Apache License 2.0），以及标准库附带组件 "
            "Expat、libffi（MIT）、bzip2 与 Unicode 数据（各自宽松许可）。\n"
            "· 图像与系统接口库：Pillow 13.0.0（MIT-CMU 许可，含 libwebp、lcms2、libavif、FreeType 等捆绑 C 库许可）、"
            "comtypes（MIT 许可，含 UIA 生成代码）、olefile（BSD 许可）。\n"
            "· 打包运行时辅助：PyInstaller 运行钩子（Apache-2.0，引导程序依其 Bootloader Exception 嵌入）及 "
            "setuptools 等辅助库（MIT / BSD / PSF 许可）。\n"
            "· 微软翻译：Bing 翻译网页接口，免费无需密钥；百度翻译开放平台与大模型 API 使用你填写的密钥直接请求对应服务。",
            "Sub",
        ))
        lic_row = QHBoxLayout()
        lic_row.setContentsMargins(0, 4, 0, 0)
        lic_row.setSpacing(10)
        b_lic = QPushButton("查看完整许可文本")
        b_lic.setObjectName("Ghost")
        b_lic.setCursor(Qt.CursorShape.PointingHandCursor)
        b_lic.setToolTip("查看随程序附带的全部第三方版权声明与许可证全文")
        b_lic.clicked.connect(self._show_licenses)
        lic_row.addWidget(b_lic)
        lic_row.addWidget(_label("包含上述组件的版权行与许可证原文，可保存为独立文件。", "Sub"), 1)
        cl.addLayout(lic_row)
        cl.addWidget(_label("本软件不收集、不上传任何文本与图片；联网仅发生在你主动翻译且使用在线引擎时。", "Sub"))
        lay.addWidget(card)
        lay.addStretch(1)
        self.stack.addWidget(page)

    def _show_licenses(self):
        """弹窗展示内嵌在程序中的第三方许可全文（THIRD_PARTY_LICENSES.txt）。"""
        lic_file = winutil.bundled_path("licenses/THIRD_PARTY_LICENSES.txt")
        if not lic_file.is_file():
            alt = winutil.exe_dir() / "licenses" / "THIRD_PARTY_LICENSES.txt"
            if alt.is_file():
                lic_file = alt
        try:
            content = lic_file.read_text(encoding="utf-8-sig")
        except Exception as e:
            content = f"未能读取内嵌许可声明文件（{lic_file}）：{e}"

        dlg = QDialog(self)
        dlg.setWindowTitle("第三方组件许可文本")
        dlg.setModal(True)
        dlg.resize(880, 640)
        p = current_palette()
        dlg.setStyleSheet(
            f"QDialog{{background:{p['bg']};}}"
            f"QPlainTextEdit{{background:{p['card']};color:{p['text']};border:1px solid {p['field_border']};"
            f"border-radius:8px;padding:8px;font-size:12px;}}"
            f"QLabel{{color:{p['subtext']};background:transparent;}}"
        )
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        lay.addWidget(_label(f"共 {len(content):,} 字符。以下为随程序附带的全部第三方版权声明与许可证原文：", "Sub"))

        ed = QPlainTextEdit()
        ed.setReadOnly(True)
        ed.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        f = QFont("Consolas")
        f.setPixelSize(13)
        f.setStyleHint(QFont.StyleHint.TypeWriter)
        ed.setFont(f)
        ed.setPlainText(content)
        lay.addWidget(ed, 1)

        status = QLabel("")
        status.setWordWrap(True)
        lay.addWidget(status)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)

        btn_save = QPushButton("保存副本…")
        btn_save.setObjectName("Ghost")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)

        def save_copy():
            target, _ = QFileDialog.getSaveFileName(
                dlg, "保存第三方许可声明文件",
                str(Path.home() / "Documents" / "THIRD_PARTY_LICENSES.txt"),
                "文本文件 (*.txt);;所有文件 (*)",
            )
            if not target:
                return
            try:
                Path(target).write_text(content, encoding="utf-8")
                status.setText(f"已保存到：{target}")
            except Exception as e:
                status.setText(f"保存失败：{e}")

        btn_save.clicked.connect(save_copy)
        row.addWidget(btn_save)

        btn_copy = QPushButton("复制全部")
        btn_copy.setObjectName("Ghost")
        btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)

        def copy_all():
            QApplication.clipboard().setText(content)
            btn_copy.setText("已复制")
            QTimer.singleShot(1200, lambda: btn_copy.setText("复制全部"))

        btn_copy.clicked.connect(copy_all)
        row.addWidget(btn_copy)

        btn_close = QPushButton("关闭")
        btn_close.setObjectName("Primary")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(dlg.accept)
        row.addWidget(btn_close)
        lay.addLayout(row)
        dlg.exec()

    def _reset_config(self):
        ok_go = ConfirmDialog.confirm(
            self, "重置配置", "将恢复所有设置为默认值（翻译历史不会删除），确定继续吗？",
            ok_text="重置", cancel_text="取消", danger=True,
        )
        if not ok_go:
            return
        ok, err = reset_config()
        if not ok:
            ConfirmDialog.alert(self, "重置配置失败", f"未能写入配置文件：{CONFIG_FILE}\n原因：{err}")
            return
        winutil.set_autostart(bool(CONFIG.get("auto_start", False)))
        self.controller.apply_theme()
        self.controller.reload_hotkeys()
        self.controller.on_provider_changed()
        self.controller.on_selection_changed()
        self.build_pages()

    # ---------------------------------------------------------------- 显示
    def show_page(self, idx: int = 0):
        self.current_index = max(0, min(idx, self.stack.count() - 1))
        self._reload_values()
        if 0 <= self.current_index < len(self._nav_btns):
            self._nav_btns[self.current_index].setChecked(True)
        self.stack.setCurrentIndex(self.current_index)

    def _reload_values(self):
        self.build_pages()

    def _apply_max_geometry(self):
        scr = QGuiApplication.screenAt(self.geometry().center()) or self.screen() or QGuiApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else None
        if geo is not None:
            self.setGeometry(geo)

    def _sync_max_style(self):
        self.setProperty("maxed", "true" if self._is_maximized else "false")
        self._outer_layout.setContentsMargins(0, 0, 0, 0) if self._is_maximized else self._outer_layout.setContentsMargins(18, 16, 18, 24)
        st = self.style()
        if st is not None:
            st.unpolish(self)
            st.polish(self)
            st.unpolish(self.frame)
            st.polish(self.frame)
        self.frame.update()
        self.update()

    def paintEvent(self, e):
        if self._is_maximized:
            return  # 最大化铺满工作区，不画外圈阴影
        # 自绘外圈柔和投影：淡且平滑衰减，不依赖系统焦点，下拉弹窗打开时也不会消失
        pa = QPainter(self)
        pa.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        base = QRectF(self.frame.geometry())
        steps = 44
        spread = 16.0
        off = 2.0
        # 每层 1/255 不透明度：由内向外按二次曲线稀疏分布，叠加后形成平滑渐隐
        pa.setPen(Qt.PenStyle.NoPen)
        pa.setBrush(QColor(0, 0, 0, 1))
        for i in range(1, steps + 1):
            frac = i / steps
            grow = spread * (1.0 - math.sqrt(1.0 - frac))
            r = base.adjusted(-grow, -grow + off, grow, grow + off)
            pa.drawRoundedRect(r, 10.0 + grow, 10.0 + grow)
        pa.end()

    def toggle_max(self):
        if self._is_maximized:
            self._is_maximized = False
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self._sync_max_style()
            if self._normal_geo is not None and self._normal_geo.isValid():
                self.setGeometry(self._normal_geo)
            else:
                self.resize(940, 700)
            self.title_bar.set_max(False)
        else:
            self._normal_geo = QRect(self.geometry())
            self._is_maximized = True
            self._sync_max_style()
            self._apply_max_geometry()
            self.title_bar.set_max(True)
        self.title_bar.update()

    def nativeEvent(self, eventType, message):
        try:
            if bytes(eventType) == b"windows_generic_MSG" and not self._is_maximized:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == 0x0084:  # WM_NCHITTEST
                    # lParam 是物理像素，Qt 几何是逻辑像素，需按 DPR 换算
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    dpr = float(self.devicePixelRatioF() or 1.0)
                    tl = self.frame.mapToGlobal(QPoint(0, 0))
                    left = round(tl.x() * dpr)
                    top = round(tl.y() * dpr)
                    w = round(self.frame.width() * dpr)
                    h = round(self.frame.height() * dpr)
                    r = max(4, round(6 * dpr))
                    lx, ly = x - left, y - top
                    # 阴影透明区不拦截点击
                    if lx < -r or lx > w + r or ly < -r or ly > h + r:
                        return True, -1  # HTTRANSPARENT
                    near_l = -r <= lx < r
                    near_r = w - r <= lx <= w + r
                    near_t = -r <= ly < r
                    near_b = h - r <= ly <= h + r
                    if near_l and near_t:
                        return True, 13
                    if near_r and near_t:
                        return True, 14
                    if near_l and near_b:
                        return True, 16
                    if near_r and near_b:
                        return True, 17
                    if near_l:
                        return True, 10
                    if near_r:
                        return True, 11
                    if near_t:
                        return True, 12
                    if near_b:
                        return True, 15
        except Exception:
            pass
        return super().nativeEvent(eventType, message)

    def present(self, page: int = 0):
        self.show_page(page)
        self.setWindowState((self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        self.show()
        if self._is_maximized:
            # 已最大化时重新唤出仍保持铺满工作区，不 showNormal 退回普通尺寸
            self._sync_max_style()
            self._apply_max_geometry()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        e.ignore()
        self.hide()
        self.controller.on_settings_closed()
