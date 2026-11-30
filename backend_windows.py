"""
Sterowanie oknami w Windows 10/11 przez WinAPI (ctypes). Tylko biblioteka standardowa.

Aplikację w profilu identyfikuje nazwa pliku .exe bez rozszerzenia, np. "msedge", "notepad",
"Code", "explorer". Opcjonalnie "path" - pełna ścieżka do .exe (zapisywana automatycznie).
"""
import ctypes
import os
import socket
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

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

    def advertise(self, port, ip):
        return None  # Windows nie ma wbudowanego Bonjour - tablet znajdzie PC przez rozgłoszenie UDP
