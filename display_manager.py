r"""
ITGeekerIndustryWidget 多显示器识别、相对比例坐标与 Win32 原生定位模块

核心机制：
1. 硬件唯一标识：Windows 下通过 EnumDisplayMonitors + EnumDisplayDevicesW
   + 注册表 EDID（厂商/型号/序列号）与 PnP 实例 ID 识别物理显示器，
   避免 \\.\DISPLAY1 / \\.\DISPLAY2 编号变化导致错位。
2. 相对比例坐标：保存窗口左上角相对于当前显示器 WorkArea 的归一化比例
   (rel_x, rel_y)，恢复时按目标显示器当前 WorkArea 还原绝对坐标。
3. 原生 Win32 SetWindowPos：直接设置物理像素坐标，跨 DPI 迁移后二次校准，
   绕过高层框架自带边界吸附与 WM_DPICHANGED 回弹。
"""

from __future__ import annotations

from dataclasses import dataclass
import ctypes
import struct
import sys
import uuid

from logger import get_logger

logger = get_logger("itgeeker.display")

# Win32 窗口消息与常量
WM_SETTINGCHANGE = 0x001A
SPI_SETWORKAREA = 0x002F
WM_DISPLAYCHANGE = 0x007E
WM_POWERBROADCAST = 0x0218
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_POWERSETTINGCHANGE = 0x8013
WM_DPICHANGED = 0x02E0

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
MONITOR_DEFAULTTONEAREST = 0x0002
MONITORINFOF_PRIMARY = 0x0001
EDD_GET_DEVICE_INTERFACE_NAME = 0x0001
MDT_EFFECTIVE_DPI = 0
DEVICE_NOTIFY_WINDOW_HANDLE = 0x00000000

_GUID_CONSOLE_DISPLAY_STATE_LE = uuid.UUID("{6fe69556-704a-47a0-8f24-c28d936fda47}").bytes_le
_GUID_MONITOR_POWER_ON_LE = uuid.UUID("{02731015-4510-4526-99e6-e5a17ebd1aea}").bytes_le
_EDID_HEADER = b"\x00\xff\xff\xff\xff\xff\xff\x00"


@dataclass(frozen=True)
class MonitorInfo:
    """描述单个显示器的硬件标识、工作区（WorkArea）与 DPI 信息。"""

    monitor_id: str
    device_name: str
    device_id: str
    friendly_name: str
    work_area: tuple[int, int, int, int]  # (x, y, width, height)
    dpi: int = 96
    is_primary: bool = False
    handle: int = 0


def parse_edid(edid: bytes) -> tuple[str, str, str, str] | None:
    """解析 128+ 字节 EDID 数据，返回 (厂商3字母, 产品码HEX, 序列号, 型号名称)。"""
    if not edid or len(edid) < 128 or edid[:8] != _EDID_HEADER:
        return None

    mfg_raw = struct.unpack_from(">H", edid, 8)[0]
    c1 = chr(((mfg_raw >> 10) & 0x1F) + 64)
    c2 = chr(((mfg_raw >> 5) & 0x1F) + 64)
    c3 = chr((mfg_raw & 0x1F) + 64)
    mfg = f"{c1}{c2}{c3}" if all("A" <= c <= "Z" for c in (c1, c2, c3)) else f"{mfg_raw:04X}"

    prod_code = struct.unpack_from("<H", edid, 10)[0]
    prod_hex = f"{prod_code:04X}"

    serial_num_u32 = struct.unpack_from("<I", edid, 12)[0]
    desc_serial = ""
    friendly_name = ""

    for offset in (54, 72, 90, 108):
        block = edid[offset : offset + 18]
        if len(block) < 18 or block[:3] != b"\x00\x00\x00":
            continue
        tag = block[3]
        text = block[5:18].decode("ascii", errors="ignore").split("\n", 1)[0].strip("\x00\r\n ")
        if tag == 0xFF and text and not desc_serial:
            desc_serial = text
        elif tag == 0xFC and text and not friendly_name:
            friendly_name = text

    serial = desc_serial or (f"{serial_num_u32:08X}" if serial_num_u32 else "")
    return mfg, prod_hex, serial, friendly_name


def extract_pnp_instance_from_device_id(device_id: str) -> str:
    """从设备接口路径提取 PnP 实例路径，如 `DISPLAY\\DELA0D4\\5&1a2b3c4d&0&UID4353`。"""
    cleaned = (device_id or "").strip()
    if cleaned.startswith("\\\\?\\"):
        cleaned = cleaned[4:]
    if "#{" in cleaned:
        cleaned = cleaned.split("#{", 1)[0]
    return cleaned.replace("#", "\\").strip("\\")


def _read_edid_from_registry(pnp_instance: str) -> bytes | None:
    """从 Windows 注册表读取显示器 EDID 二进制数据。"""
    if sys.platform != "win32" or not pnp_instance:
        return None
    try:
        import winreg

        subkey = rf"SYSTEM\CurrentControlSet\Enum\{pnp_instance}\Device Parameters"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_READ) as key:
            value, reg_type = winreg.QueryValueEx(key, "EDID")
            if reg_type == winreg.REG_BINARY and isinstance(value, (bytes, bytearray)):
                return bytes(value)
    except OSError:
        return None
    return None


class _Win32Apis:
    """延迟绑定并配置 64 位安全的 Win32 API 签名。"""

    def __init__(self) -> None:
        from ctypes import wintypes

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", RECT),
                ("rcWork", RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32),
            ]

        class DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("DeviceName", wintypes.WCHAR * 32),
                ("DeviceString", wintypes.WCHAR * 128),
                ("StateFlags", wintypes.DWORD),
                ("DeviceID", wintypes.WCHAR * 128),
                ("DeviceKey", wintypes.WCHAR * 128),
            ]

        class POWERBROADCAST_SETTING(ctypes.Structure):
            _fields_ = [
                ("PowerSetting", ctypes.c_ubyte * 16),
                ("DataLength", wintypes.DWORD),
                ("Data", ctypes.c_ubyte * 1),
            ]

        self.RECT = RECT
        self.MONITORINFOEXW = MONITORINFOEXW
        self.DISPLAY_DEVICEW = DISPLAY_DEVICEW
        self.POWERBROADCAST_SETTING = POWERBROADCAST_SETTING
        self.MONITORENUMPROC = ctypes.WINFUNCTYPE(
            wintypes.BOOL,
            wintypes.HMONITOR,
            wintypes.HDC,
            ctypes.POINTER(RECT),
            wintypes.LPARAM,
        )

        user32 = ctypes.windll.user32
        self.user32 = user32

        user32.EnumDisplayMonitors.argtypes = [
            wintypes.HDC,
            ctypes.POINTER(RECT),
            self.MONITORENUMPROC,
            wintypes.LPARAM,
        ]
        user32.EnumDisplayMonitors.restype = wintypes.BOOL

        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL

        user32.EnumDisplayDevicesW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(DISPLAY_DEVICEW),
            wintypes.DWORD,
        ]
        user32.EnumDisplayDevicesW.restype = wintypes.BOOL

        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR

        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL

        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL

        self.GetDpiForWindow = getattr(user32, "GetDpiForWindow", None)
        if self.GetDpiForWindow is not None:
            self.GetDpiForWindow.argtypes = [wintypes.HWND]
            self.GetDpiForWindow.restype = wintypes.UINT

        self.RegisterPowerSettingNotification = getattr(user32, "RegisterPowerSettingNotification", None)
        if self.RegisterPowerSettingNotification is not None:
            self.RegisterPowerSettingNotification.argtypes = [
                wintypes.HANDLE,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            self.RegisterPowerSettingNotification.restype = wintypes.HANDLE

        self.UnregisterPowerSettingNotification = getattr(user32, "UnregisterPowerSettingNotification", None)
        if self.UnregisterPowerSettingNotification is not None:
            self.UnregisterPowerSettingNotification.argtypes = [wintypes.HANDLE]
            self.UnregisterPowerSettingNotification.restype = wintypes.BOOL

        self.GetDpiForMonitor = None
        try:
            shcore = ctypes.windll.shcore
            fn = getattr(shcore, "GetDpiForMonitor", None)
            if fn is not None:
                fn.argtypes = [
                    wintypes.HMONITOR,
                    ctypes.c_int,
                    ctypes.POINTER(wintypes.UINT),
                    ctypes.POINTER(wintypes.UINT),
                ]
                fn.restype = ctypes.c_long
                self.GetDpiForMonitor = fn
        except Exception:
            self.GetDpiForMonitor = None


_WIN32_APIS: _Win32Apis | None = None


def _get_win32_apis() -> _Win32Apis | None:
    global _WIN32_APIS
    if sys.platform != "win32":
        return None
    if _WIN32_APIS is None:
        _WIN32_APIS = _Win32Apis()
    return _WIN32_APIS


def _build_win32_monitor_info(api: _Win32Apis, hmonitor: int) -> MonitorInfo | None:
    from ctypes import wintypes

    mi = api.MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(api.MONITORINFOEXW)
    if not api.user32.GetMonitorInfoW(hmonitor, ctypes.byref(mi)):
        return None

    device_name = mi.szDevice
    work = mi.rcWork
    work_area = (work.left, work.top, max(1, work.right - work.left), max(1, work.bottom - work.top))
    is_primary = bool(mi.dwFlags & MONITORINFOF_PRIMARY)

    dpi = 96
    if api.GetDpiForMonitor is not None:
        dpi_x = wintypes.UINT(96)
        dpi_y = wintypes.UINT(96)
        if api.GetDpiForMonitor(hmonitor, MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
            if dpi_x.value > 0:
                dpi = int(dpi_x.value)

    dd = api.DISPLAY_DEVICEW()
    dd.cb = ctypes.sizeof(api.DISPLAY_DEVICEW)
    raw_device_id = ""
    friendly_name = ""
    if api.user32.EnumDisplayDevicesW(device_name, 0, ctypes.byref(dd), EDD_GET_DEVICE_INTERFACE_NAME):
        raw_device_id = dd.DeviceID or ""
        friendly_name = (dd.DeviceString or "").strip()
    if not raw_device_id:
        dd2 = api.DISPLAY_DEVICEW()
        dd2.cb = ctypes.sizeof(api.DISPLAY_DEVICEW)
        if api.user32.EnumDisplayDevicesW(device_name, 0, ctypes.byref(dd2), 0):
            raw_device_id = dd2.DeviceID or ""
            friendly_name = friendly_name or (dd2.DeviceString or "").strip()

    pnp_instance = extract_pnp_instance_from_device_id(raw_device_id)
    edid_bytes = _read_edid_from_registry(pnp_instance)
    edid_parsed = parse_edid(edid_bytes) if edid_bytes else None

    if edid_parsed:
        mfg, prod_hex, serial, edid_name = edid_parsed
        if edid_name:
            friendly_name = edid_name
        if serial:
            monitor_id = f"EDID:{mfg}:{prod_hex}:{serial}"
        elif pnp_instance:
            monitor_id = f"PNP:{pnp_instance}"
        else:
            monitor_id = f"EDID:{mfg}:{prod_hex}:{device_name}"
    elif pnp_instance:
        monitor_id = f"PNP:{pnp_instance}"
    else:
        monitor_id = f"DEV:{device_name}:{friendly_name or 'Generic'}"

    return MonitorInfo(
        monitor_id=monitor_id,
        device_name=device_name,
        device_id=pnp_instance or raw_device_id,
        friendly_name=friendly_name or device_name,
        work_area=work_area,
        dpi=dpi,
        is_primary=is_primary,
        handle=int(hmonitor),
    )


def _enumerate_qt_monitors() -> list[MonitorInfo]:
    """非 Windows 平台使用 Qt QScreen 枚举显示器作为兼容层。"""
    from PySide6.QtGui import QGuiApplication

    screens = QGuiApplication.screens()
    primary = QGuiApplication.primaryScreen()
    result: list[MonitorInfo] = []
    for idx, scr in enumerate(screens):
        avail = scr.availableGeometry()
        mfg = (scr.manufacturer() or "").strip()
        model = (scr.model() or "").strip()
        serial = (scr.serialNumber() or "").strip()
        name = (scr.name() or f"SCREEN_{idx}").strip()
        if mfg or model or serial:
            monitor_id = f"QT:{mfg}:{model}:{serial or name}"
        else:
            monitor_id = f"QT:{name}"
        result.append(
            MonitorInfo(
                monitor_id=monitor_id,
                device_name=name,
                device_id=name,
                friendly_name=" ".join(part for part in (mfg, model) if part) or name,
                work_area=(avail.x(), avail.y(), max(1, avail.width()), max(1, avail.height())),
                dpi=max(72, int(round(scr.logicalDotsPerInch() or 96))),
                is_primary=(scr is primary),
                handle=idx + 1,
            )
        )
    return result


def enumerate_monitors() -> list[MonitorInfo]:
    """枚举当前系统所有活动显示器。"""
    api = _get_win32_apis()
    if api is None:
        return _enumerate_qt_monitors()

    handles: list[int] = []

    def _cb(hmon, _hdc, _lprc, _lparam) -> bool:
        handles.append(int(hmon))
        return True

    proc = api.MONITORENUMPROC(_cb)
    api.user32.EnumDisplayMonitors(None, None, proc, 0)

    monitors: list[MonitorInfo] = []
    for hmon in handles:
        info = _build_win32_monitor_info(api, hmon)
        if info is not None:
            monitors.append(info)
    return monitors


def get_window_physical_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """获取窗口在虚拟桌面中的原生 Win32 物理像素矩形 (x, y, width, height)。"""
    api = _get_win32_apis()
    if api is None or not hwnd:
        return None
    rect = api.RECT()
    if not api.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (rect.left, rect.top, max(1, rect.right - rect.left), max(1, rect.bottom - rect.top))


def _pick_monitor_by_rect(
    monitors: list[MonitorInfo],
    rect: tuple[int, int, int, int],
) -> MonitorInfo:
    """根据矩形与显示器工作区的最大交集面积（或最近中心）选择所属显示器。"""
    rx, ry, rw, rh = rect
    cx = rx + rw / 2.0
    cy = ry + rh / 2.0
    best_mon = monitors[0]
    best_area = -1
    best_dist = float("inf")
    for mon in monitors:
        mx, my, mw, mh = mon.work_area
        ix = max(0, min(rx + rw, mx + mw) - max(rx, mx))
        iy = max(0, min(ry + rh, my + mh) - max(ry, my))
        area = ix * iy
        dist = (cx - (mx + mw / 2.0)) ** 2 + (cy - (my + mh / 2.0)) ** 2
        if area > best_area or (area == best_area and dist < best_dist):
            best_area = area
            best_dist = dist
            best_mon = mon
    return best_mon


def get_monitor_for_window(
    hwnd: int,
    monitors: list[MonitorInfo] | None = None,
    fallback_rect: tuple[int, int, int, int] | None = None,
) -> MonitorInfo | None:
    """查找窗口当前所在的显示器。"""
    all_monitors = monitors if monitors is not None else enumerate_monitors()
    if not all_monitors:
        return None

    api = _get_win32_apis()
    if api is not None and hwnd:
        hmon = int(api.user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) or 0)
        if hmon:
            for mon in all_monitors:
                if mon.handle == hmon:
                    return mon
            built = _build_win32_monitor_info(api, hmon)
            if built is not None:
                return built

    if fallback_rect is not None:
        return _pick_monitor_by_rect(all_monitors, fallback_rect)

    for mon in all_monitors:
        if mon.is_primary:
            return mon
    return all_monitors[0]


def compute_relative_position(win_x: int, win_y: int, monitor: MonitorInfo) -> tuple[float, float]:
    """计算窗口左上角相对于显示器 WorkArea 的归一化比例 (rel_x, rel_y)。"""
    work_x, work_y, work_w, work_h = monitor.work_area
    rel_x = (win_x - work_x) / float(max(1, work_w))
    rel_y = (win_y - work_y) / float(max(1, work_h))
    return round(rel_x, 6), round(rel_y, 6)


def find_target_monitor(
    monitors: list[MonitorInfo],
    monitor_id: str | None,
    device_id: str | None = None,
    friendly_name: str | None = None,
    is_primary: bool | None = None,
) -> tuple[MonitorInfo | None, bool]:
    """
    按硬件唯一标识匹配目标显示器。

    返回 `(匹配到的 MonitorInfo 或 None, 是否命中记录的硬件标识)`：
    若未命中目标显示器，返回 `(None, False)`，由调用方决定临时回退而不覆盖原硬件标识。
    """
    if not monitors:
        return None, False

    if monitor_id:
        for mon in monitors:
            if mon.monitor_id == monitor_id:
                return mon, True

    if device_id:
        for mon in monitors:
            if mon.device_id and mon.device_id == device_id:
                return mon, True

    if friendly_name:
        candidates = [mon for mon in monitors if mon.friendly_name == friendly_name]
        if len(candidates) == 1:
            return candidates[0], True
        if len(candidates) > 1 and is_primary is not None:
            primary_matches = [mon for mon in candidates if mon.is_primary == is_primary]
            if len(primary_matches) == 1:
                return primary_matches[0], True

    return None, False


def compute_restored_rect(
    rel_x: float,
    rel_y: float,
    logical_w: int,
    logical_h: int,
    target_monitor: MonitorInfo,
) -> tuple[int, int, int, int]:
    """根据目标显示器当前 WorkArea 与 DPI，将相对比例还原为绝对坐标与尺寸。"""
    work_x, work_y, work_w, work_h = target_monitor.work_area
    scale = max(0.5, target_monitor.dpi / 96.0)
    target_w = max(1, int(round(logical_w * scale)))
    target_h = max(1, int(round(logical_h * scale)))

    raw_x = int(round(work_x + rel_x * work_w))
    raw_y = int(round(work_y + rel_y * work_h))

    max_x = work_x + max(0, work_w - min(target_w, work_w))
    max_y = work_y + max(0, work_h - min(target_h, work_h))
    clamped_x = max(work_x, min(raw_x, max_x))
    clamped_y = max(work_y, min(raw_y, max_y))
    return clamped_x, clamped_y, target_w, target_h


def apply_native_window_bounds(hwnd: int, x: int, y: int, width: int, height: int) -> bool:
    """
    直接调用 Win32 SetWindowPos 设置物理像素位置与尺寸，绕过 UI 框架边界吸附；
    跨 DPI 显示器迁移时进行二次定位，抵消 WM_DPICHANGED 自动建议矩形造成的偏移。
    """
    api = _get_win32_apis()
    if api is None or not hwnd:
        return False

    flags = SWP_NOZORDER | SWP_NOACTIVATE
    before_dpi = int(api.GetDpiForWindow(hwnd)) if api.GetDpiForWindow is not None else 0
    ok = bool(api.user32.SetWindowPos(hwnd, None, x, y, width, height, flags))
    after_dpi = int(api.GetDpiForWindow(hwnd)) if api.GetDpiForWindow is not None else 0

    # 跨屏导致 DPI 变化时，第一次 SetWindowPos 内部会触发 WM_DPICHANGED；
    # 在新 DPI 上下文生效后再执行一次 SetWindowPos 确保坐标与物理尺寸精确落位。
    if ok and (before_dpi != after_dpi or before_dpi == 0):
        ok = bool(api.user32.SetWindowPos(hwnd, None, x, y, width, height, flags))
    return ok


def register_display_power_notification(hwnd: int) -> int:
    """注册显示器开关电源广播通知，用于在仅显示器休眠唤醒时触发位置恢复。"""
    api = _get_win32_apis()
    if api is None or not hwnd or api.RegisterPowerSettingNotification is None:
        return 0
    guid_buf = (ctypes.c_ubyte * 16).from_buffer_copy(_GUID_CONSOLE_DISPLAY_STATE_LE)
    handle = api.RegisterPowerSettingNotification(hwnd, ctypes.byref(guid_buf), DEVICE_NOTIFY_WINDOW_HANDLE)
    return int(handle or 0)


def unregister_power_notification(handle: int) -> None:
    """注销电源广播通知句柄。"""
    if not handle:
        return
    api = _get_win32_apis()
    if api is not None and api.UnregisterPowerSettingNotification is not None:
        api.UnregisterPowerSettingNotification(handle)


def should_restore_for_win32_message(msg_id: int, w_param: int, l_param: int) -> bool:
    """判断拦截到的 Win32 系统消息是否表示多屏布局或显示电源恢复。"""
    if msg_id == WM_DISPLAYCHANGE:
        return True
    if msg_id == WM_DPICHANGED:
        return True
    if msg_id == WM_SETTINGCHANGE and w_param == SPI_SETWORKAREA:
        return True
    if msg_id == WM_POWERBROADCAST:
        if w_param in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
            return True
        if w_param == PBT_POWERSETTINGCHANGE and l_param:
            api = _get_win32_apis()
            if api is not None:
                setting = api.POWERBROADCAST_SETTING.from_address(l_param)
                guid_bytes = bytes(setting.PowerSetting)
                if guid_bytes in (_GUID_CONSOLE_DISPLAY_STATE_LE, _GUID_MONITOR_POWER_ON_LE):
                    if setting.DataLength >= 4:
                        data_offset = type(setting).Data.offset
                        state = ctypes.c_uint32.from_address(l_param + data_offset).value
                        return state == 1
    return False
