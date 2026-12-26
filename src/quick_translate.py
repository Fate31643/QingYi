"""快捷翻译浮层（Alt+C）：语言选择、消息区、输入框、翻译历史侧栏、窗口固定。"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import (
    QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal,
)
from PySide6.QtGui import (
    QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen, QTextOption,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizeGrip, QTextEdit, QToolButton, QVBoxLayout,
    QWidget,
)

import selection
import winutil
from config import CONFIG, HISTORY, LLM_PRESETS  # noqa: F401
from providers import LANGS, PROVIDER_ORDER, PROVIDERS, TARGET_LANGS, TRequest, provider_label, translate_text
from theme import ConfirmDialog, RoundMenu, current_palette, icon, make_logo_pixmap, polish_combo

SW_MAX = 5000


class ChatInput(QTextEdit):
    sig_submit = Signal()
    sig_escape = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setPlaceholderText("请输入要翻译的文本，回车发送…")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(64)
        self.setStyleSheet("QTextEdit{background:transparent;border:none;padding:0;font-size:15px;}")

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.ShiftModifier):
            e.accept()
            self.sig_submit.emit()
            return
        if e.key() == Qt.Key.Key_Escape:
            self.sig_escape.emit()
            return
        super().keyPressEvent(e)


class Panel(QFrame):
    """圆角卡片面板（自绘背景）。"""

    def __init__(self, radius=14, parent=None):
        super().__init__(parent)
        self.radius = radius
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(p["card_border"]), 1))
        painter.setBrush(QColor(p["card"]))
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), self.radius, self.radius)
        painter.end()


class InputCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(p["field_border"]), 1))
        painter.setBrush(QColor(p["field"]))
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 14, 14)
        painter.end()


class SessionItem(QFrame):
    clicked = Signal(str)
    delete_clicked = Signal(str)

    def __init__(self, session: dict, active: bool, parent=None):
        super().__init__(parent)
        self.sid = session["id"]
        self.active = active
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 4, 7)
        lay.setSpacing(4)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title_lbl = QLabel()
        self.title_lbl.setStyleSheet("background:transparent;font-size:13px;")
        self.time_lbl = QLabel()
        self.time_lbl.setStyleSheet("background:transparent;font-size:11px;")
        col.addWidget(self.title_lbl)
        col.addWidget(self.time_lbl)
        lay.addLayout(col, 1)
        self.del_btn = QToolButton()
        self.del_btn.setFixedSize(20, 20)
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setToolTip("删除这条记录")
        self.del_btn.clicked.connect(lambda: self.delete_clicked.emit(self.sid))
        lay.addWidget(self.del_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.refresh(session, active)

    def refresh(self, session: dict, active: bool):
        self.active = active
        p = current_palette()
        title = session.get("title") or "未命名翻译"
        fm = QFontMetrics(self.title_lbl.font())
        self.title_lbl.setText(fm.elidedText(title, Qt.TextElideMode.ElideRight, 132))
        self.title_lbl.setStyleSheet(
            f"background:transparent;font-size:13px;color:{p['text']};font-weight:{600 if active else 400};"
        )
        ts = session.get("ts") or 0
        lt = time.localtime(ts / 1000)
        now = time.localtime()
        if (lt.tm_year, lt.tm_yday) == (now.tm_year, now.tm_yday):
            txt = time.strftime("%H:%M", lt)
        else:
            txt = time.strftime("%m-%d %H:%M", lt)
        self.time_lbl.setText(txt)
        self.time_lbl.setStyleSheet(f"background:transparent;font-size:11px;color:{p['muted']};")
        self.del_btn.setIcon(icon("trash", p["muted"], 13))
        self.del_btn.setStyleSheet(
            "QToolButton{border:none;background:transparent;border-radius:4px;}"
            f"QToolButton:hover{{background:{p['danger_soft']};}}"
        )
        self.setStyleSheet("")
        self.update()

    def paintEvent(self, e):
        p = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.active:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["accent_soft"]))
            painter.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 8, 8)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.sid)


class QuickTranslateWindow(QWidget):
    sig_done = Signal(int, object)   # token, (session, msg dict, lbl, meta)

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMinimumSize(382, 440)
        self.resize(382, 540)
        self._edge_px = 8

        self._noactivate = True
        self._token = 0
        self._pending: dict[int, tuple] = {}
        self._prev_fg = 0
        self._drag_off = None
        self._last_sel_token = 0
        self._sessions_items: dict[str, SessionItem] = {}
        self._closing_to_tray = False
        self.session: dict = HISTORY.new_session()
        self._msg_widgets: dict[str, dict] = {}
        self._bubbles_area: QWidget | None = None

        self.sig_done.connect(self._on_done)
        self.sig_auto_text.connect(self._on_auto_text)
        self._build_ui()
        self._init_langs()
        self._apply_pin_icon()
        self.refresh_theme()
        self._update_empty_state()
        # 尺寸拖拽手柄
        self.grip = QSizeGrip(self.main_panel)
        self.grip.setFixedSize(16, 16)
        self.grip.setStyleSheet("background:transparent;")
        # 未固定时检测窗口外的全局鼠标点击（无激活窗口收不到 WindowDeactivate）
        self._outside_timer = QTimer(self)
        self._outside_timer.setInterval(20)
        self._outside_timer.timeout.connect(self._check_outside_click)
        self._btn_prev = (False, False)

    # ================================================================ UI 构建
    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # ---------------- 主面板
        self.main_panel = Panel(14)
        self.main_panel.setMinimumWidth(360)
        ml = QVBoxLayout(self.main_panel)
        ml.setContentsMargins(16, 8, 16, 14)
        ml.setSpacing(0)

        # 标题栏
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(4)
        self.logo_lbl = QLabel()
        self.logo_lbl.setPixmap(make_logo_pixmap(20))
        self.logo_lbl.setFixedSize(20, 20)
        self.logo_lbl.setScaledContents(True)
        self.title_lbl = QLabel("轻译")
        f = QFont("Microsoft YaHei")
        f.setPixelSize(14)
        f.setWeight(QFont.Weight.DemiBold)
        self.title_lbl.setFont(f)
        title_row.addWidget(self.logo_lbl)
        title_row.addWidget(self.title_lbl)
        title_row.addStretch(1)
        self.btn_history = self._icon_btn("history", "翻译历史")
        self.btn_pin = self._icon_btn("pin", "固定窗口")
        self.btn_close = self._icon_btn("close", "关闭")
        self.btn_history.clicked.connect(self.toggle_history)
        self.btn_pin.clicked.connect(self.toggle_pin)
        self.btn_close.clicked.connect(self.hide)
        title_row.addWidget(self.btn_history)
        title_row.addWidget(self.btn_pin)
        title_row.addWidget(self.btn_close)
        ml.addLayout(title_row)
        ml.addSpacing(2)

        # 语言行
        lang_row = QHBoxLayout()
        lang_row.setContentsMargins(0, 0, 0, 0)
        lang_row.setSpacing(4)
        self.cmb_src = QComboBox()
        self.cmb_tgt = QComboBox()
        for c in (self.cmb_src, self.cmb_tgt):
            c.setCursor(Qt.CursorShape.PointingHandCursor)
            c.setMinimumHeight(32)
            c.setMaxVisibleItems(14)
            polish_combo(c)
        self.btn_swap = QToolButton()
        self.btn_swap.setFixedSize(32, 30)
        self.btn_swap.setIconSize(QSize(18, 18))
        self.btn_swap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_swap.setToolTip("交换语言")
        self.btn_swap.clicked.connect(self.swap_langs)
        lang_row.addWidget(self.cmb_src, 1)
        lang_row.addWidget(self.btn_swap)
        lang_row.addWidget(self.cmb_tgt, 1)
        ml.addLayout(lang_row)
        ml.addSpacing(4)

        # 消息区
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self.scroll.viewport().setStyleSheet("background:transparent;")
        self.msg_wrap = QWidget()
        self.msg_wrap.setStyleSheet("background:transparent;")
        self.msg_layout = QVBoxLayout(self.msg_wrap)
        self.msg_layout.setContentsMargins(0, 8, 2, 8)
        self.msg_layout.setSpacing(10)
        self.msg_layout.addStretch(1)
        self.scroll.setWidget(self.msg_wrap)
        ml.addWidget(self.scroll, 1)

        # 空态提示（叠在消息区上）
        self.empty_lbl = QLabel("输入文本开始翻译吧~", self.main_panel)
        f2 = QFont("Microsoft YaHei")
        f2.setPixelSize(20)
        f2.setWeight(QFont.Weight.DemiBold)
        self.empty_lbl.setFont(f2)
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        # 输入区
        self.input_card = InputCard()
        il = QVBoxLayout(self.input_card)
        il.setContentsMargins(12, 10, 10, 8)
        il.setSpacing(4)
        self.input = ChatInput()
        self.input.sig_submit.connect(self.submit_from_input)
        self.input.sig_escape.connect(self._on_escape)
        self.input.textChanged.connect(self._on_input_changed)
        self.input.installEventFilter(self)
        self.input.viewport().installEventFilter(self)
        il.addWidget(self.input)
        tool_row = QHBoxLayout()
        tool_row.setContentsMargins(0, 0, 0, 0)
        tool_row.setSpacing(6)
        self.btn_provider = QPushButton()
        self.btn_provider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_provider.setFlat(True)
        self.btn_provider.setToolTip("切换翻译服务")
        self.btn_provider.clicked.connect(self._show_provider_menu)
        tool_row.addWidget(self.btn_provider)
        tool_row.addStretch(1)
        self.count_lbl = QLabel("0 / 5000")
        tool_row.addWidget(self.count_lbl)
        self.btn_send = QToolButton()
        self.btn_send.setFixedSize(32, 32)
        self.btn_send.setIconSize(QSize(17, 17))
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.setToolTip("翻译（Enter）")
        self.btn_send.clicked.connect(self.submit_from_input)
        tool_row.addWidget(self.btn_send)
        il.addLayout(tool_row)
        ml.addWidget(self.input_card)

        root.addWidget(self.main_panel, 1)

        # ---------------- 历史侧栏
        self.hist_panel = Panel(14)
        self.hist_panel.setFixedWidth(180)
        hl = QVBoxLayout(self.hist_panel)
        hl.setContentsMargins(12, 12, 12, 12)
        hl.setSpacing(8)
        hh = QHBoxLayout()
        hh.setContentsMargins(2, 0, 0, 0)
        self.hist_title = QLabel("翻译历史")
        fh = QFont("Microsoft YaHei")
        fh.setPixelSize(14)
        fh.setWeight(QFont.Weight.DemiBold)
        self.hist_title.setFont(fh)
        hh.addWidget(self.hist_title)
        hh.addStretch(1)
        self.btn_clear_hist = QPushButton("清空")
        self.btn_clear_hist.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_hist.clicked.connect(self.clear_history)
        hh.addWidget(self.btn_clear_hist)
        hl.addLayout(hh)
        self.btn_new = QPushButton("＋  新建翻译")
        self.btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new.setFixedHeight(34)
        self.btn_new.clicked.connect(self.new_session_ui)
        hl.addWidget(self.btn_new)
        self.hist_scroll = QScrollArea()
        self.hist_scroll.setWidgetResizable(True)
        self.hist_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.hist_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.hist_scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self.hist_scroll.viewport().setStyleSheet("background:transparent;")
        self.hist_wrap = QWidget()
        self.hist_wrap.setStyleSheet("background:transparent;")
        self.hist_layout = QVBoxLayout(self.hist_wrap)
        self.hist_layout.setContentsMargins(0, 0, 0, 0)
        self.hist_layout.setSpacing(4)
        self.hist_layout.addStretch(1)
        self.hist_scroll.setWidget(self.hist_wrap)
        hl.addWidget(self.hist_scroll, 1)
        self.hist_panel.hide()
        root.addWidget(self.hist_panel, 0)

        self._rebuild_provider_btn()

    def _icon_btn(self, name: str, tip: str) -> QToolButton:
        b = QToolButton()
        b.setFixedSize(28, 28)
        b.setIconSize(QSize(16, 16))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tip)
        b.setProperty("icon_name", name)
        return b

    def _style_icon_btns(self):
        p = current_palette()
        for b in (self.btn_history, self.btn_pin, self.btn_close, self.btn_swap):
            name = b.property("icon_name") or ("swap" if b is self.btn_swap else "")
            color = p["subtext"]
            sticky = b is self.btn_pin and bool(CONFIG.get("quick.pinned", False))
            if sticky:
                color = p["accent_text"]
            b.setIcon(icon(name, color, 17 if b is not self.btn_swap else 18))
            if b is self.btn_pin:
                b.setToolTip("取消固定（当前已固定，点击外部不收起）" if sticky else "固定窗口（点击外部不收起）")
            if b is self.btn_pin and sticky:
                b.setStyleSheet(
                    f"QToolButton{{border:none;border-radius:6px;background:{p['accent_soft']};}}"
                    f"QToolButton:hover{{background:{p['accent_soft']};}}"
                )
            else:
                b.setStyleSheet(
                    "QToolButton{border:none;border-radius:6px;background:transparent;}"
                    f"QToolButton:hover{{background:{p['hover']};}}"
                )

    def _rebuild_provider_btn(self):
        p = current_palette()
        prov = CONFIG.get("default_provider", "microsoft")
        self.btn_provider.setText(provider_label(prov))
        self.btn_provider.setStyleSheet(
            f"QPushButton{{border:none;background:transparent;color:{p['subtext']};font-size:12px;padding:2px 2px;text-align:left;}}"
            f"QPushButton:hover{{color:{p['accent_text']};}}"
        )
        self.count_lbl.setStyleSheet(f"color:{p['muted']};font-size:12px;background:transparent;")
        self.btn_send.setIcon(icon("send", "#FFFFFF", 17))
        self.btn_send.setStyleSheet(
            f"QToolButton{{border:none;border-radius:16px;background:{p['accent']};}}"
            f"QToolButton:hover{{background:{p['accent_hover']};}}"
            f"QToolButton:disabled{{background:{p['field_border']};}}"
        )
        self.btn_send.setEnabled(True)
        # 标题栏按钮
        self._style_icon_btns()

    def refresh_theme(self):
        p = current_palette()
        self._rebuild_provider_btn()
        f = QFont("Microsoft YaHei")
        f.setPixelSize(14)
        f.setWeight(QFont.Weight.DemiBold)
        self.title_lbl.setFont(f)
        self.title_lbl.setStyleSheet(f"color:{p['text']};background:transparent;")
        self.empty_lbl.setStyleSheet(f"color:{p['text']};background:transparent;")
        for c in (self.cmb_src, self.cmb_tgt):
            c.setStyleSheet(
                f"QComboBox{{background:transparent;border:none;border-radius:7px;padding:4px 22px 4px 8px;font-size:14px;color:{p['text']};}}"
                f"QComboBox:hover{{background:{p['hover']};}}"
                f"QComboBox::drop-down{{border:none;width:20px;}}"
                f"QComboBox QAbstractItemView{{background:transparent;border:none;padding:4px;outline:none;selection-background-color:{p['accent_soft']};selection-color:{p['accent_text']};}}"
            )
        self.input.setStyleSheet(
            f"QTextEdit{{background:transparent;border:none;padding:0;font-size:15px;color:{p['text']};}}"
            f"QTextEdit::placeholder{{color:{p['muted']};}}"
        )
        self.input.viewport().setStyleSheet(f"background:transparent;color:{p['text']};")
        self.hist_title.setStyleSheet(f"color:{p['text']};background:transparent;")
        self.btn_clear_hist.setStyleSheet(
            f"QPushButton{{border:none;background:transparent;color:{p['subtext']};font-size:12px;padding:2px 2px;}}"
            f"QPushButton:hover{{color:{p['accent_text']};}}"
        )
        self.btn_new.setStyleSheet(
            f"QPushButton{{background:{p['field']};border:none;border-radius:8px;font-size:13px;color:{p['subtext']};}}"
            f"QPushButton:hover{{background:{p['accent_soft']};color:{p['accent_text']};}}"
        )
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}"
                                  f"QScrollBar:vertical{{width:5px;background:transparent;margin:2px 0;}}"
                                  f"QScrollBar::handle:vertical{{background:{p['field_border']};border-radius:2px;min-height:24px;}}"
                                  "QScrollBar::add-line,QScrollBar::sub-line{height:0;}")
        self.hist_scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            f"QScrollBar:vertical{{width:5px;background:transparent;margin:2px 0;}}"
            f"QScrollBar::handle:vertical{{background:{p['field_border']};border-radius:2px;min-height:24px;}}"
            "QScrollBar::add-line,QScrollBar::sub-line{height:0;}"
        )
        self.update()
        self._rebuild_messages()

    # ================================================================ 语言选择
    def _init_langs(self):
        self.cmb_src.blockSignals(True)
        self.cmb_tgt.blockSignals(True)
        self.cmb_src.clear()
        self.cmb_tgt.clear()
        for code, label in LANGS:
            self.cmb_src.addItem(label, code)
        for code, label in TARGET_LANGS:
            self.cmb_tgt.addItem(label, code)
        src = CONFIG.get("source_lang", "auto")
        tgt = CONFIG.get("target_lang", "auto")
        i = self.cmb_src.findData(src)
        self.cmb_src.setCurrentIndex(i if i >= 0 else 0)
        j = self.cmb_tgt.findData(tgt)
        self.cmb_tgt.setCurrentIndex(j if j >= 0 else 0)
        self.cmb_src.blockSignals(False)
        self.cmb_tgt.blockSignals(False)
        self.cmb_src.currentIndexChanged.connect(self._lang_changed)
        self.cmb_tgt.currentIndexChanged.connect(self._lang_changed)

    def _lang_changed(self):
        CONFIG.set("source_lang", self.cmb_src.currentData() or "auto")
        CONFIG.set("target_lang", self.cmb_tgt.currentData() or "auto")

    def swap_langs(self):
        s = self.cmb_src.currentData() or "auto"
        t = self.cmb_tgt.currentData() or "auto"
        # 双向互换：目标列里的「自动」映射回源列的「自动」
        new_s = t
        new_t = s
        i = self.cmb_src.findData(new_s)
        j = self.cmb_tgt.findData(new_t)
        if i < 0 or j < 0:
            return
        self.cmb_src.blockSignals(True)
        self.cmb_tgt.blockSignals(True)
        self.cmb_src.setCurrentIndex(i)
        self.cmb_tgt.setCurrentIndex(j)
        self.cmb_src.blockSignals(False)
        self.cmb_tgt.blockSignals(False)
        self._lang_changed()

    # ================================================================ 消息区
    def _clear_msg_layout(self):
        while self.msg_layout.count() > 1:
            item = self.msg_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._msg_widgets.clear()

    def _add_row_widget(self, w: QWidget):
        # 插到末尾 stretch 之前
        self.msg_layout.insertWidget(self.msg_layout.count() - 1, w)

    def _update_empty_state(self):
        has = bool(self.session.get("messages")) or bool(self._pending)
        self.empty_lbl.setVisible(not has)
        # 空态标签覆盖在消息区中心
        if not has:
            QTimer.singleShot(0, self._place_empty_label)

    def _place_empty_label(self):
        p = self.scroll.mapTo(self.main_panel, self.scroll.rect().topLeft())
        self.empty_lbl.setGeometry(p.x(), p.y(), self.scroll.width(), self.scroll.height())
        self.empty_lbl.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_empty_label()
        self._position_grip()

    def _position_grip(self):
        if hasattr(self, "grip"):
            self.grip.move(self.main_panel.width() - 18, self.main_panel.height() - 18)
            self.grip.raise_()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self._position_grip)

    def _bubble_width(self, text: str, fm: QFontMetrics, max_w: int) -> int:
        longest = 0
        for line in text.split("\n"):
            longest = max(longest, fm.horizontalAdvance(line))
        return int(min(max_w, max(36, longest + 4)))

    def _make_bubble(self, text: str, kind: str, align_right: bool) -> tuple[QWidget, QLabel]:
        p = current_palette()
        row = QWidget()
        row.setStyleSheet("background:transparent;")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.TextFormat.PlainText)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f = QFont("Microsoft YaHei")
        f.setPixelSize(14)
        lbl.setFont(f)
        max_text_w = 292
        fm = QFontMetrics(f)
        lbl.setFixedWidth(self._bubble_width(text, fm, max_text_w) + 24)
        if kind == "src":
            lbl.setStyleSheet(
                f"background:{p['bubble_src']};color:{p['text']};border-radius:12px;padding:8px 12px;font-size:14px;"
            )
            rl.addStretch(1)
            rl.addWidget(lbl)
        elif kind == "dst":
            lbl.setStyleSheet(
                f"background:{p['bubble_dst']};color:{p['text']};border-radius:12px;padding:9px 12px;font-size:15px;"
            )
            rl.addWidget(lbl)
            rl.addStretch(1)
        elif kind == "loading":
            lbl.setStyleSheet(
                f"background:{p['bubble_dst']};color:{p['muted']};border-radius:12px;padding:9px 12px;font-size:14px;"
            )
            rl.addWidget(lbl)
            rl.addStretch(1)
        else:  # error
            lbl.setStyleSheet(
                f"background:{p['bubble_err']};color:{p['danger']};border-radius:12px;padding:9px 12px;font-size:14px;"
            )
            rl.addWidget(lbl)
            rl.addStretch(1)
        return row, lbl

    def _add_round(self, src_text: str, dst_text: str | None, kind: str, provider: str = "",
                   show_copy: bool = True) -> tuple[QLabel, QLabel, QWidget]:
        """在消息区追加一轮（原文 + 译文气泡）。返回译文气泡、meta 标签与整轮容器。"""
        p = current_palette()
        wrap = QWidget()
        wrap.setStyleSheet("background:transparent;")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(6)
        src_row, _ = self._make_bubble(src_text, "src", True)
        wl.addWidget(src_row)
        dst_row, dst_lbl = self._make_bubble(dst_text if dst_text is not None else "翻译中…", kind, False)
        wl.addWidget(dst_row)
        meta_row = QWidget()
        meta_row.setStyleSheet("background:transparent;")
        mlay = QHBoxLayout(meta_row)
        mlay.setContentsMargins(4, 0, 0, 0)
        mlay.setSpacing(8)
        meta_lbl = QLabel(provider)
        meta_lbl.setStyleSheet(f"color:{p['muted']};font-size:11px;background:transparent;")
        mlay.addWidget(meta_lbl)
        copy_lbl = QLabel(f'<span style="color:{p["muted"]};">复制</span>')
        copy_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_lbl.setStyleSheet("font-size:11px;background:transparent;")
        copy_lbl.setToolTip("复制译文")
        mlay.addWidget(copy_lbl)
        mlay.addStretch(1)
        meta_row.setVisible(show_copy and kind not in ("loading",))
        if kind in ("loading", "error"):
            copy_lbl.hide()
        wl.addWidget(meta_row)
        self._add_row_widget(wrap)

        def do_copy(*_):
            t = dst_lbl.text()
            if t:
                winutil.clipboard_set_text(t)
                copy_lbl.setText(f'<span style="color:{p["accent_text"]};">已复制</span>')
                QTimer.singleShot(1200, lambda: self._restore_copy_lbl(copy_lbl))

        copy_lbl.mousePressEvent = do_copy
        return dst_lbl, meta_lbl, wrap

    def _restore_copy_lbl(self, lbl: QLabel):
        try:
            p = current_palette()
            lbl.setText(f'<span style="color:{p["muted"]};">复制</span>')
        except Exception:
            pass

    def _rebuild_messages(self):
        self._clear_msg_layout()
        for msg in self.session.get("messages", []):
            kind = "dst" if msg.get("ok") else "error"
            if msg.get("ok"):
                text = msg.get("dst", "")
                prov = msg.get("provider", "")
                label = provider_label(prov) if prov and prov != "—" else "原文即目标语言"
            else:
                text = msg.get("error") or msg.get("dst") or "翻译失败"
                prov = msg.get("provider", "")
                label = provider_label(prov) if prov else ""
            dst_lbl, meta_lbl, wrap = self._add_round(msg.get("src", ""), text, kind, label, bool(msg.get("ok")))
            self._msg_widgets[msg.get("id", "")] = {"lbl": dst_lbl, "meta": meta_lbl, "wrap": wrap}
        self._update_empty_state()
        QTimer.singleShot(0, self._scroll_to_bottom)

    def _scroll_to_bottom(self):
        sb = self.scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    # ================================================================ 翻译流程
    def submit_from_input(self):
        text = self.input.toPlainText().strip()
        if not text:
            return
        self.input.clear()
        self.submit(text)

    def submit(self, text: str):
        text = text.strip()
        if not text:
            return
        if len(text) > SW_MAX:
            text = text[:SW_MAX]
        src = self.cmb_src.currentData() or "auto"
        tgt = self.cmb_tgt.currentData() or "auto"
        lock = tgt != "auto"
        provider = CONFIG.get("default_provider", "microsoft")
        self._token += 1
        token = self._token
        msg_id = f"m{token}_{int(time.time() * 1000)}"
        dst_lbl, meta_lbl, wrap = self._add_round(text, None, "loading", "", False)
        self._msg_widgets[msg_id] = {"lbl": dst_lbl, "meta": meta_lbl, "wrap": wrap}
        self._pending[token] = (self.session, msg_id, src, tgt, provider, text, wrap, dst_lbl, meta_lbl)
        self._update_empty_state()
        QTimer.singleShot(0, self._scroll_to_bottom)

        def work():
            try:
                res = translate_text(TRequest(text=text, source=src, target=tgt,
                                              lock_target=lock, provider=provider))
            except Exception as e:  # noqa
                from providers import TResult
                res = TResult(ok=False, provider=provider, error=f"翻译异常：{e}")
            self.sig_done.emit(token, res)

        threading.Thread(target=work, daemon=True).start()

    def _on_done(self, token: int, res):
        entry = self._pending.pop(token, None)
        if not entry:
            return
        session, msg_id, src, tgt, provider, text, wrap, dst_lbl, meta_lbl = entry
        p = current_palette()
        # 存入会话
        msg = {
            "id": msg_id, "src": text, "src_lang": src, "tgt_lang": tgt,
            "provider": res.provider or provider, "ts": int(time.time() * 1000),
            "ok": bool(res.ok),
        }
        if res.ok:
            msg["dst"] = res.text
            msg["provider"] = res.provider or provider
        else:
            msg["dst"] = ""
            msg["error"] = res.error or "翻译失败"
        session.setdefault("messages", []).append(msg)
        if not session.get("title"):
            t = text.replace("\n", " ").strip()
            session["title"] = t[:28] + ("…" if len(t) > 28 else "")
        session["ts"] = int(time.time() * 1000)
        HISTORY.add_session(session, front=True)

        # 更新气泡（可能已切走会话，控件已销毁）
        try:
            if res.ok:
                dst_lbl.setStyleSheet(
                    f"background:{p['bubble_dst']};color:{p['text']};border-radius:12px;padding:9px 12px;font-size:15px;"
                )
                dst_lbl.setText(res.text)
                dst_lbl.setFixedWidth(self._bubble_width(res.text, QFontMetrics(dst_lbl.font()), 292) + 24)
                used = msg["provider"]
                meta_lbl.setText(provider_label(used) if used and used != "—" else "原文即目标语言")
                meta_row = meta_lbl.parentWidget()
                if meta_row is not None:
                    meta_row.show()
                    # 让「复制」可用
                    for child in meta_row.findChildren(QLabel):
                        if child is not meta_lbl:
                            child.show()
            else:
                dst_lbl.setStyleSheet(
                    f"background:{p['bubble_err']};color:{p['danger']};border-radius:12px;padding:9px 12px;font-size:14px;"
                )
                dst_lbl.setText(res.error or "翻译失败")
                dst_lbl.setFixedWidth(self._bubble_width(dst_lbl.text(), QFontMetrics(dst_lbl.font()), 292) + 24)
                meta_lbl.setText(provider_label(msg["provider"]))
                meta_row = meta_lbl.parentWidget()
                if meta_row is not None:
                    meta_row.show()
                    for child in meta_row.findChildren(QLabel):
                        if child is not meta_lbl:
                            child.hide()
        except RuntimeError:
            pass
        self._update_empty_state()
        if self.session.get("id") == session.get("id"):
            QTimer.singleShot(0, self._scroll_to_bottom)
        if self.hist_panel.isVisible():
            self._refresh_history_list()

    # ================================================================ 历史侧栏
    def toggle_history(self):
        opening = not self.hist_panel.isVisible()
        scr = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else None
        if opening:
            w_extra = 190
            new_w = self.width() + w_extra
            x = self.x()
            if geo and x + new_w > geo.right() - 4:
                x = max(geo.left() + 4, x - w_extra)
            self.hist_panel.show()
            self.setMinimumWidth(382 + w_extra)
            self.resize(new_w, self.height())
            self.move(x, self.y())
            self._refresh_history_list()
        else:
            w = self.width() - 190
            self.hist_panel.hide()
            self.setMinimumWidth(382)
            self.resize(max(382, w), self.height())
        CONFIG.set("quick.history_open", opening)
        self._position_grip()

    def _refresh_history_list(self):
        while self.hist_layout.count() > 1:
            it = self.hist_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._sessions_items.clear()
        sessions = HISTORY.sessions
        if not sessions:
            empty = QLabel("暂无翻译记录")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            p = current_palette()
            empty.setStyleSheet(f"color:{p['muted']};font-size:12px;padding:24px 0;background:transparent;")
            self.hist_layout.insertWidget(0, empty)
            return
        for s in sessions:
            item = SessionItem(s, s.get("id") == self.session.get("id"))
            item.clicked.connect(self.load_session)
            item.delete_clicked.connect(self.delete_session)
            self._sessions_items[s["id"]] = item
            self.hist_layout.insertWidget(self.hist_layout.count() - 1, item)

    def new_session_ui(self):
        if not self.session.get("messages"):
            # 已经是空会话
            self.input.setFocus()
            return
        self.session = HISTORY.new_session()
        self._clear_msg_layout()
        self._update_empty_state()
        if self.hist_panel.isVisible():
            self._refresh_history_list()
        self.input.clear()
        self.input.setFocus()

    def load_session(self, sid: str):
        s = HISTORY.get(sid)
        if not s:
            return
        self.session = s
        self._rebuild_messages()
        if self.hist_panel.isVisible():
            for k, item in self._sessions_items.items():
                item.refresh(HISTORY.get(k) or s, k == sid)

    def delete_session(self, sid: str):
        if self._pending:
            return
        HISTORY.delete_session(sid)
        if self.session.get("id") == sid:
            self.session = HISTORY.new_session()
            self._clear_msg_layout()
            self._update_empty_state()
        self._refresh_history_list()

    def clear_history(self):
        if not HISTORY.sessions:
            return
        # 不调用 _activate_for_editing / raise_：避免置顶浮层盖到确认框上方或抢前台焦点。
        # 确认框自身已带置顶与 Win32 owner 绑定，且 exec 期间 activeModalWidget 非空，
        # _check_outside_click / _maybe_hide_after_deactivate 会自动忽略，不会收起主浮层。
        ok = ConfirmDialog.confirm(
            self, "清空翻译历史", "确定清空全部翻译历史吗？此操作不可恢复。",
            ok_text="清空", cancel_text="取消", danger=True,
        )
        if ok:
            HISTORY.clear()
            self.session = HISTORY.new_session()
            self._clear_msg_layout()
            self._update_empty_state()
            self._refresh_history_list()

    # ================================================================ 服务切换
    def _show_provider_menu(self):
        self._activate_for_editing(keep_focus=False)
        menu = RoundMenu(self)
        cur = CONFIG.get("default_provider", "microsoft")
        for pid in PROVIDER_ORDER:
            name, desc = PROVIDERS[pid]
            act = menu.addAction(f"{'● ' if pid == cur else '　 '}{name}   {desc}")
            act.setData(pid)
        chosen = menu.exec(self.btn_provider.mapToGlobal(QPoint(-8, -8 - menu.sizeHint().height())))
        if chosen and chosen.data():
            CONFIG.set("default_provider", chosen.data())
            self._rebuild_provider_btn()
            self.sig_provider_changed.emit()

    sig_provider_changed = Signal()

    # ================================================================ 固定 / 显隐
    def _apply_pin_icon(self):
        self._style_icon_btns()

    def toggle_pin(self):
        pinned = not bool(CONFIG.get("quick.pinned", False))
        CONFIG.set("quick.pinned", pinned)
        self._btn_prev = (False, False)
        self._apply_pin_icon()
        self.update()

    def _check_outside_click(self):
        """未固定时：在窗口（及其弹出菜单/下拉框）之外按下鼠标立即收起。"""
        if not self.isVisible():
            self._outside_timer.stop()
            return
        if CONFIG.get("quick.pinned", False):
            self._btn_prev = (False, False)
            return
        lb = bool(winutil.user32.GetAsyncKeyState(0x01) & 0x8001)
        rb = bool(winutil.user32.GetAsyncKeyState(0x02) & 0x8001)
        prev_l, prev_r = self._btn_prev
        self._btn_prev = (lb, rb)
        if not ((lb and not prev_l) or (rb and not prev_r)):
            return
        pos = QCursor.pos()
        if self.frameGeometry().contains(pos):
            return
        pop = QApplication.activePopupWidget()
        if pop is not None and pop.isVisible():
            if pop.frameGeometry().contains(pos):
                return
        if QApplication.activeModalWidget() is not None:
            return
        self.hide()

    def _on_escape(self):
        if not CONFIG.get("quick.pinned", False):
            self.hide()

    def event(self, e):
        if e.type() == QEvent.Type.WindowDeactivate:
            if not CONFIG.get("quick.pinned", False):
                if QApplication.activePopupWidget() is None:
                    QTimer.singleShot(60, self._maybe_hide_after_deactivate)
            else:
                # 固定窗口：失焦后恢复为不抢焦点，避免后续点按钮抢前台
                QTimer.singleShot(0, lambda: self._set_noactivate(True))
        return super().event(e)

    def _maybe_hide_after_deactivate(self):
        if CONFIG.get("quick.pinned", False):
            return
        if QApplication.activePopupWidget() is not None:
            return
        if QApplication.activeModalWidget() is not None:
            return
        if not self.isActiveWindow() and self.isVisible():
            self.hide()

    def _set_noactivate(self, on: bool):
        try:
            hwnd = int(self.winId())
            if on:
                winutil.set_noactivate(hwnd, True)
                self._noactivate = True
            else:
                winutil.set_noactivate(hwnd, False)
                self._noactivate = False
        except Exception:
            pass

    def _activate_for_editing(self, keep_focus: bool = True):
        try:
            hwnd = int(self.winId())
            winutil.set_noactivate(hwnd, False)
            self._noactivate = False
            QApplication.setActiveWindow(self, Qt.ActiveWindowFocusReason)
            winutil.user32.SetForegroundWindow(hwnd)
            self.raise_()
            self.activateWindow()
            if keep_focus:
                self.input.setFocus(Qt.FocusReason.MouseFocusReason)
        except Exception:
            pass

    def eventFilter(self, obj, e):
        if obj in (self.input, self.input.viewport()) and e.type() == QEvent.Type.MouseButtonPress:
            if self._noactivate:
                self._activate_for_editing()
        return super().eventFilter(obj, e)

    def show_near_cursor(self, fresh_session: bool = True):
        """呼出浮层：不抢焦点，尽量贴光标右侧展开。"""
        try:
            self._prev_fg = winutil.user32.GetForegroundWindow()
        except Exception:
            self._prev_fg = 0
        if fresh_session:
            if not self.session.get("messages"):
                self.session = HISTORY.new_session()
            else:
                self.session = HISTORY.new_session()
                self._clear_msg_layout()
                self._update_empty_state()
            self.input.clear()
            self._on_input_changed()
        # 语言 / 服务跟随配置
        for combo, key, table in ((self.cmb_src, "source_lang", LANGS), (self.cmb_tgt, "target_lang", TARGET_LANGS)):
            combo.blockSignals(True)
            i = combo.findData(CONFIG.get(key, "auto"))
            combo.setCurrentIndex(i if i >= 0 else 0)
            combo.blockSignals(False)
        self._rebuild_provider_btn()
        self._apply_pin_icon()
        # 历史侧栏状态
        want_hist = bool(CONFIG.get("quick.history_open", False))
        self.setMinimumWidth(572 if want_hist else 382)
        if want_hist and not self.hist_panel.isVisible():
            self.resize(self.width() + 190, self.height())
            self.hist_panel.show()
            self._refresh_history_list()
        elif not want_hist and self.hist_panel.isVisible():
            self.resize(max(360, self.width() - 190), self.height())
            self.hist_panel.hide()
        # 位置（Qt 逻辑坐标）
        pos = QCursor.pos()
        x, y = pos.x(), pos.y()
        scr = QGuiApplication.screenAt(QPoint(x, y)) or QGuiApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else None
        w, h = self.width(), self.height()
        px, py = x + 14, y + 14
        if geo:
            if px + w > geo.right() - 6:
                px = x - w - 14
            if py + h > geo.bottom() - 6:
                py = geo.bottom() - h - 6
            px = min(max(px, geo.left() + 6), geo.right() - w - 6)
            py = min(max(py, geo.top() + 6), geo.bottom() - h - 6)
        self.move(px, py)
        self.show()
        self.raise_()
        self._set_noactivate(True)
        try:
            winutil.user32.ShowWindow(int(self.winId()), 4)  # SW_SHOWNOACTIVATE
        except Exception:
            pass
        self._place_empty_label()
        self._position_grip()
        self._btn_prev = (False, False)
        self._outside_timer.start()

    def toggle(self):
        if self.isVisible():
            self.hide()
        else:
            self.open_with_selection()

    def open_with_selection(self):
        """打开浮层并尝试读取前台选区自动翻译。"""
        try:
            fg_hwnd, fg_title, fg_class, fg_pid = winutil.get_foreground_info()
        except Exception:
            fg_hwnd, fg_class, fg_pid = 0, "", 0
        self.show_near_cursor(fresh_session=True)
        if not fg_hwnd or fg_pid == os.getpid():
            return
        self._last_sel_token += 1
        tk = self._last_sel_token

        def work():
            text = ""
            try:
                if winutil.user32.GetForegroundWindow() != fg_hwnd:
                    return
                text = selection._capture_selection(fg_hwnd, fg_class)
            except Exception:
                text = ""
            if text and tk == self._last_sel_token:
                self.sig_auto_text.emit(tk, text)

        threading.Thread(target=work, daemon=True).start()

    sig_auto_text = Signal(int, str)

    def _on_auto_text(self, tk: int, text: str):
        if tk != self._last_sel_token or not self.isVisible():
            return
        if self.session.get("messages") or self._pending:
            return
        self.submit(text)

    # ================================================================ 输入框与滚动
    def _on_input_changed(self):
        txt = self.input.toPlainText()
        if len(txt) > SW_MAX:
            self.input.blockSignals(True)
            cur = self.input.textCursor()
            pos = cur.position()
            self.input.setPlainText(txt[:SW_MAX])
            cur = self.input.textCursor()
            cur.setPosition(min(pos, SW_MAX))
            self.input.setTextCursor(cur)
            self.input.blockSignals(False)
            txt = txt[:SW_MAX]
        p = current_palette()
        n = len(txt)
        self.count_lbl.setText(f"{n} / {SW_MAX}")
        color = p["danger"] if n >= SW_MAX else p["muted"]
        self.count_lbl.setStyleSheet(f"color:{color};font-size:12px;background:transparent;")
        # 输入框随文字增高（64 → 96）
        lines = txt.count("\n") + 1
        h = 64 if len(txt) < 36 and lines <= 2 else 86
        if self.input.height() != h:
            self.input.setFixedHeight(h)

    def wheelEvent(self, e):
        # 滚轮根据光标所在区域滚动消息区
        self.scroll.verticalScrollBar().setValue(
            self.scroll.verticalScrollBar().value() - e.angleDelta().y() // 2
        )
        e.accept()

    # ================================================================ 拖动
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() <= 44:
            self._drag_off = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag_off is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag_off)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag_off = None

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            if not CONFIG.get("quick.pinned", False):
                self.hide()
                return
        super().keyPressEvent(e)

    # ================================================================ 边缘缩放（与普通窗口一致）
    def nativeEvent(self, eventType, message):
        try:
            if bytes(eventType) == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == 0x0084:  # WM_NCHITTEST
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    dpr = float(self.devicePixelRatioF() or 1.0)
                    tl = self.mapToGlobal(QPoint(0, 0))
                    left = round(tl.x() * dpr)
                    top = round(tl.y() * dpr)
                    w = round(self.width() * dpr)
                    h = round(self.height() * dpr)
                    r = max(4, round(self._edge_px * dpr))
                    lx, ly = x - left, y - top
                    if 0 <= lx <= w and 0 <= ly <= h:
                        near_l = lx < r
                        near_r = lx > w - r
                        near_t = ly < r
                        near_b = ly > h - r
                        if near_t and near_l:
                            return True, 13  # HTTOPLEFT
                        if near_t and near_r:
                            return True, 14  # HTTOPRIGHT
                        if near_b and near_l:
                            return True, 16  # HTBOTTOMLEFT
                        if near_b and near_r:
                            return True, 17  # HTBOTTOMRIGHT
                        if near_l:
                            return True, 10  # HTLEFT
                        if near_r:
                            return True, 11  # HTRIGHT
                        if near_t:
                            return True, 12  # HTTOP
                        if near_b:
                            return True, 15  # HTBOTTOM
        except Exception:
            pass
        return super().nativeEvent(eventType, message)

    def hideEvent(self, e):
        super().hideEvent(e)
        try:
            self._outside_timer.stop()
        except Exception:
            pass
        # 退出编辑状态并恢复前台焦点
        self._last_sel_token += 1
        if not CONFIG.get("quick.pinned", False):
            try:
                if self._prev_fg and winutil.user32.GetForegroundWindow() == int(self.winId()):
                    winutil.user32.SetForegroundWindow(self._prev_fg)
            except Exception:
                pass

    def closeEvent(self, e):
        e.ignore()
        self.hide()
