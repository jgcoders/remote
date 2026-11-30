"""Sterowanie oknami na macOS (AppleScript / JXA). Tylko biblioteka standardowa."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

try:  # bezpośrednie Accessibility API - pewniejsze niż AppleScript (patrz mac_ax.py)
    import mac_ax as _ax
except Exception as _e:  # np. bardzo stary macOS - zostaje AppleScript
    _ax = None
    print("Accessibility API niedostępne, używam AppleScript:", _e)

# JXA: widoczny obszar (bez paska menu i Docka) każdego ekranu,
# w układzie współrzędnych System Events (początek w lewym górnym rogu ekranu głównego).
SCREENS_JXA = r'''
ObjC.import("AppKit");
var scr = $.NSScreen.screens;
var mainH = scr.objectAtIndex(0).frame.size.height;
var out = [];
for (var i = 0; i < scr.count; i++) {
  var v = scr.objectAtIndex(i).visibleFrame;
  out.push({x: v.origin.x, y: mainH - (v.origin.y + v.size.height),
            w: v.size.width, h: v.size.height});
}
JSON.stringify(out);
'''

# AppleScript: czeka aż aplikacja ma okno, potem ustawia pozycję i rozmiar.
# Argumenty: nazwa aplikacji, numer okna, x, y, w, h, timeout (s)
PLACE_WINDOW_AS = r'''
on run argv
  set appName to item 1 of argv
  set winIdx to (item 2 of argv) as integer
  set px to (item 3 of argv) as integer
  set py to (item 4 of argv) as integer
  set pw to (item 5 of argv) as integer
  set ph to (item 6 of argv) as integer
  set maxWait to (item 7 of argv) as number
  set bid to id of application appName
  set waited to 0
  tell application "System Events"
    repeat until (exists (first application process whose bundle identifier is bid))
      delay 0.2
      set waited to waited + 0.2
      if waited > maxWait then error "Aplikacja " & appName & " nie wystartowała"
    end repeat
    set p to first application process whose bundle identifier is bid
    repeat until (count of windows of p) >= winIdx
      delay 0.2
      set waited to waited + 0.2
      if waited > maxWait then error "Brak okna w " & appName
    end repeat
    set frontmost of p to true
    set w to window winIdx of p
    try
      -- wyjście z trybu pełnoekranowego, jeśli jest
      if value of attribute "AXFullScreen" of w is true then
        set value of attribute "AXFullScreen" of w to false
        delay 1
      end if
    end try
    set position of w to {px, py}
    set size of w to {pw, ph}
    -- drugi raz: niektóre aplikacje ograniczają rozmiar po zmianie pozycji
    set position of w to {px, py}
  end tell
  return "ok"
end run
'''

HIDE_OTHERS_AS = r'''
on run argv
  tell application "System Events"
    set visible of (every application process whose visible is true and name is not "Finder") to false
  end tell
end run
'''

PAIR_DIALOG_AS = r'''
on run argv
  set dev to item 1 of argv
  tell application "System Events"
    activate
    set r to display dialog ("Urządzenie „" & dev & "” chce sterować tym Makiem przez Desk Remote.") buttons {"Odrzuć", "Pozwól"} default button "Pozwól" cancel button "Odrzuć" with title "Desk Remote" giving up after 60
  end tell
  if gave up of r then return "timeout"
  return button returned of r
end run
'''

QUIT_APP_AS = r'''
on run argv
  tell application (item 1 of argv) to quit
end run
'''

# JXA: okna widoczne na ekranie, od najwyższego (na wierzchu) do najniższego.
# Korzysta z CGWindowList - nie wymaga dodatkowych uprawnień (nie czytamy tytułów okien).
CAPTURE_JXA = r'''
ObjC.import("AppKit");
ObjC.import("CoreGraphics");
var opts = $.kCGWindowListOptionOnScreenOnly | $.kCGWindowListExcludeDesktopElements;
var ref = $.CGWindowListCopyWindowInfo(opts, $.kCGNullWindowID);
var list;
try { list = ObjC.deepUnwrap(ObjC.castRefToObject(ref)); }
catch (e) {
  ObjC.bindFunction("CFMakeCollectable", ["id", ["void *"]]);
  list = ObjC.deepUnwrap($.CFMakeCollectable(ref));
}
var me = $.NSProcessInfo.processInfo.processIdentifier;
var out = [];
var apps = {};
for (var i = 0; i < list.length; i++) {
  var w = list[i];
  if (w.kCGWindowLayer !== 0) continue;
  if (w.kCGWindowAlpha !== undefined && w.kCGWindowAlpha < 0.05) continue;
  var b = w.kCGWindowBounds;
  if (!b || b.Width < 120 || b.Height < 80) continue;
  var pid = w.kCGWindowOwnerPID;
  if (pid === me) continue;
  if (!(pid in apps)) {
    var ra = $.NSRunningApplication.runningApplicationWithProcessIdentifier(pid);
    var info = null;
    if (ra && !ra.isNil() && ra.activationPolicy === $.NSApplicationActivationPolicyRegular && ra.bundleURL && !ra.bundleURL.isNil()) {
      var path = ra.bundleURL.path.js;
      info = { app: path.split("/").pop().replace(/\.app$/, ""),
               bundle: ra.bundleIdentifier.isNil() ? "" : ra.bundleIdentifier.js };
    }
    apps[pid] = info;
  }
  if (!apps[pid]) continue;
  out.push({ app: apps[pid].app, bundle: apps[pid].bundle,
             x: b.X, y: b.Y, w: b.Width, h: b.Height });
}
JSON.stringify(out);
'''

# PID działającej aplikacji po nazwie (bez jej uruchamiania)
PID_JXA = r'''
ObjC.import("AppKit");
function run(argv) {
  var bid;
  try { bid = Application(argv[0]).id(); } catch (e) { return "ERR"; }
  var apps = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(bid);
  if (apps.count == 0) return "";
  return String(apps.objectAtIndex(0).processIdentifier);
}
'''

PERMISSION_HELP = ("Brak uprawnienia „Dostępność”. Ustawienia systemowe → Prywatność i ochrona → Dostępność: "
                   "włącz Terminal (gdy serwer działa w Terminalu) albo dodaj Pythona: " + sys.executable)

# Aplikacje, których okien nie zapisujemy w profilu
SKIP_BUNDLES = {
    "com.apple.dock", "com.apple.controlcenter", "com.apple.notificationcenterui",
    "com.apple.WindowManager", "com.apple.Spotlight", "com.apple.systemuiserver",
}


def osascript(script, args=(), lang="AppleScript", timeout=60):
    cmd = ["osascript", "-l", lang, "-"] + [str(a) for a in args]
    r = subprocess.run(cmd, input=script, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "osascript error")
    return r.stdout.strip()


class MacBackend:
    os_name = "mac"
    os_label = "macOS"
    permissions_hint = ("Ustawienia systemowe → Prywatność i ochrona → Dostępność: włącz Terminal; "
                        "Automatyzacja: Terminal → System Events")

    def computer_name(self):
        try:
            return subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True,
                                  text=True, timeout=5).stdout.strip() or socket.gethostname()
        except Exception:
            return socket.gethostname()

    def screens(self):
        return json.loads(osascript(SCREENS_JXA, lang="JavaScript"))

    def open_app(self, step):
        cmd = ["open"]
        if step.get("new_instance"):
            cmd.append("-n")
        cmd += ["-a", step["app"]]
        targets = step.get("open", [])
        if isinstance(targets, str):
            targets = [targets]
        cmd += [os.path.expanduser(t) for t in targets]
        if step.get("args"):
            cmd += ["--args"] + list(step["args"])
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or f"Nie udało się otworzyć {step['app']}")

    _session = None

    def begin_run(self):
        """Początek profilu: zapamiętujemy kolejność okien (patrz mac_ax.Session)."""
        if _ax is not None:
            self._session = _ax.Session()

    def end_run(self):
        if self._session is not None:
            self._session.close()
            self._session = None

    def _pid(self, app):
        out = osascript(PID_JXA, [app], lang="JavaScript", timeout=10)
        if out == "ERR":
            raise RuntimeError(f"Nie znaleziono aplikacji „{app}” (sprawdź nazwę w folderze Programy)")
        return int(out) if out.isdigit() else None

    def place_window(self, step, x, y, w, h):
        if _ax is None:
            osascript(PLACE_WINDOW_AS, [step["app"], step.get("window", 1), x, y, w, h,
                                        step.get("timeout", 15)])
            return
        timeout = float(step.get("timeout", 15))
        deadline = time.time() + timeout
        while True:
            pid = self._pid(step["app"])
            if pid:
                break
            if time.time() > deadline:
                raise RuntimeError(f"Aplikacja {step['app']} nie wystartowała")
            time.sleep(0.3)
        try:
            frame = _ax.place(pid, int(step.get("window", 1)), x, y, w, h,
                              timeout=max(1.0, deadline - time.time()), session=self._session)
        except _ax.AXError as e:
            if e.code == -25211:
                raise RuntimeError(PERMISSION_HELP) from None
            raise RuntimeError(f"{step['app']}: {e}") from None
        except RuntimeError as e:
            raise RuntimeError(f"{step['app']}: {e}") from None
        if frame and (abs(frame[2] - w) > 40 or abs(frame[3] - h) > 40):
            print(f"  ⚠ {step['app']}: chciałem {w}×{h}, aplikacja przyjęła "
                  f"{round(frame[2])}×{round(frame[3])} (ma własny minimalny/maksymalny rozmiar?)")

    def diagnose(self, app=None):
        """python3 server.py --diagnose [Aplikacja] - sprawdza uprawnienia i przesuwanie okien."""
        print("Python:", sys.executable)
        print("Accessibility API:", "dostępne" if _ax else "NIEDOSTĘPNE (używam AppleScript)")
        if _ax:
            ok = _ax.is_trusted()
            print("Uprawnienie „Dostępność”:", "✅ jest" if ok else "❌ BRAK - " + PERMISSION_HELP)
        print("Ekrany:", self.screens())
        if not app:
            print("Podaj nazwę aplikacji, żeby przetestować przesuwanie, np.: --diagnose Safari")
            return
        pid = self._pid(app)
        print(f"{app}: PID {pid}")
        if not pid or not _ax:
            return
        for i, (title, frame, sub, mini) in enumerate(_ax.describe_windows(pid), 1):
            print(f"  okno {i}: {title!r} {sub} {'(zminimalizowane) ' if mini else ''}ramka={frame}")
        s = self.screens()[0]
        for name, (px, py, pw, ph) in (("lewa połowa", (0, 0, 50, 100)), ("prawa połowa", (50, 0, 50, 100))):
            tx, ty = round(s["x"] + s["w"] * px / 100), round(s["y"] + s["h"] * py / 100)
            tw, th = round(s["w"] * pw / 100), round(s["h"] * ph / 100)
            try:
                fr = _ax.place(pid, 1, tx, ty, tw, th, timeout=5)
                ok = fr and all(abs(a - b) <= 2 for a, b in zip(fr, (tx, ty, tw, th)))
                print(f"  {name}: cel {(tx, ty, tw, th)} -> wynik {tuple(round(v) for v in fr) if fr else None} "
                      + ("✅" if ok else "❌"))
            except Exception as e:
                print(f"  {name}: ❌ {e}")
            time.sleep(0.8)

    def hide_others(self, keep_apps):
        osascript(HIDE_OTHERS_AS)

    def quit_app(self, app):
        osascript(QUIT_APP_AS, [app])

    def focus(self, app):
        subprocess.run(["open", "-a", app], check=True, capture_output=True)

    def windows(self):
        """Okna od wierzchu: [{key, step, x, y, w, h}] - step to gotowy początek kroku profilu."""
        out = []
        for w in json.loads(osascript(CAPTURE_JXA, lang="JavaScript")):
            if w.get("bundle") in SKIP_BUNDLES:
                continue
            out.append({"key": w["app"], "step": {"app": w["app"]},
                        "x": w["x"], "y": w["y"], "w": w["w"], "h": w["h"]})
        return out

    def ask_pairing(self, device):
        try:
            return osascript(PAIR_DIALOG_AS, [device[:60]], timeout=75) == "Pozwól"
        except Exception:
            return False  # "Odrzuć" albo błąd

    def media_state(self):
        """{"volume": 0-100, "muted": bool, "track": {...} albo None}"""
        return _mac_media_state()

    def media_action(self, action, value=None):
        _mac_media_action(action, value)

    def stats(self):
        return _mac_stats()

    def quick_action(self, action, text=None):
        return _mac_quick_action(action, text)

    def screenshot(self):
        return _mac_screenshot()

    def advertise(self, port, ip):
        """Ogłasza serwer przez Bonjour (dns-sd jest wbudowany w macOS)."""
        try:
            p = subprocess.Popen(
                ["dns-sd", "-R", self.computer_name(), "_macremote._tcp", "local", str(port),
                 f"ip={ip}", "os=mac"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return p.terminate
        except Exception as e:
            print("Nie udało się włączyć Bonjour:", e)
            return None


# --------------------------------------------------------------------------
# Muzyka i głośność
# --------------------------------------------------------------------------

# Systemowe klawisze multimedialne (jak na klawiaturze Maca) - działają z każdym odtwarzaczem:
# Spotify, Muzyka, YouTube w przeglądarce... Wymaga uprawnienia „Dostępność”.
MEDIA_KEY_JXA = r'''
ObjC.import("AppKit");
ObjC.import("CoreGraphics");
function run(argv) {
  var code = parseInt(argv[0], 10);
  [true, false].forEach(function (down) {
    var flags = down ? 0xa00 : 0xb00;
    var data1 = (code << 16) | ((down ? 0xa : 0xb) << 8);
    var ev = $.NSEvent.otherEventWithTypeLocationModifierFlagsTimestampWindowNumberContextSubtypeData1Data2(
      14, $.NSMakePoint(0, 0), flags, 0, 0, null, 8, data1, -1);
    $.CGEventPost($.kCGHIDEventTap, ev.CGEvent);
  });
  return "ok";
}
'''
NX_KEYTYPE = {"playpause": 16, "next": 17, "prev": 18}

VOLUME_GET_AS = r'''
set s to get volume settings
return ((output volume of s) as text) & tab & ((output muted of s) as text)
'''

# Co gra - Spotify albo Muzyka. "run script" kompiluje się dopiero, gdy aplikacja działa,
# więc macOS nie pyta o aplikacje, których nie masz.
NOW_PLAYING_AS = r'''
on probe(bid, appLabel)
  if application id bid is running then
    try
      set r to run script "tell application id \"" & bid & "\"
        if player state is stopped then return \"\"
        set t to current track
        return (name of t) & tab & (artist of t) & tab & (player state as text)
      end tell"
      if r is not "" then return r & tab & appLabel
    end try
  end if
  return ""
end probe

set r to probe("com.spotify.client", "Spotify")
if r is "" then set r to probe("com.apple.Music", "Muzyka")
return r
'''


def _mac_media_state():
    vol, muted = 0, False
    try:
        v, m = osascript(VOLUME_GET_AS, timeout=10).split("\t")
        vol, muted = int(float(v)), m.strip() == "true"
    except Exception:
        pass
    track = None
    try:
        out = osascript(NOW_PLAYING_AS, timeout=10)
        if out:
            parts = out.split("\t")
            if len(parts) >= 4:
                track = {"title": parts[0], "artist": parts[1],
                         "playing": parts[2] == "playing", "app": parts[3]}
    except Exception:
        pass
    return {"volume": vol, "muted": muted, "track": track}


def _mac_media_action(action, value=None):
    if action in NX_KEYTYPE:
        osascript(MEDIA_KEY_JXA, [NX_KEYTYPE[action]], lang="JavaScript")
    elif action == "set_volume":
        osascript(f"set volume output volume {max(0, min(100, int(value)))} without output muted")
    elif action in ("volume_up", "volume_down"):
        step = int(value or 6) * (1 if action == "volume_up" else -1)
        osascript("set v to output volume of (get volume settings)\n"
                  f"set volume output volume (v + {step}) without output muted")
    elif action == "mute":
        osascript("set volume output muted not (output muted of (get volume settings))")
    else:
        raise ValueError(f"Nieznana akcja: {action}")



# --------------------------------------------------------------------------
# Stan komputera i szybkie akcje
# --------------------------------------------------------------------------

def _run(cmd, timeout=10, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw).stdout


def _mac_stats():
    st = {}
    try:  # CPU: suma %CPU procesów / liczba rdzeni (szybkie, bez czekania)
        total = sum(float(x) for x in _run(["ps", "-A", "-o", "%cpu="]).split() if x.replace(".", "", 1).isdigit())
        st["cpu"] = round(min(100.0, total / (os.cpu_count() or 1)))
    except Exception:
        pass
    try:  # RAM: aktywna + „wired” + skompresowana, jak „Użycie pamięci” w Monitorze aktywności
        vm = _run(["vm_stat"])
        page = int(re.search(r"page size of (\d+)", vm).group(1))
        pages = {k.strip(): int(v.strip().rstrip(".")) for k, v in re.findall(r"^(.+?):\s+(\d+)\.?$", vm, re.M)}
        used = (pages.get("Pages active", 0) + pages.get("Pages wired down", 0)
                + pages.get("Pages occupied by compressor", 0)) * page
        total = int(_run(["sysctl", "-n", "hw.memsize"]).strip())
        st["ram"] = round(used / total * 100)
        st["ram_total_gb"] = round(total / 1024 ** 3)
    except Exception:
        pass
    try:  # bateria (MacBook); na Macu stacjonarnym jej nie ma
        out = _run(["pmset", "-g", "batt"])
        m = re.search(r"(\d+)%;\s*([\w ]+);", out)
        if m:
            state = m.group(2).strip()
            st["battery"] = {"percent": int(m.group(1)),
                             "charging": state in ("charging", "charged", "finishing charge") or "AC Power" in out}
    except Exception:
        pass
    try:
        du = shutil.disk_usage("/System/Volumes/Data" if os.path.exists("/System/Volumes/Data") else "/")
        st["disk_free_gb"] = round(du.free / 1024 ** 3)
        st["disk_total_gb"] = round(du.total / 1024 ** 3)
    except Exception:
        pass
    try:
        boot = int(re.search(r"sec = (\d+)", _run(["sysctl", "-n", "kern.boottime"])).group(1))
        st["uptime_s"] = int(time.time() - boot)
    except Exception:
        pass
    return st


def _mac_quick_action(action, text=None):
    env = {**os.environ, "LC_CTYPE": "UTF-8", "LANG": "en_US.UTF-8"}  # polskie znaki w schowku
    if action == "lock":
        # Ctrl+Cmd+Q - systemowy skrót „Zablokuj ekran”
        osascript('tell application "System Events" to keystroke "q" using {control down, command down}')
    elif action == "display_off":
        subprocess.run(["pmset", "displaysleepnow"], check=True)
    elif action == "sleep":
        subprocess.Popen(["/bin/sh", "-c", "sleep 1; pmset sleepnow"])  # najpierw odpowiedź do tabletu
    elif action == "clipboard_get":
        return {"text": _run(["pbpaste"], env=env)}
    elif action == "clipboard_set":
        subprocess.run(["pbcopy"], input=text or "", text=True, env=env, check=True)
    else:
        raise ValueError(f"Nieznana akcja: {action}")
    return {}


def _mac_screenshot():
    """JPEG zmniejszony do 1600 px. Wymaga uprawnienia „Nagrywanie ekranu” dla Pythona."""
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        subprocess.run(["screencapture", "-x", "-t", "jpg", path], check=True, timeout=15)
        subprocess.run(["sips", "-Z", "1600", path], capture_output=True, timeout=15)
        with open(path, "rb") as f:
            return f.read(), "image/jpeg"
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
