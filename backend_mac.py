"""Sterowanie oknami na macOS (AppleScript / JXA). Tylko biblioteka standardowa."""
import json
import os
import socket
import subprocess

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

    def place_window(self, step, x, y, w, h):
        osascript(PLACE_WINDOW_AS, [step["app"], step.get("window", 1), x, y, w, h,
                                    step.get("timeout", 15)])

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
