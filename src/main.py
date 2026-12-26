"""轻译 入口：托盘常驻、单实例、全局热键、主题与应用控制器。"""
from __future__ import annotations

import os
import sys
import time

# 确保以脚本或打包方式都能 import 同目录模块
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from PySide6.QtCore import QDir, QEvent, QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QActionGroup, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QPainter, QPen
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

import editmenu
import theme
import winutil
from config import BASE_DIR, CONFIG, CONFIG_FILE, HISTORY, reset_config
from runlog import LOG_DIR, error as runlog_error, log as runlog
from hotkeys import HotkeyManager
from quick_translate import QuickTranslateWindow
from screenshot import ScreenshotController
from selection import SelectionService
from settings_ui import SettingsWindow, VERSION
from theme import build_qss

SERVER_NAME = "QingYi-SingleInstance-v1"
APP_NAME = "轻译"
APP_ID = "QingYi.Translate"


class Application(QObject):
    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self._edit_menu_filter = editmenu.install(app)
        self.app_icon = theme.app_icon()
        self.app.setWindowIcon(self.app_icon)
        self._tray_hint_shown = False
        self._quitting = False
        self._last_save_err_ts = 0.0
        CONFIG.set_error_callback(self._on_config_save_error)
        runlog(f"轻译启动（portable={CONFIG_FILE.parent == BASE_DIR}，配置文件 {CONFIG_FILE}）")

        # 托盘 / 菜单
        self.tray = QSystemTrayIcon(self.app_icon)
        self.tray.setToolTip(APP_NAME)
        self.menu = theme.RoundMenu()
        self.act_quick = self.menu.addAction("打开快捷翻译")
        self.act_quick.triggered.connect(lambda: self.quick.open_with_selection())
        self.act_selection = self.menu.addAction("启用划词翻译")
        self.act_selection.setCheckable(True)
        self.act_selection.triggered.connect(lambda checked=False: self.set_selection_enabled(bool(checked)))
        self.act_screenshot = self.menu.addAction("截图")
        self.act_screenshot.triggered.connect(lambda: self.screenshot.start("shot", self.notify))
        # 三项翻译引擎三选一，位于「启用划词翻译」与「设置」之间（截图下方、设置上方）
        self.provider_group = QActionGroup(self.menu)
        self.provider_group.setExclusive(True)
        self.act_providers: dict = {}
        for pid, label in (("microsoft", "微软翻译"), ("baidu", "百度翻译"), ("llm", "大模型翻译")):
            act = self.menu.addAction(label)
            act.setCheckable(True)
            self.provider_group.addAction(act)
            act.triggered.connect(lambda _checked=False, k=pid: self.set_provider(k))
            self.act_providers[pid] = act
        self.act_settings = self.menu.addAction("设置")
        self.act_settings.triggered.connect(lambda: self.open_settings(0))
        self.menu.addSeparator()
        self.act_quit = self.menu.addAction("退出")
        self.act_quit.triggered.connect(self.quit)
        self.menu.aboutToShow.connect(self.refresh_tray_menu)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        # 悬浮窗与服务
        self.selection = SelectionService(self)
        self.quick = QuickTranslateWindow()
        self.quick.sig_provider_changed.connect(self.on_provider_changed)
        self.screenshot = ScreenshotController(self)
        self.selection.pause_check = self.screenshot.is_overlay_active

        # 设置窗口
        self.settings = SettingsWindow(self)

        # 全局热键（需要一个隐藏窗口接收 WM_HOTKEY）
        self._hotkey_host = QWidget()
        self._hotkey_host.setWindowFlags(Qt.WindowType.Tool)
        self._hotkey_host.resize(1, 1)
        self.hotkey_mgr = HotkeyManager(int(self._hotkey_host.winId()), self._on_hotkey)
        self.app.installNativeEventFilter(self.hotkey_mgr)
        ok_hk, fails = self.reload_hotkeys()
        if fails:
            self._log("hotkey register failed: " + "; ".join(fails))

        # 托盘单击设置
        self.refresh_tray_menu()

        # 系统主题跟随
        try:
            self.app.styleHints().colorSchemeChanged.connect(self._on_system_scheme_changed)
        except Exception:
            pass

        # 开机自启登记（exe 移动后自动修正路径）
        if getattr(sys, "frozen", False) and CONFIG.get("auto_start", False):
            winutil.set_autostart(True)

        # 防假死：任何未捕获异常记录到日志而不是弹窗
        sys.excepthook = self._excepthook
        if fails:
            QTimer.singleShot(600, lambda: self.notify("部分全局热键注册失败", "\n".join(fails)))

    # ---------------------------------------------------------------- 基础
    def _log(self, msg: str):
        runlog(str(msg))

    def _excepthook(self, exc_type, exc, tb):
        import traceback
        tb_txt = "".join(traceback.format_exception(exc_type, exc, tb))
        runlog(f"{exc_type.__name__}: {exc}\n{tb_txt}", "ERROR")

    def _on_config_save_error(self, err: str):
        """配置写入失败回调（可能在后台线程）：切回主线程弹一次通知（60 秒节流）。"""
        def _show():
            now = time.time()
            if now - self._last_save_err_ts < 60.0:
                return
            self._last_save_err_ts = now
            self.notify("设置保存失败", f"无法写入 {CONFIG_FILE}\n原因：{err}", ms=7000)
        try:
            QTimer.singleShot(0, _show)
        except Exception:
            pass

    def notify(self, title: str, msg: str, ms: int = 3500):
        try:
            self.tray.showMessage(title, msg, self.app_icon, ms)
        except Exception:
            pass

    def _on_system_scheme_changed(self, *_):
        if CONFIG.get("theme", "system") == "system":
            self.apply_theme()

    # ---------------------------------------------------------------- 主题
    def apply_theme(self):
        mode = CONFIG.get("theme", "system")
        dark = self._system_dark() if mode == "system" else (mode == "dark")
        theme.set_palette("dark" if dark else "light")
        self.app.setStyleSheet(build_qss(theme.current_palette()))
        theme.apply_tooltip_palette(self.app, theme.current_palette())
        try:
            self.menu.refresh_theme()
            self.quick.refresh_theme()
            self.selection.toolbar.update()
            self.selection.popup.update()
            if self.settings.isVisible():
                self.settings.build_pages()
        except Exception:
            pass

    @staticmethod
    def _system_dark() -> bool:
        try:
            hints = QGuiApplication.styleHints()
            cs = hints.colorScheme()
            if cs == Qt.ColorScheme.Dark:
                return True
            if cs == Qt.ColorScheme.Light:
                return False
        except Exception:
            pass
        return winutil.system_uses_dark()

    # ---------------------------------------------------------------- 托盘
    def refresh_tray_menu(self):
        enabled = bool(CONFIG.get("selection.enabled", True))
        self.act_selection.blockSignals(True)
        self.act_selection.setChecked(enabled)
        self.act_selection.blockSignals(False)

        cur_p = str(CONFIG.get("default_provider", "microsoft") or "microsoft")
        if cur_p not in self.act_providers:
            cur_p = "microsoft"
        for k, act in self.act_providers.items():
            act.blockSignals(True)
            act.setChecked(k == cur_p)
            act.blockSignals(False)

    def set_provider(self, pid: str, notify: bool = False):
        pid = str(pid)
        if pid not in ("microsoft", "baidu", "llm"):
            pid = "microsoft"
        CONFIG.set("default_provider", pid)
        self.on_provider_changed()
        self.refresh_tray_menu()
        if notify:
            label = self.act_providers[pid].text() if pid in self.act_providers else pid
            self.notify("翻译引擎已切换", f"当前使用：{label}")

    def set_selection_enabled(self, enabled: bool, notify: bool = True):
        enabled = bool(enabled)
        CONFIG.set("selection.enabled", enabled)
        self.on_selection_changed()
        if notify:
            self.notify("轻译", "已开启划词翻译" if enabled else "已关闭划词翻译")

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            act = CONFIG.get("tray_click", "screenshot")
            if act == "quick":
                self.quick.toggle()
            elif act == "selection_toggle":
                self.set_selection_enabled(not bool(CONFIG.get("selection.enabled", True)))
            elif act == "screenshot":
                self.screenshot.start("shot", self.notify)
            elif act == "settings":
                self.open_settings(0)
            # 兼容旧配置值
            elif act == "screenshot_translate":
                self.screenshot.start("translate", self.notify)
            elif act == "screenshot_ocr":
                self.screenshot.start("ocr", self.notify)
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.open_settings(0)

    # ---------------------------------------------------------------- 热键
    def reload_hotkeys(self) -> tuple[bool, list[str]]:
        self.hotkey_mgr.unregister_all()
        fails: list[str] = []
        names = {"screenshot": "截图", "quick_translate": "快捷翻译",
                 "screenshot_translate": "截图翻译", "screenshot_ocr": "截图识字",
                 "selection_toggle": "划词翻译开关"}
        for key, label in names.items():
            text = CONFIG.get(f"hotkeys.{key}", "")
            if not text:
                continue
            ok, reason = self.hotkey_mgr.register(key, text)
            if not ok:
                fails.append(f"{label} {text}：{reason}")
        self.refresh_tray_menu()
        return (len(fails) == 0), fails

    def _on_hotkey(self, name: str):
        if name == "screenshot":
            self.screenshot.start("shot", self.notify)
        elif name == "quick_translate":
            self.quick.toggle()
        elif name == "screenshot_translate":
            self.screenshot.start("translate", self.notify)
        elif name == "screenshot_ocr":
            self.screenshot.start("ocr", self.notify)
        elif name == "selection_toggle":
            self.set_selection_enabled(not bool(CONFIG.get("selection.enabled", True)))

    # ---------------------------------------------------------------- 设置与其他窗口回调
    def open_settings(self, page: int = 0):
        self.settings.present(page)

    def on_settings_closed(self):
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self.notify("轻译仍在后台运行", "托盘图标右键可打开设置、划词翻译开关与退出；Alt+C 呼出快捷翻译。")

    def on_provider_changed(self):
        try:
            self.quick._rebuild_provider_btn()
        except Exception:
            pass
        try:
            self.refresh_tray_menu()
        except Exception:
            pass
        # 若设置窗口已打开「翻译服务」页，同步下拉框选中项（不打断其它输入框）
        try:
            st = getattr(self, "settings", None)
            cb = getattr(st, "_provider_combo", None) if st is not None else None
            if cb is not None:
                cur = CONFIG.get("default_provider", "microsoft")
                idx = cb.findData(cur)
                if idx >= 0 and cb.currentIndex() != idx:
                    cb.blockSignals(True)
                    cb.setCurrentIndex(idx)
                    cb.blockSignals(False)
        except Exception:
            pass

    def on_selection_changed(self):
        if not CONFIG.get("selection.enabled", True):
            self.selection.token += 1
            self.selection.hide_all()
        self.refresh_tray_menu()

    # ---------------------------------------------------------------- 退出
    def quit(self):
        if self._quitting:
            return
        self._quitting = True
        try:
            self.screenshot.close_all()
        except Exception:
            pass
        try:
            self.quick.hide()
            self.selection.hide_all()
        except Exception:
            pass
        try:
            self.hotkey_mgr.unregister_all()
            self.app.removeNativeEventFilter(self.hotkey_mgr)
        except Exception:
            pass
        try:
            self.tray.hide()
        except Exception:
            pass
        self.settings.hide()
        self.app.quit()


# ---------------------------------------------------------------- 单实例
def _try_send_to_existing(msg: str) -> bool:
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(250):
        return False
    sock.write(msg.encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(400)
    sock.disconnectFromServer()
    return True


def main():
    winutil.enable_dpi_awareness()
    args = sys.argv[1:]
    if "--reset" in args:
        reset_config()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("QingYi")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    try:
        f = QFont(theme.FONT_FAMILY, 10)
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        app.setFont(f)
    except Exception:
        pass

    # 先处理单实例：已有实例则把请求转过去后退出
    if _try_send_to_existing("show-settings"):
        return 0

    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    server.listen(SERVER_NAME)

    ctrl = Application(app)
    ctrl.apply_theme()

    def on_new_conn():
        while server.hasPendingConnections():
            s = server.nextPendingConnection()
            try:
                s.waitForReadyRead(150)
                data = bytes(s.readAll()).decode("utf-8", "ignore").strip()
                if data == "show-settings":
                    ctrl.open_settings(0)
                elif data == "quick":
                    ctrl.quick.open_with_selection()
                elif data:
                    ctrl.open_settings(0)
            except Exception:
                pass
            finally:
                s.disconnectFromServer()
    server.newConnection.connect(on_new_conn)

    # 命令行入口（与 SnowAir 类似，支持 --enter=quick|settings|screenshot|ocr）
    enter = ""
    for a in args:
        if a.startswith("--enter="):
            enter = a.split("=", 1)[1]
        elif a in ("--quick",):
            enter = "quick"
        elif a in ("--settings",):
            enter = "settings"
    if enter in ("quick", "qt"):
        QTimer.singleShot(120, lambda: ctrl.quick.open_with_selection())
    elif enter in ("settings", "setting"):
        QTimer.singleShot(120, lambda: ctrl.open_settings(0))
    elif enter in ("screenshot", "shot"):
        QTimer.singleShot(250, lambda: ctrl.screenshot.start("shot", ctrl.notify))
    elif enter in ("translate",):
        QTimer.singleShot(250, lambda: ctrl.screenshot.start("translate", ctrl.notify))
    elif enter in ("ocr",):
        QTimer.singleShot(250, lambda: ctrl.screenshot.start("ocr", ctrl.notify))

    app.aboutToQuit.connect(lambda: (server.close(), ctrl.hotkey_mgr.unregister_all()))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
