"""全局热键：RegisterHotKey + Qt 原生事件过滤器。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter

from winutil import parse_hotkey

user32 = ctypes.WinDLL("user32", use_last_error=True)
WM_HOTKEY = 0x0312


class HotkeyManager(QAbstractNativeEventFilter):
    def __init__(self, hwnd: int, on_hotkey):
        super().__init__()
        self.hwnd = int(hwnd)
        self.on_hotkey = on_hotkey
        self._ids: dict[int, str] = {}
        self._next_id = 1

    def register(self, name: str, text: str) -> tuple[bool, str]:
        parsed = parse_hotkey(text)
        if not parsed:
            return False, "热键格式无效"
        mods, vk = parsed
        hid = self._next_id
        self._next_id += 1
        ctypes.set_last_error(0)
        ok = user32.RegisterHotKey(wintypes.HWND(self.hwnd), hid, mods, vk)
        if not ok:
            err = ctypes.get_last_error()
            reason = "热键已被其他程序占用" if err == 1409 else f"注册失败（错误码 {err}）"
            return False, reason
        self._ids[hid] = name
        return True, ""

    def unregister_all(self) -> None:
        for hid in list(self._ids.keys()):
            user32.UnregisterHotKey(wintypes.HWND(self.hwnd), hid)
        self._ids.clear()

    def nativeEventFilter(self, event_type, message):
        try:
            et = bytes(event_type) if not isinstance(event_type, (bytes, bytearray)) else event_type
            if et in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    hid = int(msg.wParam)
                    name = self._ids.get(hid)
                    if name:
                        self.on_hotkey(name)
                        return True, 0
        except Exception:
            pass
        return False, 0
