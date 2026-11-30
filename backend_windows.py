"""
Sterowanie oknami w Windows 10/11 przez WinAPI (ctypes). Tylko biblioteka standardowa.

Aplikację w profilu identyfikuje nazwa pliku .exe bez rozszerzenia, np. "msedge", "notepad",
"Code", "explorer". Opcjonalnie "path" - pełna ścieżka do .exe (zapisywana automatycznie).
"""
import ctypes
import os
import shutil
import socket
import threading
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from pngenc import encode_png

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
version = ctypes.WinDLL("version")

HWND = wintypes.HWND
UINT = wintypes.UINT
DWORD = wintypes.DWORD
BOOL = wintypes.BOOL
LPARAM = wintypes.LPARAM
WPARAM = wintypes.WPARAM


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", DWORD)]


WNDENUMPROC = ctypes.WINFUNCTYPE(BOOL, HWND, LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), LPARAM)


def _proto(fn, restype, *argtypes):
    fn.restype = restype
    fn.argtypes = list(argtypes)
    return fn


_proto(user32.EnumWindows, BOOL, WNDENUMPROC, LPARAM)
_proto(user32.IsWindowVisible, BOOL, HWND)
_proto(user32.IsWindow, BOOL, HWND)
_proto(user32.IsIconic, BOOL, HWND)
_proto(user32.IsZoomed, BOOL, HWND)
_proto(user32.GetWindow, HWND, HWND, UINT)
_proto(user32.GetWindowLongW, ctypes.c_long, HWND, ctypes.c_int)
_proto(user32.GetWindowTextLengthW, ctypes.c_int, HWND)
_proto(user32.GetWindowTextW, ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int)
_proto(user32.GetClassNameW, ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int)
_proto(user32.GetWindowThreadProcessId, DWORD, HWND, ctypes.POINTER(DWORD))
_proto(user32.GetWindowRect, BOOL, HWND, ctypes.POINTER(RECT))
_proto(user32.SetWindowPos, BOOL, HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, UINT)
_proto(user32.ShowWindow, BOOL, HWND, ctypes.c_int)
_proto(user32.ShowWindowAsync, BOOL, HWND, ctypes.c_int)
_proto(user32.SetForegroundWindow, BOOL, HWND)
_proto(user32.GetForegroundWindow, HWND)
_proto(user32.BringWindowToTop, BOOL, HWND)
_proto(user32.AttachThreadInput, BOOL, DWORD, DWORD, BOOL)
_proto(user32.PostMessageW, BOOL, HWND, UINT, WPARAM, LPARAM)
_proto(user32.keybd_event, None, wintypes.BYTE, wintypes.BYTE, DWORD, ctypes.c_size_t)
_proto(user32.EnumDisplayMonitors, BOOL, wintypes.HDC, ctypes.c_void_p, MONITORENUMPROC, LPARAM)
_proto(user32.GetMonitorInfoW, BOOL, wintypes.HMONITOR, ctypes.POINTER(MONITORINFO))
_proto(user32.MessageBoxW, ctypes.c_int, HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, UINT)
_proto(kernel32.OpenProcess, wintypes.HANDLE, DWORD, BOOL, DWORD)
_proto(kernel32.QueryFullProcessImageNameW, BOOL, wintypes.HANDLE, DWORD, wintypes.LPWSTR, ctypes.POINTER(DWORD))
_proto(kernel32.CloseHandle, BOOL, wintypes.HANDLE)
_proto(kernel32.GetCurrentThreadId, DWORD)
_proto(dwmapi.DwmGetWindowAttribute, ctypes.c_long, HWND, DWORD, ctypes.c_void_p, DWORD)
_proto(version.GetFileVersionInfoSizeW, DWORD, wintypes.LPCWSTR, ctypes.POINTER(DWORD))
_proto(version.GetFileVersionInfoW, BOOL, wintypes.LPCWSTR, DWORD, DWORD, ctypes.c_void_p)
_proto(version.VerQueryValueW, BOOL, ctypes.c_void_p, wintypes.LPCWSTR,
       ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(UINT))

try:  # niedokumentowane, ale dostępne od XP - okno z limitem czasu
    MessageBoxTimeoutW = _proto(user32.MessageBoxTimeoutW, ctypes.c_int, HWND, wintypes.LPCWSTR,
                                wintypes.LPCWSTR, UINT, wintypes.WORD, DWORD)
except AttributeError:
    MessageBoxTimeoutW = None

GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
SW_RESTORE = 9
SW_SHOWMINNOACTIVE = 7
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)
WM_CLOSE = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MONITORINFOF_PRIMARY = 1
MB_YESNO, MB_ICONQUESTION, MB_SETFOREGROUND, MB_TOPMOST = 0x4, 0x20, 0x10000, 0x40000
IDYES = 6
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

# Okna systemowe, których nie ruszamy i nie zapisujemy
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow"}
SKIP_EXES = {"applicationframehost", "textinputhost", "shellexperiencehost",
             "startmenuexperiencehost", "searchhost", "searchapp", "lockapp",
             "systemsettings", "widgets", "gamebar"}


# --------------------------------------------------------------------------
# Głośność: Core Audio (IAudioEndpointVolume) przez surowe wywołania COM
# --------------------------------------------------------------------------
ole32 = ctypes.WinDLL("ole32")


class GUID(ctypes.Structure):
    _fields_ = [("Data1", DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


_proto(ole32.CoInitializeEx, ctypes.c_long, ctypes.c_void_p, DWORD)
_proto(ole32.CoUninitialize, None)
_proto(ole32.CLSIDFromString, ctypes.c_long, wintypes.LPCWSTR, ctypes.POINTER(GUID))
_proto(ole32.CoCreateInstance, ctypes.c_long, ctypes.POINTER(GUID), ctypes.c_void_p, DWORD,
       ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))


def _guid(s):
    g = GUID()
    ole32.CLSIDFromString(s, ctypes.byref(g))
    return g


CLSID_MMDeviceEnumerator = _guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
IID_IMMDeviceEnumerator = _guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
IID_IAudioEndpointVolume = _guid("{5CDF2C82-841E-4546-9722-0CF74078229A}")
CLSCTX_ALL = 23


def _vcall(obj, index, *argtypes):
    """Metoda nr [index] z tablicy wirtualnej obiektu COM."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtbl[index])
    return lambda *a: fn(obj, *a)


def _check(hr, what):
    if hr < 0:
        raise OSError(f"{what}: błąd 0x{hr & 0xFFFFFFFF:08X}")


class _EndpointVolume:
    """with _EndpointVolume() as v: v.get(), v.set(0.5), v.muted(), v.set_mute(True)"""

    def __enter__(self):
        ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED (każdy wątek HTTP osobno)
        self._objs = []
        enum = ctypes.c_void_p()
        _check(ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                                      ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enum)),
               "MMDeviceEnumerator")
        self._objs.append(enum)
        dev = ctypes.c_void_p()
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender=0, eMultimedia=1)
        _check(_vcall(enum, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
            0, 1, ctypes.byref(dev)), "Brak domyślnego urządzenia audio")
        self._objs.append(dev)
        vol = ctypes.c_void_p()
        # IMMDevice::Activate(IID_IAudioEndpointVolume, CLSCTX_ALL, NULL, &vol)
        _check(_vcall(dev, 3, ctypes.POINTER(GUID), DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            ctypes.byref(IID_IAudioEndpointVolume), CLSCTX_ALL, None, ctypes.byref(vol)), "IAudioEndpointVolume")
        self._objs.append(vol)
        self.vol = vol
        return self

    def __exit__(self, *exc):
        for o in reversed(self._objs):
            if o:
                _vcall(o, 2)()  # IUnknown::Release
        ole32.CoUninitialize()

    def get(self):
        f = ctypes.c_float()
        _check(_vcall(self.vol, 9, ctypes.POINTER(ctypes.c_float))(ctypes.byref(f)), "GetMasterVolume")
        return f.value

    def set(self, level):
        _check(_vcall(self.vol, 7, ctypes.c_float, ctypes.c_void_p)(
            ctypes.c_float(max(0.0, min(1.0, level))), None), "SetMasterVolume")

    def muted(self):
        b = BOOL()
        _check(_vcall(self.vol, 15, ctypes.POINTER(BOOL))(ctypes.byref(b)), "GetMute")
        return bool(b.value)

    def set_mute(self, on):
        _check(_vcall(self.vol, 14, BOOL, ctypes.c_void_p)(bool(on), None), "SetMute")


# Wirtualne klawisze multimedialne - działają z każdym odtwarzaczem (Spotify, YouTube, Groove...)
VK_MEDIA = {"playpause": 0xB3, "next": 0xB0, "prev": 0xB1}
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x1, 0x2


def _press(vk):
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)


# --------------------------------------------------------------------------
# Stan komputera, szybkie akcje, schowek, zrzut ekranu
# --------------------------------------------------------------------------
gdi32 = ctypes.WinDLL("gdi32")
powrprof = ctypes.WinDLL("powrprof")


class FILETIME(ctypes.Structure):
    _fields_ = [("lo", DWORD), ("hi", DWORD)]

    def value(self):
        return (self.hi << 32) | self.lo


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", DWORD), ("dwMemoryLoad", DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", DWORD), ("BatteryFullLifeTime", DWORD)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", DWORD),
                ("biSizeImage", DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", DWORD), ("biClrImportant", DWORD)]


_proto(kernel32.GetSystemTimes, BOOL, ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME))
_proto(kernel32.GlobalMemoryStatusEx, BOOL, ctypes.POINTER(MEMORYSTATUSEX))
_proto(kernel32.GetSystemPowerStatus, BOOL, ctypes.POINTER(SYSTEM_POWER_STATUS))
_proto(kernel32.GetTickCount64, ctypes.c_ulonglong)
_proto(kernel32.GlobalAlloc, wintypes.HGLOBAL, UINT, ctypes.c_size_t)
_proto(kernel32.GlobalLock, ctypes.c_void_p, wintypes.HGLOBAL)
_proto(kernel32.GlobalUnlock, BOOL, wintypes.HGLOBAL)
_proto(kernel32.GlobalFree, wintypes.HGLOBAL, wintypes.HGLOBAL)
_proto(user32.LockWorkStation, BOOL)
_proto(user32.OpenClipboard, BOOL, HWND)
_proto(user32.CloseClipboard, BOOL)
_proto(user32.EmptyClipboard, BOOL)
_proto(user32.GetClipboardData, wintypes.HANDLE, UINT)
_proto(user32.SetClipboardData, wintypes.HANDLE, UINT, wintypes.HANDLE)
_proto(user32.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
_proto(user32.GetDC, wintypes.HDC, HWND)
_proto(user32.ReleaseDC, ctypes.c_int, HWND, wintypes.HDC)
_proto(gdi32.CreateCompatibleDC, wintypes.HDC, wintypes.HDC)
_proto(gdi32.CreateCompatibleBitmap, wintypes.HBITMAP, wintypes.HDC, ctypes.c_int, ctypes.c_int)
_proto(gdi32.SelectObject, wintypes.HGDIOBJ, wintypes.HDC, wintypes.HGDIOBJ)
_proto(gdi32.SetStretchBltMode, ctypes.c_int, wintypes.HDC, ctypes.c_int)
_proto(gdi32.StretchBlt, BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
       wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, DWORD)
_proto(gdi32.GetDIBits, ctypes.c_int, wintypes.HDC, wintypes.HBITMAP, UINT, UINT, ctypes.c_void_p,
       ctypes.POINTER(BITMAPINFOHEADER), UINT)
_proto(gdi32.DeleteObject, BOOL, wintypes.HGDIOBJ)
_proto(gdi32.DeleteDC, BOOL, wintypes.HDC)
_proto(powrprof.SetSuspendState, ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte)

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
HWND_BROADCAST = ctypes.c_void_p(0xFFFF)
WM_SYSCOMMAND, SC_MONITORPOWER = 0x0112, 0xF170
SRCCOPY, CAPTUREBLT, HALFTONE = 0x00CC0020, 0x40000000, 4
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
SCREENSHOT_MAX_W = 1600


def _clipboard_open():
    for _ in range(10):  # schowek bywa chwilowo zajęty przez inny program
        if user32.OpenClipboard(None):
            return
        time.sleep(0.05)
    raise OSError("Schowek jest zajęty przez inny program")


def _clipboard_get():
    _clipboard_open()
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p) if p else ""
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def _clipboard_set(text):
    data = (text or "").encode("utf-16-le") + b"\x00\x00"
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        raise OSError("Brak pamięci na schowek")
    p = kernel32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    kernel32.GlobalUnlock(h)
    _clipboard_open()
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            kernel32.GlobalFree(h)
            raise OSError("Nie udało się ustawić schowka")
        # po udanym SetClipboardData pamięć należy do systemu - nie zwalniamy jej
    finally:
        user32.CloseClipboard()


def _screenshot_png():
    """Wszystkie monitory, zmniejszone do 1600 px szerokości, jako PNG."""
    x, y = user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    w, h = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN), user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    scale = min(1.0, SCREENSHOT_MAX_W / max(1, w))
    w2, h2 = max(1, int(w * scale)), max(1, int(h * scale))
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w2, h2)
    old = gdi32.SelectObject(mem, bmp)
    try:
        gdi32.SetStretchBltMode(mem, HALFTONE)
        if not gdi32.StretchBlt(mem, 0, 0, w2, h2, screen, x, y, w, h, SRCCOPY | CAPTUREBLT):
            raise OSError("Nie udało się skopiować ekranu")
        bih = BITMAPINFOHEADER()
        bih.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bih.biWidth, bih.biHeight = w2, -h2  # ujemna wysokość = wiersze od góry
        bih.biPlanes, bih.biBitCount, bih.biCompression = 1, 24, 0
        stride = (w2 * 3 + 3) & ~3
        buf = ctypes.create_string_buffer(stride * h2)
        gdi32.SelectObject(mem, old)  # GetDIBits wymaga, by bitmapa nie była wybrana w DC
        old = None
        if not gdi32.GetDIBits(mem, bmp, 0, h2, buf, ctypes.byref(bih), 0):
            raise OSError("Nie udało się odczytać obrazu ekranu")
    finally:
        if old:
            gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
    raw = buf.raw
    rows = []
    for r in range(h2):
        row = bytearray(raw[r * stride: r * stride + w2 * 3])
        row[0::3], row[2::3] = row[2::3], row[0::3]  # BGR -> RGB
        rows.append(bytes(row))
    return encode_png(w2, h2, rows)


def _set_dpi_awareness():
    """Bez tego Windows przy skalowaniu 125-200% podaje i ustawia zafałszowane współrzędne."""
    try:
        _proto(user32.SetProcessDpiAwarenessContext, BOOL, ctypes.c_void_p)
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except AttributeError:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def _app_key(name):
    """'C:\\...\\Code.exe' / 'Code.exe' / 'code' -> 'code'"""
    n = name.replace("/", "\\").rsplit("\\", 1)[-1]
    return n[:-4].lower() if n.lower().endswith(".exe") else n.lower()


def _step_key(step):
    return _app_key(step.get("process") or step.get("path") or step["app"])


class WindowsBackend:
    os_name = "windows"
    os_label = "Windows"
    permissions_hint = "Przy pierwszym starcie zezwól Pythonowi na dostęp w Zaporze Windows (sieci prywatne)"

    def __init__(self):
        _set_dpi_awareness()
        self._exe_cache = {}
        self._desc_cache = {}

    # ------------------------------------------------------------ informacje o oknach

    def _exe_of(self, hwnd):
        pid = DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid = pid.value
        if pid in self._exe_cache:
            return pid, self._exe_cache[pid]
        path = ""
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if h:
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = DWORD(len(buf))
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    path = buf.value
            finally:
                kernel32.CloseHandle(h)
        if len(self._exe_cache) > 500:
            self._exe_cache.clear()
        self._exe_cache[pid] = path
        return pid, path

    @staticmethod
    def _class_of(hwnd):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    @staticmethod
    def _cloaked(hwnd):
        val = ctypes.c_int(0)
        dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
        return val.value != 0

    @staticmethod
    def _frame(hwnd):
        """Widoczne granice okna (bez niewidocznych ramek do zmiany rozmiaru w Win10/11)."""
        r = RECT()
        if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS,
                                        ctypes.byref(r), ctypes.sizeof(r)) != 0:
            user32.GetWindowRect(hwnd, ctypes.byref(r))
        return r

    def _list_windows(self, include_minimized):
        """Okna aplikacji w kolejności od wierzchu: [(hwnd, exe_path)]."""
        hwnds = []

        def cb(hwnd, _):
            hwnds.append(hwnd)
            return True

        user32.EnumWindows(WNDENUMPROC(cb), 0)
        me = os.getpid()
        out = []
        for hwnd in hwnds:
            if not user32.IsWindowVisible(hwnd):
                continue
            if user32.GetWindow(hwnd, GW_OWNER):
                continue
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if ex & WS_EX_TOOLWINDOW or ex & WS_EX_NOACTIVATE:
                continue
            if user32.GetWindowTextLengthW(hwnd) == 0:
                continue
            if self._class_of(hwnd) in SKIP_CLASSES or self._cloaked(hwnd):
                continue
            minimized = bool(user32.IsIconic(hwnd))
            if minimized and not include_minimized:
                continue
            pid, exe = self._exe_of(hwnd)
            if not exe or pid == me or _app_key(exe) in SKIP_EXES:
                continue
            if not minimized:
                r = self._frame(hwnd)
                if r.right - r.left < 120 or r.bottom - r.top < 80:
                    continue
            out.append((hwnd, exe))
        return out

    def _windows_of(self, key, include_minimized=True):
        return [h for h, exe in self._list_windows(include_minimized) if _app_key(exe) == key]

    def _description(self, path):
        """Ładna nazwa programu z zasobów .exe, np. 'Google Chrome' zamiast 'chrome'."""
        if path in self._desc_cache:
            return self._desc_cache[path]
        desc = None
        try:
            size = version.GetFileVersionInfoSizeW(path, None)
            if size:
                buf = ctypes.create_string_buffer(size)
                if version.GetFileVersionInfoW(path, 0, size, buf):
                    ptr, n = ctypes.c_void_p(), UINT()
                    langs = []
                    if version.VerQueryValueW(buf, "\\VarFileInfo\\Translation",
                                              ctypes.byref(ptr), ctypes.byref(n)) and n.value >= 4:
                        arr = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort))
                        langs.append((arr[0], arr[1]))
                    langs += [(0x0409, 0x04B0), (0x0409, 0x04E4), (0x0415, 0x04B0)]
                    for lang, cp in langs:
                        q = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\FileDescription"
                        if version.VerQueryValueW(buf, q, ctypes.byref(ptr), ctypes.byref(n)) and n.value > 1:
                            s = ctypes.wstring_at(ptr, n.value - 1).strip()
                            if s:
                                desc = s
                                break
        except Exception:
            desc = None
        self._desc_cache[path] = desc
        return desc

    # ------------------------------------------------------------ interfejs backendu

    def computer_name(self):
        return os.environ.get("COMPUTERNAME") or socket.gethostname()

    def screens(self):
        mons = []

        def cb(hmon, hdc, rect, _):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcWork  # obszar roboczy - bez paska zadań
                mons.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                             "primary": bool(mi.dwFlags & MONITORINFOF_PRIMARY)})
            return True

        user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
        # ekran główny zawsze jako 0, pozostałe od lewej
        mons.sort(key=lambda m: (not m["primary"], m["x"], m["y"]))
        return [{k: m[k] for k in ("x", "y", "w", "h")} for m in mons]

    def open_app(self, step):
        key = _step_key(step)
        targets = step.get("open", [])
        if isinstance(targets, str):
            targets = [targets]
        targets = [os.path.expandvars(os.path.expanduser(t)) for t in targets]
        args = [str(a) for a in step.get("args", [])]
        # Program już działa i nie ma nic do otwarcia - tylko użyjemy jego okna
        # (ponowne uruchomienie np. przeglądarki otworzyłoby niepotrzebnie nowe okno).
        if not targets and not step.get("new_instance") and self._windows_of(key):
            return
        path = step.get("path")
        if path and os.path.isfile(path) and "\\windowsapps\\" not in path.lower():
            subprocess.Popen([path, *args, *targets], cwd=os.path.dirname(path),
                             creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True)
        else:
            # "start" znajduje programy po nazwie (msedge, chrome, notepad, code...) jak okno Uruchom
            subprocess.Popen(["cmd", "/c", "start", "", step["app"], *args, *targets],
                             creationflags=CREATE_NO_WINDOW,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)

    def place_window(self, step, x, y, w, h):
        key = _step_key(step)
        idx = int(step.get("window", 1))
        deadline = time.time() + float(step.get("timeout", 15))
        waited = False
        while True:
            wins = self._windows_of(key)
            if len(wins) >= idx:
                break
            if time.time() > deadline:
                raise RuntimeError(f"Brak okna programu {step.get('label') or step['app']}")
            waited = True
            time.sleep(0.25)
        hwnd = wins[idx - 1]
        if waited:
            time.sleep(0.8)  # świeżo otwarte okno często samo jeszcze zmienia rozmiar
        if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
            user32.ShowWindowAsync(hwnd, SW_RESTORE)
            time.sleep(0.25)
        for _ in range(2):  # drugi raz - niektóre programy poprawiają rozmiar po przesunięciu
            outer, frame = RECT(), self._frame(hwnd)
            user32.GetWindowRect(hwnd, ctypes.byref(outer))
            dl, dt = frame.left - outer.left, frame.top - outer.top
            dr, db = outer.right - frame.right, outer.bottom - frame.bottom
            user32.SetWindowPos(hwnd, None, x - dl, y - dt, w + dl + dr, h + dt + db,
                                SWP_NOZORDER | SWP_NOACTIVATE)
            time.sleep(0.1)
        self._raise(hwnd)

    @staticmethod
    def _raise(hwnd):
        """Przesuwa okno na wierzch bez kradzenia fokusu."""
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)

    def hide_others(self, keep_apps):
        keep = {_app_key(a) for a in keep_apps}
        for hwnd, exe in self._list_windows(include_minimized=False):
            if _app_key(exe) not in keep:
                user32.ShowWindowAsync(hwnd, SW_SHOWMINNOACTIVE)

    def quit_app(self, app):
        for hwnd in self._windows_of(_app_key(app)):
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

    def focus(self, app):
        wins = self._windows_of(_app_key(app))
        if not wins:
            raise RuntimeError(f"Brak okna programu {app}")
        hwnd = wins[0]
        if user32.IsIconic(hwnd):
            user32.ShowWindowAsync(hwnd, SW_RESTORE)
            time.sleep(0.2)
        # Windows nie pozwala procesom w tle odbierać fokusu - podpinamy się pod wątek
        # aktywnego okna, a jak to nie wystarczy, symulujemy naciśnięcie klawisza Alt.
        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        me = kernel32.GetCurrentThreadId()
        attached = bool(fg_tid) and fg_tid != me and user32.AttachThreadInput(me, fg_tid, True)
        try:
            ok = user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(me, fg_tid, False)
        if not ok:
            user32.keybd_event(0x12, 0, 0, 0)       # Alt w dół
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(0x12, 0, 0x0002, 0)  # Alt w górę

    def windows(self):
        out = []
        for hwnd, exe in self._list_windows(include_minimized=False):
            r = self._frame(hwnd)
            key = _app_key(exe)
            step = {"app": Path(exe).stem}
            desc = self._description(exe)
            if desc and desc.lower() != key:
                step["label"] = desc
            if "\\windowsapps\\" not in exe.lower():  # programów ze Sklepu nie da się uruchomić ze ścieżki
                step["path"] = exe
            out.append({"key": key, "step": step,
                        "x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top})
        return out

    def ask_pairing(self, device):
        text = (f"Urządzenie „{device[:60]}” chce sterować tym komputerem przez Desk Remote.\n\n"
                "Pozwolić?")
        flags = MB_YESNO | MB_ICONQUESTION | MB_SETFOREGROUND | MB_TOPMOST
        if MessageBoxTimeoutW:
            res = MessageBoxTimeoutW(None, text, "Desk Remote", flags, 0, 60_000)
        else:
            res = user32.MessageBoxW(None, text, "Desk Remote", flags)
        return res == IDYES

    def media_state(self):
        """{"volume": 0-100, "muted": bool, "track": {...} albo None}"""
        state = {"volume": 0, "muted": False, "track": None}
        try:
            with _EndpointVolume() as v:
                state["volume"] = round(v.get() * 100)
                state["muted"] = v.muted()
        except Exception as e:
            state["error"] = str(e)
        state["track"] = self._spotify_track()
        return state

    def _spotify_track(self):
        """Spotify pokazuje „Wykonawca - Tytuł” w tytule okna, gdy coś gra."""
        for hwnd, exe in self._list_windows(include_minimized=True):
            if _app_key(exe) != "spotify":
                continue
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value
            if " - " in title:
                artist, song = title.split(" - ", 1)
                return {"title": song, "artist": artist, "playing": True, "app": "Spotify"}
            return {"title": "", "artist": "", "playing": False, "app": "Spotify"}
        return None

    def media_action(self, action, value=None):
        if action in VK_MEDIA:
            _press(VK_MEDIA[action])
            return
        with _EndpointVolume() as v:
            if action == "set_volume":
                v.set(int(value) / 100)
                v.set_mute(False)
            elif action in ("volume_up", "volume_down"):
                step = int(value or 6) / 100 * (1 if action == "volume_up" else -1)
                v.set(v.get() + step)
                v.set_mute(False)
            elif action == "mute":
                v.set_mute(not v.muted())
            else:
                raise ValueError(f"Nieznana akcja: {action}")

    def stats(self):
        st = {}
        idle, kern, user = FILETIME(), FILETIME(), FILETIME()
        if kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            now = (idle.value(), kern.value() + user.value())
            prev = getattr(self, "_cpu_prev", None)
            if prev is None:  # pierwszy pomiar - krótka próbka
                time.sleep(0.25)
                prev = now
                kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
                now = (idle.value(), kern.value() + user.value())
            d_idle, d_total = now[0] - prev[0], now[1] - prev[1]
            if d_total > 0:
                st["cpu"] = round(max(0.0, min(100.0, (1 - d_idle / d_total) * 100)))
            self._cpu_prev = now
        ms = MEMORYSTATUSEX()
        ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            st["ram"] = int(ms.dwMemoryLoad)
            st["ram_total_gb"] = round(ms.ullTotalPhys / 1024 ** 3)
        ps = SYSTEM_POWER_STATUS()
        if kernel32.GetSystemPowerStatus(ctypes.byref(ps)) and not (ps.BatteryFlag & 128) \
                and ps.BatteryLifePercent <= 100:
            st["battery"] = {"percent": int(ps.BatteryLifePercent), "charging": ps.ACLineStatus == 1}
        try:
            du = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
            st["disk_free_gb"] = round(du.free / 1024 ** 3)
            st["disk_total_gb"] = round(du.total / 1024 ** 3)
        except OSError:
            pass
        st["uptime_s"] = int(kernel32.GetTickCount64() // 1000)
        return st

    def quick_action(self, action, text=None):
        if action == "lock":
            user32.LockWorkStation()
        elif action == "display_off":
            user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)
        elif action == "sleep":
            # chwila zwłoki, żeby odpowiedź zdążyła dojść do tabletu
            threading.Timer(1.0, lambda: powrprof.SetSuspendState(0, 0, 0)).start()
        elif action == "clipboard_get":
            return {"text": _clipboard_get()}
        elif action == "clipboard_set":
            _clipboard_set(text)
        else:
            raise ValueError(f"Nieznana akcja: {action}")
        return {}

    def screenshot(self):
        return _screenshot_png(), "image/png"

    def advertise(self, port, ip):
        return None  # Windows nie ma wbudowanego Bonjour - tablet znajdzie PC przez rozgłoszenie UDP
