"""Thin ctypes layer over the Win32 API. Importable everywhere; Win32Backend() raises on non-Windows
(tests inject a fake backend instead)."""
from __future__ import annotations

import ctypes
import struct
import sys
from typing import Any

IS_WINDOWS = sys.platform == "win32"

MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP = 0x0080, 0x0100
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004
VK_MENU = 0x12
EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0x90, 0xA3, 0xA5}
_CURSOR_IDS = {"arrow": 32512, "ibeam": 32513, "wait": 32514, "cross": 32515, "sizenwse": 32642, "sizenesw": 32643,
               "sizewe": 32644, "sizens": 32645, "sizeall": 32646, "no": 32648, "hand": 32649,
               "appstarting": 32650, "help": 32651}

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _IU(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _IU)]

    class CURSORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", wintypes.HANDLE),
                    ("ptScreenPos", wintypes.POINT)]

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    for _fn in ("IsWindowVisible", "IsIconic", "IsZoomed", "GetWindowTextLengthW", "SetForegroundWindow"):
        getattr(user32, _fn).argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.LoadCursorW.restype = wintypes.HANDLE
    user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    shell32.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.LPCWSTR, ctypes.c_int]
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    # explicit prototypes: pointer-sized handles must not be truncated to C int on 64-bit Windows
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
    user32.VkKeyScanW.restype = ctypes.c_short
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorInfo.argtypes = [ctypes.POINTER(CURSORINFO)]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ULONG_PTR]
    user32.LockWorkStation.restype = wintypes.BOOL


def set_dpi_aware() -> None:
    """Physical-pixel coordinates (matches screen capture) on high-DPI displays."""
    if not IS_WINDOWS:
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
    except Exception:
        try:
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass


def is_admin() -> bool:
    try:
        return bool(IS_WINDOWS and ctypes.WinDLL("shell32").IsUserAnAdmin())
    except Exception:
        return False


class Win32Backend:
    """Everything the InputController / controllers need from Windows."""

    def __init__(self) -> None:
        if not IS_WINDOWS:
            raise RuntimeError("Win32Backend is Windows-only")
        set_dpi_aware()
        self._cursor_handles = {}
        for name, cid in _CURSOR_IDS.items():
            h = user32.LoadCursorW(None, ctypes.c_void_p(cid))
            if h:
                self._cursor_handles[int(h)] = name

    # --- mouse -----------------------------------------------------------------------
    @staticmethod
    def _send(*inputs: Any) -> None:
        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    @staticmethod
    def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> Any:
        i = INPUT(type=0)
        i.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        return i

    def cursor_pos(self) -> tuple[int, int]:
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def virtual_rect(self) -> tuple[int, int, int, int]:
        g = user32.GetSystemMetrics
        return g(76), g(77), g(78), g(79)

    def move_abs(self, x: int, y: int) -> None:
        vx, vy, vw, vh = self.virtual_rect()
        nx = int(round((x - vx) * 65535 / max(vw - 1, 1)))
        ny = int(round((y - vy) * 65535 / max(vh - 1, 1)))
        self._send(self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny))

    def button(self, name: str, down: bool) -> None:
        table = {"left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, 0), "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, 0),
                 "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, 0),
                 "x1": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, 1), "x2": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, 2)}
        d, u, data = table[name]
        self._send(self._mouse(d if down else u, data=data))

    def wheel(self, dx_units: int, dy_units: int) -> None:
        ev = []
        if dy_units:
            ev.append(self._mouse(MOUSEEVENTF_WHEEL, data=dy_units))
        if dx_units:
            ev.append(self._mouse(MOUSEEVENTF_HWHEEL, data=dx_units))
        if ev:
            self._send(*ev)

    # --- keyboard ----------------------------------------------------------------------
    def key(self, vk: int, down: bool) -> None:
        flags = (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0) | (0 if down else KEYEVENTF_KEYUP)
        scan = user32.MapVirtualKeyW(vk, 0)
        i = INPUT(type=1)
        i.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
        self._send(i)

    def unicode(self, code_unit: int, down: bool) -> None:
        i = INPUT(type=1)
        i.ki = KEYBDINPUT(0, code_unit, KEYEVENTF_UNICODE | (0 if down else KEYEVENTF_KEYUP), 0, 0)
        self._send(i)

    def vk_for_char(self, ch: str) -> tuple[int, bool] | None:
        r = user32.VkKeyScanW(ch)
        if r == -1 or r == 0xFFFF:
            return None
        return r & 0xFF, bool((r >> 8) & 1)

    # --- cursor appearance ---------------------------------------------------------------
    def cursor_state(self) -> tuple[bool, str]:
        ci = CURSORINFO()
        ci.cbSize = ctypes.sizeof(CURSORINFO)
        if not user32.GetCursorInfo(ctypes.byref(ci)):
            return True, "arrow"
        visible = bool(ci.flags & 1)
        return visible, self._cursor_handles.get(int(ci.hCursor or 0), "arrow")


# --- windows / system helpers (module-level; guarded) -----------------------------------------
def lock_workstation() -> None:
    user32.LockWorkStation()


def suspend(hibernate: bool) -> None:
    ctypes.WinDLL("powrprof").SetSuspendState(bool(hibernate), False, False)


def input_desktop_locked() -> bool | None:
    """Return whether this process's Windows session is locked.

    Uses the native WTSSessionInfoEx API (info class 25). The pywin32
    win32ts wrapper in this installation does not expose that info class.
    """

    if not IS_WINDOWS:
        return None

    try:
        # Identify the Windows session containing this agent process.
        sid = wintypes.DWORD()
        kernel32.GetCurrentProcessId.restype = wintypes.DWORD
        kernel32.ProcessIdToSessionId.argtypes = [
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.ProcessIdToSessionId.restype = wintypes.BOOL

        pid = kernel32.GetCurrentProcessId()

        if not kernel32.ProcessIdToSessionId(pid, ctypes.byref(sid)):
            return None

        wts = ctypes.WinDLL("wtsapi32", use_last_error=True)

        query = wts.WTSQuerySessionInformationW
        query.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.DWORD),
        ]
        query.restype = wintypes.BOOL

        free_mem = wts.WTSFreeMemory
        free_mem.argtypes = [ctypes.c_void_p]
        free_mem.restype = None

        buf = ctypes.c_void_p()
        returned = wintypes.DWORD()

        # WTSSessionInfoEx = 25
        ok = query(
            None,
            sid.value,
            25,
            ctypes.byref(buf),
            ctypes.byref(returned),
        )

        if not ok or not buf.value:
            return None

        try:
            # WTSINFOEX:
            #   DWORD Level                  offset 0
            #   WTSINFOEX_LEVEL1_W          offset 4
            #
            # WTSINFOEX_LEVEL1_W:
            #   ULONG SessionId             offset 0
            #   WTS_CONNECTSTATE_CLASS      offset 4
            #   LONG SessionFlags           offset 8
            #
            # Therefore SessionFlags is at offset 12 in WTSINFOEX.
            if returned.value < 16:
                return None

            level = ctypes.c_uint32.from_address(buf.value).value
            if level != 1:
                return None

            session_flags = ctypes.c_int32.from_address(
                buf.value + 16
            ).value

            # 0 = locked, 1 = unlocked
            if session_flags == 0:
                return True
            if session_flags == 1:
                return False

            return None

        finally:
            free_mem(buf)

    except Exception:
        return None

def foreground_title() -> str:
    if not IS_WINDOWS:
        return ""
    hwnd = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(hwnd) if hwnd else 0
    if not n:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def enum_windows() -> list[dict]:
    if not IS_WINDOWS:
        return []
    out: list[dict] = []
    fg = user32.GetForegroundWindow()
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        ex = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
        appwin = bool(ex & 0x40000)
        if (ex & 0x80 and not appwin) or (user32.GetWindow(hwnd, 4) and not appwin):  # TOOLWINDOW / owned
            return True
        cloaked = wintypes.DWORD(0)
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        out.append({"hwnd": int(hwnd or 0), "pid": int(pid.value), "title": buf.value,
                    "minimized": bool(user32.IsIconic(hwnd)), "maximized": bool(user32.IsZoomed(hwnd)),
                    "focused": hwnd == fg})
        return True

    user32.EnumWindows(proc(cb), 0)
    return out


def window_action(hwnd: int, action: str) -> None:
    h = wintypes.HWND(hwnd)
    if action == "close":
        user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE (graceful)
    elif action == "minimize":
        user32.ShowWindow(h, 6)
    elif action == "maximize":
        user32.ShowWindow(h, 3)
    elif action == "restore":
        user32.ShowWindow(h, 9)
    elif action == "focus":
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)
        user32.keybd_event(VK_MENU, 0, 0, 0)  # lets SetForegroundWindow succeed
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        user32.SetForegroundWindow(h)
    else:
        raise ValueError(action)


def shell_execute(target: str, params: str = "") -> bool:
    r = shell32.ShellExecuteW(None, "open", target, params or None, None, 1)
    return (r or 0) > 32



def fallback_cursor_image() -> dict:
    """Supply a visible arrow when native cursor artwork cannot be captured."""
    import base64
    import io
    from PIL import Image, ImageDraw

    size = 32
    image = Image.new("RGBA", (size, size))
    ImageDraw.Draw(image).polygon(
        [(1, 1), (1, 23), (7, 17), (11, 26), (15, 24), (11, 15), (19, 15)],
        fill="white",
        outline="black",
        width=2,
    )
    output = io.BytesIO()
    image.save(output, format="PNG")
    return {"png": base64.b64encode(output.getvalue()).decode("ascii"), "hx": 1, "hy": 1, "w": size, "h": size}


def cursor_rgba_from_backgrounds(black: bytes, white: bytes) -> bytes:
    """Recover cursor color and alpha from RGB captures over black and white backgrounds."""
    rgba = bytearray(len(black) // 3 * 4)

    def as_float32(value: float) -> float:
        return struct.unpack("f", struct.pack("f", value))[0]

    for pixel in range(len(black) // 3):
        offset, target = pixel * 3, pixel * 4
        differences = (white[offset] - black[offset], white[offset + 1] - black[offset + 1],
                       white[offset + 2] - black[offset + 2])
        mean_difference = as_float32(sum(differences) / 3.0)
        alpha = max(0.0, min(255.0, as_float32(255.0 - mean_difference)))
        denominator = max(alpha, 1.0)
        rgba[target] = max(0, min(255, int(as_float32(as_float32(black[offset] * 255.0) / denominator))))
        rgba[target + 1] = max(0, min(255, int(as_float32(as_float32(black[offset + 1] * 255.0) / denominator))))
        rgba[target + 2] = max(0, min(255, int(as_float32(as_float32(black[offset + 2] * 255.0) / denominator))))
        rgba[target + 3] = int(alpha)
    return bytes(rgba)


def cursor_image() -> dict | None:
    """Capture the current Windows pointer artwork and its actual click hotspot."""
    if not IS_WINDOWS:
        return None
    import base64
    import io
    import win32gui
    import win32ui
    from PIL import Image
    flags, handle, _ = win32gui.GetCursorInfo()
    if not handle:
        return None
    icon, hx, hy, mask, color = win32gui.GetIconInfo(handle)
    try:
        source = color or mask
        info = win32gui.GetObject(source)
        width, height = info.bmWidth, info.bmHeight if color else info.bmHeight // 2
        if not (0 < width <= 512 and 0 < height <= 512):
            return None
        images = []
        for background in (0, 0xFFFFFF):
            dc = win32ui.CreateDCFromHandle(win32gui.GetDC(0))
            mem = dc.CreateCompatibleDC()
            bmp = win32ui.CreateBitmap()
            bmp.CreateCompatibleBitmap(dc, width, height)
            old = mem.SelectObject(bmp)
            try:
                mem.FillSolidRect((0, 0, width, height), background)
                win32gui.DrawIconEx(mem.GetSafeHdc(), 0, 0, handle, width, height, 0, None, 3)
                images.append(Image.frombytes("RGB", (width, height), bmp.GetBitmapBits(True), "raw", "BGRX"))
            finally:
                mem.SelectObject(old)
                win32gui.DeleteObject(bmp.GetHandle())
                mem.DeleteDC()
                win32gui.ReleaseDC(0, dc.GetSafeHdc())

        rgba = cursor_rgba_from_backgrounds(images[0].tobytes(), images[1].tobytes())
        output = io.BytesIO()
        Image.frombytes("RGBA", (width, height), rgba).save(output, format='PNG')
        return {'png': base64.b64encode(output.getvalue()).decode('ascii'), 'hx': hx, 'hy': hy, 'w': width, 'h': height}
    finally:
        for bitmap in (mask, color):
            if bitmap:
                win32gui.DeleteObject(bitmap)

