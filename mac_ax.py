"""
Przesuwanie i zmiana rozmiaru okien na macOS bezpośrednio przez Accessibility API (AXUIElement),
tak jak robią to Rectangle czy Magnet. Pewniejsze niż AppleScript + System Events.

Tylko biblioteka standardowa (ctypes). Wymaga uprawnienia „Dostępność” dla procesu Pythona
(albo Terminala, jeśli serwer jest uruchomiony w Terminalu).
"""
import ctypes
import time
from ctypes import POINTER, Structure, byref, c_bool, c_double, c_int32, c_long, c_uint32, c_void_p

_AS = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
_CF = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")


class CGPoint(Structure):
    _fields_ = [("x", c_double), ("y", c_double)]


class CGSize(Structure):
    _fields_ = [("width", c_double), ("height", c_double)]


def _fn(lib, name, restype, *argtypes):
    f = getattr(lib, name)
    f.restype = restype
    f.argtypes = list(argtypes)
    return f


AXIsProcessTrusted = _fn(_AS, "AXIsProcessTrusted", c_bool)
AXUIElementCreateApplication = _fn(_AS, "AXUIElementCreateApplication", c_void_p, c_int32)
AXUIElementCopyAttributeValue = _fn(_AS, "AXUIElementCopyAttributeValue", c_int32, c_void_p, c_void_p, POINTER(c_void_p))
AXUIElementSetAttributeValue = _fn(_AS, "AXUIElementSetAttributeValue", c_int32, c_void_p, c_void_p, c_void_p)
AXUIElementPerformAction = _fn(_AS, "AXUIElementPerformAction", c_int32, c_void_p, c_void_p)
AXUIElementSetMessagingTimeout = _fn(_AS, "AXUIElementSetMessagingTimeout", c_int32, c_void_p, ctypes.c_float)
AXValueCreate = _fn(_AS, "AXValueCreate", c_void_p, c_uint32, c_void_p)
AXValueGetValue = _fn(_AS, "AXValueGetValue", c_bool, c_void_p, c_uint32, c_void_p)
CFStringCreateWithCString = _fn(_CF, "CFStringCreateWithCString", c_void_p, c_void_p, ctypes.c_char_p, c_uint32)
CFStringGetCString = _fn(_CF, "CFStringGetCString", c_bool, c_void_p, ctypes.c_char_p, c_long, c_uint32)
CFArrayGetCount = _fn(_CF, "CFArrayGetCount", c_long, c_void_p)
CFArrayGetValueAtIndex = _fn(_CF, "CFArrayGetValueAtIndex", c_void_p, c_void_p, c_long)
CFRetain = _fn(_CF, "CFRetain", c_void_p, c_void_p)
CFRelease = _fn(_CF, "CFRelease", None, c_void_p)
CFBooleanGetValue = _fn(_CF, "CFBooleanGetValue", c_bool, c_void_p)
CFEqual = _fn(_CF, "CFEqual", c_bool, c_void_p, c_void_p)
kCFBooleanTrue = c_void_p.in_dll(_CF, "kCFBooleanTrue")
kCFBooleanFalse = c_void_p.in_dll(_CF, "kCFBooleanFalse")

kCFStringEncodingUTF8 = 0x08000100
kAXValueCGPointType, kAXValueCGSizeType = 1, 2
AX_ERRORS = {
    -25200: "błąd ogólny", -25201: "nieprawidłowe okno", -25202: "nieprawidłowy obserwator",
    -25204: "aplikacja nie odpowiada", -25205: "atrybut nieobsługiwany",
    -25206: "akcja nieobsługiwana", -25211: "brak uprawnienia „Dostępność”",
    -25212: "brak wartości",
}

_cfstr_cache = {}


def _cf(s):
    """Stały CFString (trzymany do końca działania programu)."""
    ref = _cfstr_cache.get(s)
    if ref is None:
        ref = CFStringCreateWithCString(None, s.encode("utf-8"), kCFStringEncodingUTF8)
        _cfstr_cache[s] = ref
    return ref


class AXError(RuntimeError):
    def __init__(self, code, what):
        self.code = code
        super().__init__(f"{what}: {AX_ERRORS.get(code, f'kod {code}')}")


def _get(elem, attr):
    """Kopia atrybutu (trzeba zwolnić CFRelease) albo None."""
    out = c_void_p()
    err = AXUIElementCopyAttributeValue(elem, _cf(attr), byref(out))
    if err == -25211:
        raise AXError(err, attr)
    return out if err == 0 and out.value else None


def _get_bool(elem, attr):
    v = _get(elem, attr)
    if v is None:
        return None
    try:
        return bool(CFBooleanGetValue(v))
    finally:
        CFRelease(v)


def _get_str(elem, attr):
    v = _get(elem, attr)
    if v is None:
        return None
    try:
        buf = ctypes.create_string_buffer(512)
        return buf.value.decode("utf-8") if CFStringGetCString(v, buf, 512, kCFStringEncodingUTF8) else None
    finally:
        CFRelease(v)


def _get_frame(win):
    p, s = CGPoint(), CGSize()
    pv, sv = _get(win, "AXPosition"), _get(win, "AXSize")
    try:
        if pv is None or sv is None:
            return None
        AXValueGetValue(pv, kAXValueCGPointType, byref(p))
        AXValueGetValue(sv, kAXValueCGSizeType, byref(s))
        return p.x, p.y, s.width, s.height
    finally:
        for v in (pv, sv):
            if v is not None:
                CFRelease(v)


def _set_bool(elem, attr, value):
    return AXUIElementSetAttributeValue(elem, _cf(attr), kCFBooleanTrue if value else kCFBooleanFalse)


def _set_pos(win, x, y):
    v = AXValueCreate(kAXValueCGPointType, byref(CGPoint(x, y)))
    try:
        return AXUIElementSetAttributeValue(win, _cf("AXPosition"), v)
    finally:
        CFRelease(v)


def _set_size(win, w, h):
    v = AXValueCreate(kAXValueCGSizeType, byref(CGSize(w, h)))
    try:
        return AXUIElementSetAttributeValue(win, _cf("AXSize"), v)
    finally:
        CFRelease(v)


def is_trusted():
    return bool(AXIsProcessTrusted())


def _windows(app):
    """Standardowe okna aplikacji od wierzchu (bez paneli, okienek podpowiedzi itp.)."""
    arr = _get(app, "AXWindows")
    if arr is None:
        return []
    out = []
    try:
        for i in range(CFArrayGetCount(arr)):
            w = c_void_p(CFArrayGetValueAtIndex(arr, i))
            sub = _get_str(w, "AXSubrole")
            if sub not in (None, "AXStandardWindow"):
                continue
            out.append(c_void_p(CFRetain(w)))
    finally:
        CFRelease(arr)
    return out


def describe_windows(pid):
    """Do diagnostyki: [(tytuł, (x, y, w, h), podrola, zminimalizowane)]."""
    app = c_void_p(AXUIElementCreateApplication(pid))
    try:
        arr = _get(app, "AXWindows")
        if arr is None:
            return []
        out = []
        try:
            for i in range(CFArrayGetCount(arr)):
                w = c_void_p(CFArrayGetValueAtIndex(arr, i))
                out.append((_get_str(w, "AXTitle"), _get_frame(w), _get_str(w, "AXSubrole"),
                            _get_bool(w, "AXMinimized")))
        finally:
            CFRelease(arr)
        return out
    finally:
        CFRelease(app)


class Session:
    """
    Zapamiętuje kolejność okien każdej aplikacji z początku uruchamiania profilu.

    Okna są numerowane od wierzchu, a wysunięcie ustawionego okna na wierzch zmienia tę numerację -
    bez tego „okno nr 2” po ustawieniu „okna nr 3” wskazywałoby już inne okno.
    """

    def __init__(self):
        self._apps = {}  # pid -> (element aplikacji, [okna w kolejności z początku])

    def _snapshot(self, pid):
        if pid not in self._apps:
            app = c_void_p(AXUIElementCreateApplication(pid))
            AXUIElementSetMessagingTimeout(app, 3.0)
            self._apps[pid] = (app, [])
        app, known = self._apps[pid]
        # dopisz okna, które pojawiły się od ostatniego razu (np. aplikacja dopiero wystartowała)
        for w in _windows(app):
            if any(CFEqual(w, k) for k in known):
                CFRelease(w)
            else:
                known.append(w)
        return app, known

    def window(self, pid, index, timeout):
        deadline = time.time() + timeout
        while True:
            app, known = self._snapshot(pid)
            alive = [w for w in known if _get_frame(w) is not None]  # zamknięte okna pomijamy
            if len(alive) >= index:
                return app, alive[index - 1]
            if time.time() > deadline:
                raise RuntimeError(f"aplikacja ma {len(alive)} okien, potrzebne okno nr {index}")
            time.sleep(0.2)

    def close(self):
        for app, known in self._apps.values():
            for w in known:
                CFRelease(w)
            CFRelease(app)
        self._apps.clear()


def place(pid, index, x, y, w, h, timeout=15.0, raise_window=True, session=None):
    """
    Ustawia okno nr [index] (od 1, liczone od wierzchu) aplikacji [pid] na (x, y, w, h).
    [session] - wspólna dla całego profilu (patrz Session); bez niej numeracja jest bieżąca.
    Zwraca rzeczywistą ramkę po zmianie. Rzuca AXError/RuntimeError z czytelnym opisem.
    """
    if not is_trusted():
        raise AXError(-25211, "Przesuwanie okien")
    own = session is None
    if own:
        session = Session()
    try:
        app, win = session.window(pid, index, timeout)

        if _get_bool(win, "AXMinimized"):
            _set_bool(win, "AXMinimized", False)
            time.sleep(0.3)
        if _get_bool(win, "AXFullScreen"):
            _set_bool(win, "AXFullScreen", False)
            time.sleep(1.2)  # animacja wyjścia z pełnego ekranu

        # Chrome, Spotify, Electron... przy włączonym AXEnhancedUserInterface animują zmianę
        # rozmiaru i ignorują część poleceń - wyłączamy na czas zmiany (jak Rectangle).
        enhanced = _get_bool(app, "AXEnhancedUserInterface")
        if enhanced:
            _set_bool(app, "AXEnhancedUserInterface", False)
        try:
            frame = None
            for attempt in range(3):
                # rozmiar -> pozycja -> rozmiar: pierwszy rozmiar pozwala zmieścić okno
                # na docelowym ekranie, drugi poprawia ograniczenia po przeniesieniu
                _set_size(win, w, h)
                err = _set_pos(win, x, y)
                if err == -25211:
                    raise AXError(err, "Przesuwanie okien")
                _set_size(win, w, h)
                time.sleep(0.05 if attempt == 0 else 0.25)
                frame = _get_frame(win)
                if frame and abs(frame[0] - x) <= 2 and abs(frame[1] - y) <= 2 \
                        and abs(frame[2] - w) <= 2 and abs(frame[3] - h) <= 2:
                    break
        finally:
            if enhanced:
                _set_bool(app, "AXEnhancedUserInterface", True)

        if raise_window:
            AXUIElementPerformAction(win, _cf("AXRaise"))
            _set_bool(app, "AXFrontmost", True)
        return frame
    finally:
        if own:
            session.close()
