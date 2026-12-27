"""屏幕抓取（仿 SnowAir ScreenCapture.cpp 的 HDR 处理方案）：

HDR / 高级颜色屏优先走 DXGI 桌面复制（IDXGIOutput5::DuplicateOutput1），向系统要
R16G16B16A16_FLOAT（FP16 scRGB 线性值，1.0 对应 80 尼特），撤销 Windows 的「SDR 内容亮度」
白点抬升后做线性->sRGB 编码（按 Windows 报告的 SDRWhiteLevel 计算比例，GPU 像素着色器执行，
结果与 SnowAir 的 64K LUT 公式一致）。纯 SDR 屏保持 GDI 快速抓屏。
单块屏 DXGI 失败只回退那一块到 GDI，其余屏仍走 DXGI，避免混坏颜色。

接口全部由 ctypes 调系统自带 d3d11/dxgi/ole32/user32，不依赖额外第三方库或运行时编译器。
"""
from __future__ import annotations

import atexit
import base64
import ctypes
import threading
import time
from ctypes import wintypes as wt

from PIL import Image, ImageGrab

# ctypes 对 ctypes.HRESULT 类型的负返回值会自动抛 OSError，统一用 c_long 自行判断
_HRESULT = ctypes.c_long

# DXGI / D3D11 常量
DXGI_FORMAT_R16G16B16A16_FLOAT = 10
DXGI_FORMAT_B8G8R8A8_UNORM = 87
D3D_DRIVER_TYPE_UNKNOWN = 0
D3D11_CREATE_DEVICE_BGRA_SUPPORT = 0x20
D3D11_SDK_VERSION = 7
D3D11_USAGE_DEFAULT = 0
D3D11_USAGE_STAGING = 3
D3D11_BIND_SHADER_RESOURCE = 0x8
D3D11_BIND_RENDER_TARGET = 0x20
D3D11_BIND_CONSTANT_BUFFER = 0x4
D3D11_CPU_ACCESS_READ = 0x20000
D3D11_MAP_READ = 1
D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST = 4
DXGI_MODE_ROTATION_IDENTITY = 1
QDC_ONLY_ACTIVE_PATHS = 2

IID_IDXGI_FACTORY1 = "{770AAE78-F26F-4DBA-A829-253C83D1B387}"
IID_IDXGI_OUTPUT5 = "{80A07424-AB52-42EB-833C-0C42FD282D98}"
IID_ID3D11_TEXTURE2D = "{6F15AAF2-D208-4E89-9AB4-489535D34F9C}"

HRESULT_WAIT_TIMEOUT = ctypes.c_int32(0x887A0027).value
HRESULT_LOST_SET = {
    ctypes.c_int32(h).value
    for h in (0x887A0026, 0x887A002B, 0x887A0005, 0x887A0007, 0x887A0006, 0x887A0022)
}

K_SDR_REF_NITS = 80.0
K_SESSION_IDLE_S = 5.0
K_GRAB_BUDGET_S = 2.0
K_MAX_REBUILDS = 3

# 预编译 HLSL 着色器字节码（SV_VertexID 全屏三角形 + scRGB->sRGB 色调映射，B8G8R8A8 输出）
_VS_DXBC = base64.b64decode("RFhCQ3F/6Kpw1t9zsAsVtRO9EOMBAAAAwAIAAAUAAAA0AAAAoAAAANQAAAAIAQAAJAIAAFJERUZkAAAAAAAAAAAAAAAAAAAAPAAAAAAF/v8AAQAAPAAAAFJEMTE8AAAAGAAAACAAAAAoAAAAJAAAAAwAAAAAAAAATWljcm9zb2Z0IChSKSBITFNMIFNoYWRlciBDb21waWxlciAxMC4xAElTR04sAAAAAQAAAAgAAAAgAAAAAAAAAAYAAAABAAAAAAAAAAEBAABTVl9WZXJ0ZXhJRABPU0dOLAAAAAEAAAAIAAAAIAAAAAAAAAABAAAAAwAAAAAAAAAPAAAAU1ZfUG9zaXRpb24AU0hFWBQBAABQAAEARQAAAGoIAAFgAAAEEhAQAAAAAAAGAAAAZwAABPIgEAAAAAAAAQAAAGgAAAIBAAAAjAAACxIAEAAAAAAAAUAAAAEAAAABQAAAAQAAAAoQEAAAAAAAAUAAAAAAAABWAAAFEgAQAAAAAAAKABAAAAAAADIAAAkSIBAAAAAAAAoAEAAAAAAAAUAAAAAAAEABQAAAAACAvwEAAAcSABAAAAAAAAoQEAAAAAAAAUAAAAIAAABWAAAFEgAQAAAAAAAKABAAAAAAADIAAAoiIBAAAAAAAAoAEIBBAAAAAAAAAAFAAAAAAABAAUAAAAAAgD82AAAIwiAQAAAAAAACQAAAAAAAAAAAAAAAAAAAAACAPz4AAAFTVEFUlAAAAAgAAAABAAAAAAAAAAIAAAACAAAAAAAAAAEAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
_PS_DXBC = base64.b64decode("RFhCQ2sXbt9GW5TccwTFQRpLziABAAAAUAQAAAUAAAA0AAAAZAEAAJgBAADMAQAAtAMAAFJERUYoAQAAAQAAAIwAAAACAAAAPAAAAAAF//8AAQAAAAEAAFJEMTE8AAAAGAAAACAAAAAoAAAAJAAAAAwAAAAAAAAAfAAAAAIAAAAFAAAABAAAAP////8AAAAAAQAAAA0AAACDAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABAAAAAQAAAFNyY1RleABUb25lQ0IAq6uDAAAAAQAAAKQAAAAQAAAAAAAAAAAAAADMAAAAAAAAABAAAAACAAAA3AAAAAAAAAD/////AAAAAP////8AAAAAUGFyYW1zAGZsb2F0NACrqwEAAwABAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA0wAAAE1pY3Jvc29mdCAoUikgSExTTCBTaGFkZXIgQ29tcGlsZXIgMTAuMQBJU0dOLAAAAAEAAAAIAAAAIAAAAAAAAAABAAAAAwAAAAAAAAAPAwAAU1ZfUG9zaXRpb24AT1NHTiwAAAABAAAACAAAACAAAAAAAAAAAAAAAAMAAAAAAAAADwAAAFNWX1RhcmdldACrq1NIRVjgAQAAUAAAAHgAAABqCAABWQAABEaOIAAAAAAAAQAAAFgYAAQAcBAAAAAAAFVVAABkIAAEMhAQAAAAAAABAAAAZQAAA/IgEAAAAAAAaAAAAgMAAAAbAAAFMgAQAAAAAABGEBAAAAAAADYAAAjCABAAAAAAAAJAAAAAAAAAAAAAAAAAAAAAAAAALQAAicIAAIBDVRUAcgAQAAAAAABGDhAAAAAAAEZ+EAAAAAAAOCAACHIAEAAAAAAARgIQAAAAAAAGgCAAAAAAAAAAAAAvAAAFcgAQAAEAAABGAhAAAAAAADgAAApyABAAAQAAAEYCEAABAAAAAkAAAFVV1T5VVdU+VVXVPgAAAAAZAAAFcgAQAAEAAABGAhAAAQAAADIAAA9yABAAAQAAAEYCEAABAAAAAkAAAD0Khz89Coc/PQqHPwAAAAACQAAArkdhva5HYb2uR2G9AAAAADgAAApyABAAAgAAAEYCEAAAAAAAAkAAAFK4TkFSuE5BUrhOQQAAAAAdAAAKcgAQAAAAAAACQAAAHC5NOxwuTTscLk07AAAAAEYCEAAAAAAANwAACXIgEAAAAAAARgIQAAAAAABGAhAAAgAAAEYCEAABAAAANgAABYIgEAAAAAAAAUAAAAAAgD8+AAABU1RBVJQAAAANAAAAAwAAAAAAAAACAAAABwAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAgAAAAEAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")


# ---------------------------------------------------------------- 数据结构
class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]


class _CCD_HDR(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("size", wt.DWORD), ("adapterId", _LUID), ("id", wt.DWORD)]


class _SRC_NAME(ctypes.Structure):
    _fields_ = [("header", _CCD_HDR), ("viewGdiDeviceName", ctypes.c_wchar * 32)]


class _ADV_COLOR(ctypes.Structure):
    _fields_ = [("header", _CCD_HDR), ("value", wt.DWORD),
                ("colorEncoding", wt.DWORD), ("bitsPerColorChannel", wt.DWORD)]


class _SDR_WHITE(ctypes.Structure):
    _fields_ = [("header", _CCD_HDR), ("SDRWhiteLevel", wt.DWORD)]


class _RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", wt.DWORD), ("Denominator", wt.DWORD)]


class _TINFO(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", wt.DWORD), ("modeInfoIdx", wt.DWORD),
                ("outputTechnology", wt.DWORD), ("rotation", wt.DWORD), ("scaling", wt.DWORD),
                ("refreshRate", _RATIONAL), ("scanLineOrdering", wt.DWORD),
                ("targetAvailable", wt.BOOL), ("statusFlags", wt.DWORD)]


class _SINFO(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", wt.DWORD), ("modeInfoIdx", wt.DWORD), ("statusFlags", wt.DWORD)]


class _PATH_INFO(ctypes.Structure):
    _fields_ = [("sourceInfo", _SINFO), ("targetInfo", _TINFO), ("flags", wt.DWORD)]


class _MONITORINFOEX(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT),
                ("dwFlags", wt.DWORD), ("szDevice", ctypes.c_wchar * 32)]


class _DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [("DeviceName", ctypes.c_wchar * 32), ("DesktopCoordinates", wt.RECT),
                ("AttachedToDesktop", wt.BOOL), ("Rotation", ctypes.c_int32), ("Monitor", ctypes.c_void_p)]


class _DXGI_MODE_DESC(ctypes.Structure):
    _fields_ = [("Width", wt.UINT), ("Height", wt.UINT), ("RefreshRate", _RATIONAL),
                ("Format", ctypes.c_int32), ("ScanlineOrdering", ctypes.c_int32), ("Scaling", ctypes.c_int32)]


class _DXGI_OUTDUPL_DESC(ctypes.Structure):
    _fields_ = [("ModeDesc", _DXGI_MODE_DESC), ("Rotation", ctypes.c_int32),
                ("DesktopImageInSystemMemory", wt.BOOL)]


class _TEX2D_DESC(ctypes.Structure):
    _fields_ = [("Width", wt.UINT), ("Height", wt.UINT), ("MipLevels", wt.UINT), ("ArraySize", wt.UINT),
                ("Format", wt.UINT), ("SampleCount", wt.UINT), ("SampleQuality", wt.UINT),
                ("Usage", wt.UINT), ("BindFlags", wt.UINT), ("CPUAccessFlags", wt.UINT), ("MiscFlags", wt.UINT)]


class _VIEWPORT(ctypes.Structure):
    _fields_ = [("TopLeftX", ctypes.c_float), ("TopLeftY", ctypes.c_float), ("Width", ctypes.c_float),
                ("Height", ctypes.c_float), ("MinDepth", ctypes.c_float), ("MaxDepth", ctypes.c_float)]


class _BUFFER_DESC(ctypes.Structure):
    _fields_ = [("ByteWidth", wt.UINT), ("Usage", wt.UINT), ("BindFlags", wt.UINT),
                ("CPUAccessFlags", wt.UINT), ("MiscFlags", wt.UINT), ("StructureByteStride", wt.UINT)]


class _MAPPED(ctypes.Structure):
    _fields_ = [("pData", ctypes.c_void_p), ("RowPitch", wt.UINT), ("DepthPitch", wt.UINT)]


# ---------------------------------------------------------------- COM / 系统调用封装
def _vtbl_entry(obj, idx: int):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return vtbl[idx]


def _com(obj, idx: int, restype, argtypes, *args):
    fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(_vtbl_entry(obj, idx))
    return fn(obj, *args)


def _guid_ptr(s: str):
    import uuid
    b = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(s.strip("{}")).bytes_le)
    return b


def _qi(obj, iid_str: str):
    if obj is None or not getattr(obj, "value", None):
        return None, -1
    b = _guid_ptr(iid_str)
    out = ctypes.c_void_p()
    hr = _com(obj, 0, _HRESULT, [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)],
              ctypes.cast(b, ctypes.c_char_p), ctypes.byref(out))
    return (out if hr == 0 else None), hr


def _rel(p):
    if p is not None and getattr(p, "value", None):
        _com(p, 2, ctypes.c_ulong, [])
        p.value = None


_user32 = ctypes.windll.user32
_dwmapi = ctypes.windll.dwmapi
_dxgi = ctypes.WinDLL("dxgi.dll")
_d3d11 = ctypes.WinDLL("d3d11.dll")
_d3d11.D3D11CreateDevice.argtypes = [
    ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wt.UINT, ctypes.c_void_p, wt.UINT, wt.UINT,
    ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wt.UINT), ctypes.POINTER(ctypes.c_void_p),
]
_d3d11.D3D11CreateDevice.restype = _HRESULT
_dxgi.CreateDXGIFactory1.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
_dxgi.CreateDXGIFactory1.restype = _HRESULT


def _enum_monitors() -> list[tuple[int, tuple[int, int, int, int], str]]:
    """返回 [(HMONITOR, (l,t,r,b) 物理像素, GDI 设备名如 '\\\\.\\DISPLAY1'), ...]。"""
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_int, wt.HANDLE, wt.HDC, ctypes.POINTER(wt.RECT), ctypes.c_long)
    def cb(hmon, hdc, lprect, lparam):
        mi = _MONITORINFOEX()
        mi.cbSize = ctypes.sizeof(_MONITORINFOEX)
        if _user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
            r = mi.rcMonitor
            out.append((int(hmon), (int(r.left), int(r.top), int(r.right), int(r.bottom)), str(mi.szDevice)))
        return 1

    _user32.EnumDisplayMonitors(None, None, cb, 0)
    out.sort(key=lambda it: (it[1][0], it[1][1]))
    return out


def _query_displays() -> dict[str, tuple[bool, float]]:
    """仿 SnowAir queryDisplays：{GDI 设备名: (advancedColorEnabled, sdrWhiteNits)}。"""
    out: dict[str, tuple[bool, float]] = {}
    try:
        np_ = wt.DWORD(0)
        nm_ = wt.DWORD(0)
        if _user32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(np_), ctypes.byref(nm_)) != 0:
            return out
        if np_.value == 0:
            return out
        paths = (_PATH_INFO * np_.value)()
        modes = (ctypes.c_byte * (max(1, nm_.value) * 64))()
        np2 = wt.DWORD(np_.value)
        nm2 = wt.DWORD(nm_.value)
        if _user32.QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(np2), paths,
                                      ctypes.byref(nm2), modes, None) != 0:
            return out
        for i in range(np2.value):
            p = paths[i]
            sn = _SRC_NAME()
            sn.header.type = 1  # GET_SOURCE_NAME
            sn.header.size = ctypes.sizeof(_SRC_NAME)
            sn.header.adapterId = p.sourceInfo.adapterId
            sn.header.id = p.sourceInfo.id
            if _user32.DisplayConfigGetDeviceInfo(ctypes.byref(sn)) != 0:
                continue
            ac = _ADV_COLOR()
            ac.header.type = 9  # GET_ADVANCED_COLOR_INFO
            ac.header.size = ctypes.sizeof(_ADV_COLOR)
            ac.header.adapterId = p.targetInfo.adapterId
            ac.header.id = p.targetInfo.id
            adv = False
            if _user32.DisplayConfigGetDeviceInfo(ctypes.byref(ac)) == 0:
                adv = bool((ac.value >> 1) & 1)
            white = K_SDR_REF_NITS
            if adv:
                sw = _SDR_WHITE()
                sw.header.type = 11  # GET_SDR_WHITE_LEVEL
                sw.header.size = ctypes.sizeof(_SDR_WHITE)
                sw.header.adapterId = p.targetInfo.adapterId
                sw.header.id = p.targetInfo.id
                if _user32.DisplayConfigGetDeviceInfo(ctypes.byref(sw)) == 0 and sw.SDRWhiteLevel > 0:
                    white = float(sw.SDRWhiteLevel) * K_SDR_REF_NITS / 1000.0
            out[sn.viewGdiDeviceName] = (adv, white)
    except Exception:
        pass
    return out


def _find_dxgi_output(factory, rect: tuple[int, int, int, int]):
    """按物理 DesktopCoordinates 匹配 IDXGIAdapter + IDXGIOutput5。"""
    ai = 0
    while True:
        adapter = ctypes.c_void_p()
        hr = _com(factory, 12, _HRESULT, [wt.UINT, ctypes.POINTER(ctypes.c_void_p)],  # EnumAdapters1
                  ai, ctypes.byref(adapter))
        if hr != 0 or adapter is None:
            return None, None, None, 0
        oi = 0
        found_out = None
        while True:
            o = ctypes.c_void_p()
            hr_o = _com(adapter, 7, _HRESULT, [wt.UINT, ctypes.POINTER(ctypes.c_void_p)],  # EnumOutputs
                        oi, ctypes.byref(o))
            if hr_o != 0 or o is None:
                break
            d = _DXGI_OUTPUT_DESC()
            _com(o, 7, None, [ctypes.c_void_p], ctypes.byref(d))  # GetDesc (void)
            r = (int(d.DesktopCoordinates.left), int(d.DesktopCoordinates.top),
                 int(d.DesktopCoordinates.right), int(d.DesktopCoordinates.bottom))
            if r == rect:
                found_out = o
                break
            _rel(o)
            oi += 1
        if found_out is not None:
            out5, hr5 = _qi(found_out, IID_IDXGI_OUTPUT5)
            if hr5 == 0 and out5 is not None:
                return adapter, found_out, out5, oi
            _rel(found_out)
            _rel(adapter)
            return None, None, None, 0
        _rel(adapter)
        ai += 1


# ---------------------------------------------------------------- DXGI 会话
class _Session:
    def __init__(self, key, rect, info):
        self.key = key
        self.rect = rect
        self.lock = threading.Lock()
        self.last_use = time.monotonic()
        self.have_frame = False
        self.adapter = ctypes.c_void_p()
        self.out = ctypes.c_void_p()
        self.out5 = ctypes.c_void_p()
        self.device = ctypes.c_void_p()
        self.ctx = ctypes.c_void_p()
        self.dupl = ctypes.c_void_p()
        self.src = ctypes.c_void_p()
        self.srv = ctypes.c_void_p()
        self.rt = ctypes.c_void_p()
        self.rtv = ctypes.c_void_p()
        self.st = ctypes.c_void_p()
        self.cb = ctypes.c_void_p()
        self.vs = ctypes.c_void_p()
        self.ps = ctypes.c_void_p()
        self.w = 0
        self.h = 0
        self.fmt = 0
        self.white_nits = float(info[1]) if info else K_SDR_REF_NITS
        self.advanced = bool(info[0]) if info else False

    def open(self, factory):
        """创建（或重建）该屏的 DXGI 复制与 GPU 色调映射资源。"""
        self.close_dupl()
        adapter, out, out5, _ = _find_dxgi_output(factory, self.rect)
        if adapter is None:
            raise OSError("找不到显示器对应的 DXGI 输出")
        self.adapter, self.out, self.out5 = adapter, out, out5

        levels = (wt.UINT * 3)(0xB100, 0xB000, 0xA100)  # 11_1, 11_0, 10_1
        hr = _d3d11.D3D11CreateDevice(self.adapter, D3D_DRIVER_TYPE_UNKNOWN, None,
                                      D3D11_CREATE_DEVICE_BGRA_SUPPORT, levels, 3,
                                      D3D11_SDK_VERSION, ctypes.byref(self.device), None, ctypes.byref(self.ctx))
        if hr != 0:
            hr = _d3d11.D3D11CreateDevice(self.adapter, D3D_DRIVER_TYPE_UNKNOWN, None,
                                          D3D11_CREATE_DEVICE_BGRA_SUPPORT, levels[1:], 2,
                                          D3D11_SDK_VERSION, ctypes.byref(self.device), None, ctypes.byref(self.ctx))
        if hr != 0 or self.device is None:
            raise OSError(f"D3D11CreateDevice 失败: 0x{hr & 0xFFFFFFFF:08X}")

        # 高级颜色屏优先 FP16 scRGB；拿不到再退 8 位 BGRA8（与 SnowAir want 列表一致）
        if self.advanced:
            fmts = (wt.UINT * 2)(DXGI_FORMAT_R16G16B16A16_FLOAT, DXGI_FORMAT_B8G8R8A8_UNORM)
            hr = _com(self.out5, 26, _HRESULT,
                      [ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.POINTER(wt.UINT), ctypes.POINTER(ctypes.c_void_p)],
                      self.device, 0, 2, fmts, ctypes.byref(self.dupl))
        else:
            hr = -1
        if hr != 0 or self.dupl is None:
            _rel(self.dupl)
            self.dupl = ctypes.c_void_p()
            fmts8 = (wt.UINT * 1)(DXGI_FORMAT_B8G8R8A8_UNORM)
            hr = _com(self.out5, 26, _HRESULT,
                      [ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.POINTER(wt.UINT), ctypes.POINTER(ctypes.c_void_p)],
                      self.device, 0, 1, fmts8, ctypes.byref(self.dupl))
        if hr != 0 or self.dupl is None:
            raise OSError(f"DuplicateOutput1 失败: 0x{hr & 0xFFFFFFFF:08X}")

        dd = _DXGI_OUTDUPL_DESC()
        _com(self.dupl, 7, None, [ctypes.c_void_p], ctypes.byref(dd))  # GetDesc (void)
        dw, dh, fmt = int(dd.ModeDesc.Width), int(dd.ModeDesc.Height), int(dd.ModeDesc.Format)
        rot = int(dd.Rotation) or DXGI_MODE_ROTATION_IDENTITY
        rw, rh = self.rect[2] - self.rect[0], self.rect[3] - self.rect[1]
        if rot != DXGI_MODE_ROTATION_IDENTITY or dw != rw or dh != rh or dw <= 0 or dh <= 0:
            raise OSError(f"桌面复制表面方向/尺寸不匹配: {dw}x{dh} rot={rot} desk={rw}x{rh}")

        self.w, self.h, self.fmt = dw, dh, fmt
        self._create_resources(dw, dh, fmt)
        dwmapi = _dwmapi
        dwmapi.DwmFlush()

    def _create_tex(self, w, h, fmt, usage, bind, cpu):
        d = _TEX2D_DESC(w, h, 1, 1, fmt, 1, 0, usage, bind, cpu, 0)
        t = ctypes.c_void_p()
        hr = _com(self.device, 5, _HRESULT,
                  [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                  ctypes.byref(d), None, ctypes.byref(t))  # CreateTexture2D
        if hr != 0 or t is None:
            raise OSError(f"CreateTexture2D 失败: 0x{hr & 0xFFFFFFFF:08X}")
        return t

    def _create_resources(self, w, h, fmt):
        self.src = self._create_tex(w, h, fmt, D3D11_USAGE_DEFAULT, D3D11_BIND_SHADER_RESOURCE, 0)
        hr = _com(self.device, 7, _HRESULT,
                  [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                  self.src, None, ctypes.byref(self.srv))  # CreateShaderResourceView
        if hr != 0 or self.srv is None:
            raise OSError("CreateShaderResourceView 失败")

        self.rt = self._create_tex(w, h, DXGI_FORMAT_B8G8R8A8_UNORM, D3D11_USAGE_DEFAULT, D3D11_BIND_RENDER_TARGET, 0)
        hr = _com(self.device, 9, _HRESULT,
                  [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                  self.rt, None, ctypes.byref(self.rtv))  # CreateRenderTargetView
        if hr != 0 or self.rtv is None:
            raise OSError("CreateRenderTargetView 失败")

        self.st = self._create_tex(w, h, DXGI_FORMAT_B8G8R8A8_UNORM, D3D11_USAGE_STAGING, 0, D3D11_CPU_ACCESS_READ)

        cbd = _BUFFER_DESC(16, D3D11_USAGE_DEFAULT, D3D11_BIND_CONSTANT_BUFFER, 0, 0, 0)
        hr = _com(self.device, 3, _HRESULT,
                  [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                  ctypes.byref(cbd), None, ctypes.byref(self.cb))  # CreateBuffer
        if hr != 0 or self.cb is None:
            raise OSError("CreateBuffer(cbuffer) 失败")

        vb = (ctypes.c_ubyte * len(_VS_DXBC)).from_buffer_copy(_VS_DXBC)
        pb = (ctypes.c_ubyte * len(_PS_DXBC)).from_buffer_copy(_PS_DXBC)
        hr_vs = _com(self.device, 12, _HRESULT,
                     [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                     vb, len(_VS_DXBC), None, ctypes.byref(self.vs))  # CreateVertexShader
        hr_ps = _com(self.device, 15, _HRESULT,
                     [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                     pb, len(_PS_DXBC), None, ctypes.byref(self.ps))  # CreatePixelShader
        if hr_vs != 0 or hr_ps != 0:
            raise OSError("创建顶点/像素着色器失败")

    def close_dupl(self):
        self.have_frame = False
        for name in ("cb", "st", "rtv", "rt", "srv", "src", "ps", "vs", "dupl", "device", "ctx", "out5", "out", "adapter"):
            _rel(getattr(self, name))

    close_all = close_dupl

    def render_tonemap(self):
        """用 GPU 执行 SnowAir 的 inv=whiteNits/80 反比缩放 + sRGB 编码，输出到 st(BGRA8)。"""
        ctx = self.ctx
        inv = 1.0 / max(self.white_nits / K_SDR_REF_NITS, 0.01)
        vals = (ctypes.c_float * 4)(inv, 0.0, 0.0, 0.0)
        _com(ctx, 48, None, [ctypes.c_void_p, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT],
             self.cb, 0, None, vals, 0, 0)  # UpdateSubresource

        vp = _VIEWPORT(0.0, 0.0, float(self.w), float(self.h), 0.0, 1.0)
        _com(ctx, 44, None, [wt.UINT, ctypes.c_void_p], 1, ctypes.byref(vp))  # RSSetViewports
        rtv_arr = (ctypes.c_void_p * 1)(self.rtv.value)
        _com(ctx, 33, None, [wt.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p], 1, rtv_arr, None)  # OMSetRenderTargets
        _com(ctx, 17, None, [ctypes.c_void_p], None)  # IASetInputLayout(NULL)
        _com(ctx, 24, None, [wt.UINT], D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST)  # IASetPrimitiveTopology
        _com(ctx, 11, None, [ctypes.c_void_p, ctypes.c_void_p, wt.UINT], self.vs, None, 0)  # VSSetShader
        _com(ctx, 9, None, [ctypes.c_void_p, ctypes.c_void_p, wt.UINT], self.ps, None, 0)   # PSSetShader
        srv_arr = (ctypes.c_void_p * 1)(self.srv.value)
        _com(ctx, 8, None, [wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_void_p)], 0, 1, srv_arr)   # PSSetShaderResources
        cb_arr = (ctypes.c_void_p * 1)(self.cb.value)
        _com(ctx, 16, None, [wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_void_p)], 0, 1, cb_arr)   # PSSetConstantBuffers
        _com(ctx, 13, None, [wt.UINT, wt.UINT], 3, 0)  # Draw(3, 0)
        zero_srv = (ctypes.c_void_p * 1)(None)
        _com(ctx, 8, None, [wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_void_p)], 0, 1, zero_srv)
        _com(ctx, 47, None, [ctypes.c_void_p, ctypes.c_void_p], self.st, self.rt)  # CopyResource

    def read_bgra(self, need_image: bool):
        """读取 st(BGRA8) 并抽查是否全黑帧；返回 (PIL RGB 图像或 None, is_blank)。"""
        ctx = self.ctx
        mp = _MAPPED()
        hr = _com(ctx, 14, _HRESULT, [ctypes.c_void_p, wt.UINT, wt.UINT, wt.UINT, ctypes.c_void_p],
                  self.st, 0, D3D11_MAP_READ, 0, ctypes.byref(mp))  # Map
        if hr != 0 or not mp.pData:
            raise OSError(f"Map 失败: 0x{hr & 0xFFFFFFFF:08X}")
        try:
            w, h = self.w, self.h
            row_step = max(1, h // 64)
            col_step = max(1, w // 128)
            blank = True
            for y in range(0, h, row_step):
                row = ctypes.string_at(mp.pData + y * mp.RowPitch, w * 4)
                b_s = row[0::col_step * 4]
                g_s = row[1::col_step * 4]
                r_s = row[2::col_step * 4]
                if (b_s and max(b_s) > 8) or (g_s and max(g_s) > 8) or (r_s and max(r_s) > 8):
                    blank = False
                    break
            if need_image and not blank:
                raw = bytearray(w * h * 4)
                dst_addr = ctypes.addressof(ctypes.c_char.from_buffer(raw))
                rb = w * 4
                for y in range(h):
                    ctypes.memmove(dst_addr + y * rb, mp.pData + y * mp.RowPitch, rb)
                im = Image.frombytes("RGB", (w, h), bytes(raw), "raw", "BGRX", 0, 1)
                return im, False
            return None, blank
        finally:
            _com(ctx, 15, None, [ctypes.c_void_p, wt.UINT], self.st, 0)  # Unmap

    def prepare_output(self):
        if self.fmt == DXGI_FORMAT_R16G16B16A16_FLOAT:
            self.render_tonemap()
        else:
            _com(self.ctx, 47, None, [ctypes.c_void_p, ctypes.c_void_p], self.st, self.src)

    def grab(self, factory, info) -> Image.Image | None:
        with self.lock:
            self.last_use = time.monotonic()
            self.white_nits = float(info[1]) if info else K_SDR_REF_NITS

            if not self.dupl or not self.dupl.value or self.monitor_changed(info):
                try:
                    self.open(factory)
                except Exception:
                    self.close_dupl()
                    return None

            deadline = time.monotonic() + K_GRAB_BUDGET_S
            blanks = 0
            rebuilds = 0
            flushed = False

            while True:
                now = time.monotonic()
                if now >= deadline:
                    return None
                fi = (ctypes.c_byte * 256)()
                res = ctypes.c_void_p()
                timeout_ms = 0 if self.have_frame else 150
                hr = _com(self.dupl, 8, _HRESULT,
                          [wt.UINT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                          timeout_ms, fi, ctypes.byref(res))  # AcquireNextFrame

                cache_failed = False
                if hr == HRESULT_WAIT_TIMEOUT:
                    if self.have_frame:
                        try:
                            self.prepare_output()
                            im, _ = self.read_bgra(True)
                            if im is not None:
                                return im
                        except Exception:
                            pass
                        cache_failed = True
                    else:
                        # 新会话尚未拿到帧：超时则 Flush 合成后继续等待直到预算耗尽
                        if time.monotonic() >= deadline:
                            return None
                        if not flushed:
                            flushed = True
                            _dwmapi.DwmFlush()
                        time.sleep(0.01)
                        continue

                if hr != 0 or cache_failed:
                    # 非超时错误（如 ACCESS_LOST）或缓存帧读取异常：按上限重建会话
                    if rebuilds >= K_MAX_REBUILDS or time.monotonic() >= deadline:
                        return None
                    rebuilds += 1
                    try:
                        self.open(factory)
                        continue
                    except Exception:
                        self.close_dupl()
                        return None

                # 拿到帧：复制到常驻 src 纹理并尽快 ReleaseFrame
                copied = False
                if res.value:
                    tex, _ = _qi(res, IID_ID3D11_TEXTURE2D)
                    _rel(res)
                    if tex is not None:
                        td = _TEX2D_DESC()
                        _com(tex, 10, None, [ctypes.c_void_p], ctypes.byref(td))  # GetDesc
                        if int(td.Format) == self.fmt and int(td.Width) == self.w and int(td.Height) == self.h:
                            _com(self.ctx, 47, None, [ctypes.c_void_p, ctypes.c_void_p], self.src, tex)
                            copied = True
                        _rel(tex)
                _com(self.dupl, 14, _HRESULT, [])  # ReleaseFrame

                if not copied:
                    if rebuilds >= K_MAX_REBUILDS or time.monotonic() >= deadline:
                        return None
                    rebuilds += 1
                    try:
                        self.open(factory)
                    except Exception:
                        self.close_dupl()
                        return None
                    continue

                self.have_frame = True
                try:
                    self.prepare_output()
                    im, blank = self.read_bgra(True)
                except Exception:
                    im, blank = None, True

                if not blank and im is not None:
                    return im

                # 全黑空帧绝不返回：重建会话再等新帧（仿 SnowAir）
                blanks += 1
                if rebuilds >= K_MAX_REBUILDS or time.monotonic() >= deadline:
                    return None
                rebuilds += 1
                try:
                    self.open(factory)
                except Exception:
                    self.close_dupl()
                    return None

    def monitor_changed(self, info) -> bool:
        adv = bool(info[0]) if info else False
        return adv != self.advanced


# ---------------------------------------------------------------- 会话缓存与闲置释放
_SESSIONS: dict[str, _Session] = {}
_STORE_LOCK = threading.Lock()
_PURGE_RUNNING = False


def _purge_idle():
    global _PURGE_RUNNING
    try:
        while True:
            time.sleep(1.0)
            now = time.monotonic()
            dying = []
            with _STORE_LOCK:
                for k, s in list(_SESSIONS.items()):
                    if now - s.last_use > K_SESSION_IDLE_S:
                        dying.append(_SESSIONS.pop(k))
            for s in dying:
                try:
                    with s.lock:
                        s.close_all()
                except Exception:
                    pass
            with _STORE_LOCK:
                if not _SESSIONS:
                    _PURGE_RUNNING = False
                    return
    except Exception:
        _PURGE_RUNNING = False


def _schedule_purge():
    global _PURGE_RUNNING
    with _STORE_LOCK:
        if _PURGE_RUNNING:
            return
        _PURGE_RUNNING = True
    t = threading.Thread(target=_purge_idle, daemon=True)
    t.start()


def _get_session(key, rect, info):
    with _STORE_LOCK:
        s = _SESSIONS.get(key)
        if s is None:
            s = _Session(key, rect, info)
            _SESSIONS[key] = s
    return s


def _release_all():
    with _STORE_LOCK:
        items = list(_SESSIONS.values())
        _SESSIONS.clear()
    for s in items:
        try:
            s.close_all()
        except Exception:
            pass


atexit.register(_release_all)


def release_sessions() -> None:
    """立即释放 DXGI 桌面复制会话（HDR 屏每个约 150MB 提交内存），下次抓屏自动重建。

    会话缓存本意是连续抓屏免重建，但闲置回收要等 5 秒，用户看到的是任务管理器
    里持续偏高的内存；截图流程结束时主动调本函数即可马上落回基线。
    """
    _release_all()


# ---------------------------------------------------------------- 对外入口
def grab_screens(all_screens: bool = True) -> Image.Image:
    """截取虚拟桌面（物理像素 RGB 图像），行为尺寸与 ImageGrab.grab(all_screens=True) 一致。

    与 SnowAir 相同：只要请求涉及的显示器中有高级颜色（HDR）屏，整张走 DXGI 桌面复制管线；
    纯 SDR 直接用 GDI。单屏 DXGI 失败仅该屏回退 GDI。
    """
    mons = _enum_monitors()
    if not mons:
        return ImageGrab.grab(all_screens=all_screens)

    vx = int(_user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
    vy = int(_user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
    vw = int(_user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    vh = int(_user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN

    if not all_screens:
        # 单屏调用约定：保持与 ImageGrab 默认行为一致的原始回退
        return ImageGrab.grab(all_screens=False)

    # 若进程非 DPI 感知导致 GDI 虚拟坐标与 GetMonitorInfoW 不一致，直接用 GDI 保尺寸契约
    min_l = min(r[1][0] for r in mons)
    min_t = min(r[1][1] for r in mons)
    max_r = max(r[1][2] for r in mons)
    max_b = max(r[1][3] for r in mons)
    if (min_l, min_t, max_r - min_l, max_b - min_t) != (vx, vy, vw, vh) or vw <= 0 or vh <= 0:
        return ImageGrab.grab(all_screens=True)

    displays = _query_displays()
    infos = [displays.get(dev, (False, K_SDR_REF_NITS)) for _, _, dev in mons]
    any_advanced = any(info[0] for info in infos)
    if not any_advanced:
        # 纯 SDR：SnowAir 同样交给 GDI，最快且颜色本就准确
        return ImageGrab.grab(all_screens=True)

    factory = ctypes.c_void_p()
    try:
        b_f1 = _guid_ptr(IID_IDXGI_FACTORY1)
        hr = _dxgi.CreateDXGIFactory1(ctypes.cast(b_f1, ctypes.c_char_p), ctypes.byref(factory))
        if hr != 0 or factory is None:
            factory = None
    except Exception:
        factory = None

    master = Image.new("RGB", (vw, vh))
    for (hmon, rect, dev), info in zip(mons, infos):
        px, py = rect[0] - vx, rect[1] - vy
        im = None
        if factory is not None:
            key = f"{dev}:{rect}"
            try:
                s = _get_session(key, rect, info)
                im = s.grab(factory, info)
            except Exception:
                im = None
        if im is None:
            # 该屏回退 GDI，不影响其它 HDR 屏继续走 DXGI 色调映射
            try:
                im = ImageGrab.grab(bbox=rect, all_screens=True)
            except Exception:
                im = Image.new("RGB", (rect[2] - rect[0], rect[3] - rect[1]), (0, 0, 0))
        master.paste(im, (px, py))

    _rel(factory)
    _schedule_purge()
    return master
