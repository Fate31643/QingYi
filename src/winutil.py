"""Windows 平台相关的小工具（ctypes / winreg / Qt 无关）。"""
from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

# 64 位指针参数必须声明 argtypes/restype，否则 ctypes 默认按 32 位 int 处理会溢出
kernel32.GlobalAlloc.restype = ctypes.c_void_p
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
kernel32.GlobalFree.restype = ctypes.c_void_p
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.GetClipboardData.restype = ctypes.c_void_p
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.SetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
user32.EnumClipboardFormats.restype = wintypes.UINT
user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.restype = wintypes.BOOL

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOPMOST = 0x00000008

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C

CF_UNICODETEXT = 13
CF_TEXT = 1
CF_OEMTEXT = 7
CF_LOCALE = 16

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# 容易触发系统/终端快捷键、或会造成误操作的窗口类名（不做 Ctrl+C 兜底）
_CONSOLE_CLASSES = {
    "consolewindowclass",
    "cascadia_hosting_window_class",
    "mintty",
    "putty",
    "windowswindowclass",
}


def exe_dir() -> Path:
    """程序所在目录（打包后为 exe 同级目录，源码运行时为项目根目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_path(rel: str) -> Path:
    """打进 exe 内部的内嵌资源路径（PyInstaller _MEIPASS），源码运行取项目根目录。"""
    mp = getattr(sys, "_MEIPASS", None)
    if mp:
        return Path(mp) / rel
    return Path(__file__).resolve().parent.parent / rel


def resource_path(rel: str) -> Path:
    """运行期资源路径：打包后取 exe 同目录，源码运行取项目根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / rel
    return Path(__file__).resolve().parent.parent / rel


def app_executable() -> str:
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve())
    return f'"{sys.executable}" "{Path(__file__).resolve().parent / "main.py"}"'


# ---------------------------------------------------------------- 开机自启
def set_autostart(enabled: bool) -> tuple[bool, str]:
    import winreg

    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        )
    except OSError as e:
        return False, f"无法打开启动项注册表：{e}"
    try:
        if enabled:
            if not getattr(sys, "frozen", False):
                return False, "源码运行模式不支持开机自启，打包为 exe 后可用"
            winreg.SetValueEx(key, "QingYi", 0, winreg.REG_SZ, f'"{app_executable()}" --auto-start')
        else:
            try:
                winreg.DeleteValue(key, "QingYi")
            except FileNotFoundError:
                pass
        return True, ""
    except OSError as e:
        return False, f"写入启动项失败：{e}"
    finally:
        winreg.CloseKey(key)


def is_autostart_enabled() -> bool:
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run")
        try:
            winreg.QueryValueEx(key, "QingYi")
            return True
        finally:
            winreg.CloseKey(key)
    except OSError:
        return False


# ---------------------------------------------------------------- 系统主题
def system_uses_dark() -> bool:
    import winreg

    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        try:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False


# ---------------------------------------------------------------- 前台窗口信息
def get_foreground_info() -> tuple[int, str, str, int]:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, "", "", 0
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 2)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    cls = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, cls, 256)
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(hwnd), buf.value, cls.value, int(pid.value)


def window_pid_at_point(x: int, y: int) -> int:
    pt = wintypes.POINT(int(x), int(y))
    hwnd = user32.WindowFromPoint(pt)
    if not hwnd:
        return 0
    GA_ROOT = 2
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
    return int(pid.value)


def is_console_class(cls: str) -> bool:
    return cls.lower() in _CONSOLE_CLASSES


# ---------------------------------------------------------------- 修饰键 / 键盘
def wait_modifiers_released(timeout_ms: int = 700) -> bool:
    """等待 Alt/Ctrl/Shift/Win 全部松开。超时返回 False。"""
    t0 = time.time()
    keys = (0x12, 0x11, 0x10, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5)
    while (time.time() - t0) * 1000 < timeout_ms:
        held = False
        for vk in keys:
            if user32.GetAsyncKeyState(vk) & 0x8000:
                held = True
                break
        if not held:
            return True
        time.sleep(0.012)
    return False


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _key(vk: int, up: bool = False) -> _INPUT:
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki.wVk = vk
    inp.u.ki.wScan = 0
    inp.u.ki.dwFlags = KEYEVENTF_KEYUP if up else 0
    inp.u.ki.time = 0
    inp.u.ki.dwExtraInfo = None
    return inp


def send_ctrl_c() -> None:
    arr = (_INPUT * 4)()
    arr[0] = _key(VK_CONTROL, False)
    arr[1] = _key(ord("C"), False)
    arr[2] = _key(ord("C"), True)
    arr[3] = _key(VK_CONTROL, True)
    user32.SendInput(4, ctypes.byref(arr), ctypes.sizeof(_INPUT))


def send_ctrl_v() -> None:
    arr = (_INPUT * 4)()
    arr[0] = _key(VK_CONTROL, False)
    arr[1] = _key(ord("V"), False)
    arr[2] = _key(ord("V"), True)
    arr[3] = _key(VK_CONTROL, True)
    user32.SendInput(4, ctypes.byref(arr), ctypes.sizeof(_INPUT))


def is_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


# ---------------------------------------------------------------- 剪贴板（Win32 直读，供后台线程使用）
def open_clipboard_retry(timeout: float = 0.3) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.01)
    return False


def clipboard_sequence() -> int:
    return int(user32.GetClipboardSequenceNumber())


def clipboard_get_text() -> str:
    if not open_clipboard_retry():
        return ""
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        ptr = kernel32.GlobalLock(h)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def clipboard_set_text(text: str) -> bool:
    if not open_clipboard_retry():
        return False
    try:
        user32.EmptyClipboard()
        data = (text + "\0").encode("utf-16-le")
        h = kernel32.GlobalAlloc(0x0002, len(data))
        if not h:
            return False
        ptr = kernel32.GlobalLock(h)
        if not ptr:
            kernel32.GlobalFree(h)
            return False
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            kernel32.GlobalFree(h)
            return False
        return True
    finally:
        user32.CloseClipboard()


def clipboard_has_text() -> bool:
    if not open_clipboard_retry():
        return False
    try:
        return bool(user32.IsClipboardFormatAvailable(CF_UNICODETEXT))
    finally:
        user32.CloseClipboard()


def clipboard_has_nontext_formats() -> bool:
    """剪贴板里是否有纯文本以外的格式（图片/文件等）。"""
    if not open_clipboard_retry():
        return True
    try:
        fmt = 0
        text_like = {CF_UNICODETEXT, CF_TEXT, CF_OEMTEXT, CF_LOCALE}
        while True:
            fmt = user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            if fmt not in text_like and fmt < 0xC000:
                return True
        return False
    finally:
        user32.CloseClipboard()


def stealth_true() -> bool:
    return True


# ---------------------------------------------------------------- 窗口样式
# 注意：直接给 user32.Xxx 赋 .argtypes 会污染全局共享原型，导致不同参数个数的调用互相 TypeError。
# 统一用局部 WINFUNCTYPE 实例，各自持有独立的 argtypes。
def _u32_proto(restype, *argtypes):
    return ctypes.WINFUNCTYPE(restype, *argtypes)


def get_exstyle(hwnd: int) -> int:
    fn = _u32_proto(ctypes.c_longlong, wintypes.HWND, ctypes.c_int)(("GetWindowLongPtrW", user32))
    return int(fn(int(hwnd), GWL_EXSTYLE))


def set_exstyle(hwnd: int, style: int) -> None:
    fn = _u32_proto(ctypes.c_longlong, wintypes.HWND, ctypes.c_int, ctypes.c_longlong)(("SetWindowLongPtrW", user32))
    fn(int(hwnd), GWL_EXSTYLE, int(style))


def set_window_owner(hwnd: int, owner_hwnd: int) -> None:
    """设置顶层窗口的 Win32 owner（GWLP_HWNDPARENT），保证弹窗始终位于归属窗口之上。"""
    if not hwnd:
        return
    fn = _u32_proto(ctypes.c_longlong, wintypes.HWND, ctypes.c_int, ctypes.c_longlong)(("SetWindowLongPtrW", user32))
    fn(int(hwnd), -8, int(owner_hwnd or 0))


def force_window_front(hwnd: int, owner_hwnd: int = 0) -> None:
    """将窗口提到置顶带顶部并可靠激活（处理父窗口 NOACTIVATE / 跨进程前台锁）。"""
    if not hwnd:
        return
    try:
        hwnd = int(hwnd)
        if owner_hwnd and int(owner_hwnd) != hwnd:
            set_window_owner(hwnd, int(owner_hwnd))
        # HWND_TOPMOST = -1，SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW = 0x0043
        swp = _u32_proto(wintypes.BOOL, wintypes.HWND, wintypes.HWND, ctypes.c_int,
                         ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)(("SetWindowPos", user32))
        swp(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0043)
        fg = int(_u32_proto(wintypes.HWND)(("GetForegroundWindow", user32))() or 0)
        cur_tid = int(kernel32.GetCurrentThreadId())
        fg_tid = 0
        if fg:
            get_tid = _u32_proto(wintypes.DWORD, wintypes.HWND, ctypes.c_void_p)(("GetWindowThreadProcessId", user32))
            fg_tid = int(get_tid(fg, None))
        attach = _u32_proto(wintypes.BOOL, wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)(("AttachThreadInput", user32))
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(attach(cur_tid, fg_tid, True))
        _u32_proto(wintypes.BOOL, wintypes.HWND)(("BringWindowToTop", user32))(hwnd)
        _u32_proto(wintypes.BOOL, wintypes.HWND)(("SetForegroundWindow", user32))(hwnd)
        _u32_proto(wintypes.HWND, wintypes.HWND)(("SetActiveWindow", user32))(hwnd)
        if attached:
            attach(cur_tid, fg_tid, False)
    except Exception:
        pass


def set_noactivate(hwnd: int, on: bool) -> None:
    style = get_exstyle(hwnd)
    new = (style | WS_EX_NOACTIVATE) if on else (style & ~WS_EX_NOACTIVATE)
    if new != style:
        set_exstyle(hwnd, new)


# ---------------------------------------------------------------- 热键解析
_VK_NAMES = {
    "Space": 0x20, "Tab": 0x09, "Enter": 0x0D, "Esc": 0x1B, "Escape": 0x1B,
    "Backspace": 0x08, "Insert": 0x2D, "Delete": 0x2E, "Home": 0x24, "End": 0x23,
    "PageUp": 0x21, "PageDown": 0x22, "Pause": 0x13, "PrintScreen": 0x2C,
    "Up": 0x26, "Down": 0x28, "Left": 0x25, "Right": 0x27,
}
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    _VK_NAMES[_c] = ord(_c)
for _i in range(1, 25):
    _VK_NAMES[f"F{_i}"] = 0x6F + _i

_VK_ORDER = sorted(_VK_NAMES.keys(), key=len, reverse=True)


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """'Alt+C' -> (modifiers, vk)；解析失败返回 None。"""
    if not text or not text.strip():
        return None
    mods = 0
    key = None
    for raw in text.replace("_", "+").split("+"):
        part = raw.strip()
        if not part:
            continue
        low = part.lower()
        if low in ("alt", "option"):
            mods |= MOD_ALT
        elif low in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif low == "shift":
            mods |= MOD_SHIFT
        elif low in ("win", "super", "meta"):
            mods |= MOD_WIN
        else:
            # 归一化大小写
            for name in _VK_ORDER:
                if name.lower() == low:
                    key = _VK_NAMES[name]
                    break
            if key is None:
                return None
    if key is None:
        return None
    return mods | MOD_NOREPEAT, key


def format_hotkey(mods: int, key_name: str) -> str:
    parts = []
    if mods & MOD_CONTROL:
        parts.append("Ctrl")
    if mods & MOD_ALT:
        parts.append("Alt")
    if mods & MOD_SHIFT:
        parts.append("Shift")
    if mods & MOD_WIN:
        parts.append("Win")
    parts.append(key_name)
    return "+".join(parts)


def open_path(path: str | Path) -> None:
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
    except Exception:
        pass


def show_in_explorer(path: str | Path) -> None:
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
    except Exception:
        pass


def enable_dpi_awareness() -> None:
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
