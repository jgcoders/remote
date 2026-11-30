#!/usr/bin/env python3
"""
Desk Remote - serwer na komputerze (macOS lub Windows) sterowany z tabletu po Wi-Fi.

Uruchom:   python3 server.py        (macOS)
           py server.py             (Windows)

Tylko biblioteka standardowa Pythona - nic nie trzeba instalować.
"""
import argparse
import json
import os
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

BASE = Path(__file__).resolve().parent
PROFILES_FILE = BASE / "profiles.json"
TOKEN_FILE = BASE / ".token"
INDEX_FILE = BASE / "index.html"

# pythonw.exe (Windows, bez konsoli) nie ma stdout - piszemy wtedy do pliku
if sys.stdout is None or sys.stderr is None:
    _log_path = BASE / "server.log"
    try:  # prosta rotacja: po 2 MB stary log idzie do server.log.old
        if _log_path.exists() and _log_path.stat().st_size > 2_000_000:
            os.replace(_log_path, BASE / "server.log.old")
    except OSError:
        pass
    _log_file = open(_log_path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log_file
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")  # emoji w starej konsoli Windows
    except Exception:
        pass

DISCOVERY_MAGIC = b"DESKREMOTE?"
APP_ID = "mac-remote"  # identyfikator sprawdzany przez aplikację na tablecie

backend = None
TOKEN = None
run_lock = threading.Lock()
pair_lock = threading.Lock()
profiles_lock = threading.Lock()

# --------------------------------------------------------------------------
# Predefiniowane układy okien (procenty ekranu: x, y, szerokość, wysokość)
# --------------------------------------------------------------------------
LAYOUTS = {
    "full":         (0, 0, 100, 100),
    "left-half":    (0, 0, 50, 100),
    "right-half":   (50, 0, 50, 100),
    "top-half":     (0, 0, 100, 50),
    "bottom-half":  (0, 50, 100, 50),
    "left-third":   (0, 0, 33.34, 100),
    "center-third": (33.33, 0, 33.34, 100),
    "right-third":  (66.66, 0, 33.34, 100),
    "left-two-thirds":  (0, 0, 66.67, 100),
    "right-two-thirds": (33.33, 0, 66.67, 100),
    "top-left":     (0, 0, 50, 50),
    "top-right":    (50, 0, 50, 50),
    "bottom-left":  (0, 50, 50, 50),
    "bottom-right": (50, 50, 50, 50),
    "center":       (15, 10, 70, 80),
}
QUICK_ACTIONS = {"lock", "display_off", "sleep", "clipboard_get", "clipboard_set"}
MEDIA_ACTIONS = {"playpause", "next", "prev", "volume_up", "volume_down", "mute", "set_volume"}
MAX_WINDOWS_PER_APP = 3
SNAP_TOLERANCE = 2.0  # % ekranu - tyle może się różnić, żeby uznać okno za gotowy układ
PALETTE = ["#3b82f6", "#10b981", "#f59e0b", "#8b5cf6", "#ef4444", "#06b6d4", "#ec4899", "#84cc16"]


def make_backend(dry_run=False, fake_os=None):
    if dry_run:
        from backend_fake import FakeBackend
        return FakeBackend(fake_os or ("windows" if sys.platform == "win32" else "mac"))
    if sys.platform == "darwin":
        from backend_mac import MacBackend
        return MacBackend()
    if sys.platform == "win32":
        from backend_windows import WindowsBackend
        return WindowsBackend()
    print("Ten system nie jest obsługiwany (tylko macOS i Windows) - włączam tryb testowy --dry-run.")
    from backend_fake import FakeBackend
    return FakeBackend(fake_os or "mac")


# --------------------------------------------------------------------------
# Uruchamianie profilu
# --------------------------------------------------------------------------

def resolve_rect(step, screens):
    """Zamienia 'layout' (nazwa albo {x,y,w,h} w %) na piksele."""
    layout = step.get("layout", "full")
    if isinstance(layout, str):
        if layout not in LAYOUTS:
            raise ValueError(f"Nieznany layout: {layout}")
        pct = LAYOUTS[layout]
    else:
        pct = (layout.get("x", 0), layout.get("y", 0), layout.get("w", 100), layout.get("h", 100))
    idx = int(step.get("screen", 0))
    s = screens[idx] if idx < len(screens) else screens[0]
    x = s["x"] + s["w"] * pct[0] / 100
    y = s["y"] + s["h"] * pct[1] / 100
    w = s["w"] * pct[2] / 100
    h = s["h"] * pct[3] / 100
    return round(x), round(y), round(w), round(h)


def _do(log, label, fn, *args):
    try:
        fn(*args)
        log.append({"step": label, "ok": True})
    except Exception as e:
        log.append({"step": label, "ok": False, "error": str(e) or e.__class__.__name__})


def run_profile(profile):
    if hasattr(backend, "begin_run"):
        backend.begin_run()
    try:
        return _run_profile(profile)
    finally:
        if hasattr(backend, "end_run"):
            backend.end_run()


def _run_profile(profile):
    log = []
    screens = backend.screens()
    steps = profile.get("steps", [])

    if profile.get("hide_others"):
        _do(log, "Schowaj pozostałe okna", backend.hide_others,
            [s.get("process") or s.get("path") or s["app"] for s in steps])

    for app in profile.get("quit", []):
        _do(log, f"Zamknij {app}", backend.quit_app, app)

    for step in steps:
        def one(step=step):
            backend.open_app(step)
            if step.get("layout", "full") is not None:  # "layout": null = nie ruszaj okna
                backend.place_window(step, *resolve_rect(step, screens))
        _do(log, step.get("label") or step["app"], one)
        time.sleep(float(step.get("delay", 0.4)))

    # Na koniec aktywna ma być wskazana aplikacja (ta, w której zaczynasz pracę)
    if profile.get("focus"):
        _do(log, f"Fokus: {profile['focus']}", backend.focus, profile["focus"])
    return log


# --------------------------------------------------------------------------
# Zapisywanie aktualnego układu okien
# --------------------------------------------------------------------------

def snap_layout(pct):
    """Jeśli okno pasuje do gotowego układu (np. left-half), zwraca jego nazwę - czytelniejszy JSON."""
    for name, ref in LAYOUTS.items():
        if all(abs(a - b) <= SNAP_TOLERANCE for a, b in zip(pct, ref)):
            return name
    x, y, w, h = (round(v, 1) for v in pct)
    return {"x": x, "y": y, "w": w, "h": h}


def capture_steps():
    """Zwraca (kroki, aplikacja_na_wierzchu) odtwarzające obecny układ okien."""
    screens = backend.screens()
    steps, per_app = [], {}
    for w in backend.windows():  # od wierzchu
        n = per_app.get(w["key"], 0) + 1
        per_app[w["key"]] = n
        if n > MAX_WINDOWS_PER_APP:
            continue
        cx, cy = w["x"] + w["w"] / 2, w["y"] + w["h"] / 2
        idx = next((i for i, s in enumerate(screens)
                    if s["x"] <= cx < s["x"] + s["w"] and s["y"] <= cy < s["y"] + s["h"]), 0)
        s = screens[idx]
        # obcinamy do widocznego obszaru ekranu i przeliczamy na procenty
        x1 = min(max(w["x"], s["x"]), s["x"] + s["w"])
        y1 = min(max(w["y"], s["y"]), s["y"] + s["h"])
        x2 = min(max(w["x"] + w["w"], s["x"]), s["x"] + s["w"])
        y2 = min(max(w["y"] + w["h"], s["y"]), s["y"] + s["h"])
        pct = ((x1 - s["x"]) / s["w"] * 100, (y1 - s["y"]) / s["h"] * 100,
               (x2 - x1) / s["w"] * 100, (y2 - y1) / s["h"] * 100)
        step = dict(w["step"])
        step["layout"] = snap_layout(pct)
        if idx:
            step["screen"] = idx
        if n > 1:
            step["window"] = n
            step["timeout"] = 4  # dodatkowe okno może nie istnieć po ponownym starcie aplikacji
        steps.append(step)
    if not steps:
        raise RuntimeError("Nie znalazłem żadnych okien na ekranie")
    focus = steps[0]["app"]
    steps.reverse()  # od spodu do wierzchu - ostatnie ustawione okno ląduje na górze
    return steps, focus


def plural_okno(n):
    if n == 1:
        return "okno"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return "okna"
    return "okien"


def slugify(name):
    tr = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")
    s = "".join(c if c.isalnum() else "-" for c in name.translate(tr).lower())
    s = "-".join(p for p in s.split("-") if p)
    return s or "profil"


def load_profiles():
    if not PROFILES_FILE.exists():
        return {}
    with open(PROFILES_FILE, encoding="utf-8") as f:
        return json.load(f)


def visible_profiles():
    """Profile dla tego systemu (bez pola "os" - widoczne wszędzie)."""
    return {pid: p for pid, p in load_profiles().items()
            if p.get("os") in (None, "", backend.os_name)}


def save_profiles(data):
    """Zapis z kopią zapasową (profiles.json.bak) i bez ryzyka uszkodzenia pliku."""
    if PROFILES_FILE.exists():
        PROFILES_FILE.with_suffix(".json.bak").write_bytes(PROFILES_FILE.read_bytes())
    tmp = PROFILES_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, PROFILES_FILE)


def save_current_layout(name=None, icon=None, overwrite_id=None, hide_others=True):
    steps, focus = capture_steps()
    with profiles_lock:
        data = load_profiles()
        if overwrite_id:
            if overwrite_id not in data:
                raise KeyError(f"Brak profilu {overwrite_id}")
            pid = overwrite_id
            prof = data[pid]
            if name:
                prof["name"] = name
            if icon:
                prof["icon"] = icon
        else:
            name = (name or "").strip() or "Nowy profil"
            pid, base, i = slugify(name), slugify(name), 2
            while pid in data:
                pid, i = f"{base}-{i}", i + 1
            prof = {"name": name, "icon": icon or "🖥️",
                    "color": PALETTE[len(data) % len(PALETTE)]}
            data[pid] = prof
        prof["os"] = backend.os_name
        prof["description"] = f"Zapisany układ: {len(steps)} {plural_okno(len(steps))}"
        prof["hide_others"] = hide_others
        prof["steps"] = steps
        prof["focus"] = focus
        save_profiles(data)
    apps = list(dict.fromkeys(s.get("label") or s["app"] for s in steps))
    return pid, prof, apps


def delete_profile(pid):
    with profiles_lock:
        data = load_profiles()
        if pid not in data:
            raise KeyError(f"Brak profilu {pid}")
        del data[pid]
        save_profiles(data)


def profile_summary(pid, p):
    return {"id": pid, "name": p.get("name", pid), "icon": p.get("icon", ""),
            "color": p.get("color", ""), "description": p.get("description", ""),
            "apps": [s.get("label") or s["app"] for s in p.get("steps", [])]}


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def get_token():
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    tok = secrets.token_urlsafe(12)
    TOKEN_FILE.write_text(tok)
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass
    return tok


def server_info(port):
    return {"name": backend.computer_name(), "app": APP_ID, "version": 5,
            "os": backend.os_name, "port": port}


class Handler(BaseHTTPRequestHandler):
    server_version = "DeskRemote/3"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.client_address[0], fmt % args))

    def log_request(self, code="-", size="-"):
        # Tablet sprawdza połączenie co 10 s - nie zaśmiecamy tym logu (ważne przy autostarcie)
        if self.command == "GET" and urlparse(self.path).path in ("/api/profiles", "/api/info", "/api/media", "/api/stats", "/") \
                and str(code) in ("200", "304"):
            return
        super().log_request(code, size)

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        q = parse_qs(urlparse(self.path).query)
        tok = self.headers.get("X-Token") or (q.get("token") or [None])[0]
        return tok is not None and secrets.compare_digest(tok, TOKEN)

    def _json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._send(200, INDEX_FILE.read_bytes(), "text/html; charset=utf-8")
        if path == "/manifest.json":
            return self._send(200, {
                "name": "Desk Remote", "short_name": "Desk Remote",
                "start_url": "/", "display": "standalone",
                "background_color": "#0f1115", "theme_color": "#0f1115",
            }, "application/manifest+json")
        if path == "/api/info":
            return self._send(200, server_info(self.server.server_address[1]))
        if not self._authorized():
            return self._send(401, {"error": "Zły lub brak tokenu"})
        if path == "/api/stats":
            try:
                return self._send(200, backend.stats())
            except Exception as e:
                return self._send(500, {"error": f"Nie mogę odczytać stanu komputera: {e}"})
        if path == "/api/screenshot":
            try:
                data, ctype = backend.screenshot()
            except Exception as e:
                return self._send(500, {"error": f"Nie udało się zrobić zrzutu ekranu: {e}"})
            return self._send(200, data, ctype)
        if path == "/api/media":
            try:
                return self._send(200, backend.media_state())
            except Exception as e:
                return self._send(500, {"error": f"Nie mogę odczytać stanu muzyki: {e}"})
        if path == "/api/profiles":
            try:
                data = visible_profiles()
            except Exception as e:
                return self._send(500, {"error": f"profiles.json: {e}"})
            return self._send(200, [profile_summary(pid, p) for pid, p in data.items()])
        return self._send(404, {"error": "Not found"})

    def do_DELETE(self):
        path = urlparse(self.path).path
        if not self._authorized():
            return self._send(401, {"error": "Zły lub brak tokenu"})
        if path.startswith("/api/profiles/"):
            pid = unquote(path[len("/api/profiles/"):])
            try:
                delete_profile(pid)
            except KeyError as e:
                return self._send(404, {"error": str(e.args[0])})
            except Exception as e:
                return self._send(500, {"error": str(e)})
            print(f"🗑  Usunięto profil: {pid}")
            return self._send(200, {"deleted": pid})
        return self._send(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/pair":
            device = str(self._json_body().get("device") or "Tablet")
            if not pair_lock.acquire(blocking=False):
                return self._send(409, {"error": "Na komputerze czeka już inna prośba o połączenie"})
            try:
                print(f"🔗 Prośba o parowanie od: {device} ({self.client_address[0]})")
                try:
                    ok = backend.ask_pairing(device)
                except Exception as e:
                    print("Błąd okienka parowania:", e)
                    ok = False
            finally:
                pair_lock.release()
            if ok:
                return self._send(200, {"token": TOKEN, "name": backend.computer_name()})
            return self._send(403, {"error": "Połączenie odrzucone na komputerze"})
        if not self._authorized():
            return self._send(401, {"error": "Zły lub brak tokenu"})
        if path == "/api/action":
            # body: {"action": "lock|display_off|sleep|clipboard_get|clipboard_set", "text": "..."}
            body = self._json_body()
            action = str(body.get("action") or "")
            if action not in QUICK_ACTIONS:
                return self._send(400, {"error": f"Nieznana akcja: {action}"})
            try:
                result = backend.quick_action(action, body.get("text"))
            except Exception as e:
                return self._send(500, {"error": f"Nie udało się: {e}"})
            print(f"⚡ Akcja: {action}")
            return self._send(200, {"ok": True, **(result or {})})
        if path == "/api/media":
            # body: {"action": "playpause|next|prev|volume_up|volume_down|mute|set_volume", "value": 0-100}
            body = self._json_body()
            action = str(body.get("action") or "")
            if action not in MEDIA_ACTIONS:
                return self._send(400, {"error": f"Nieznana akcja: {action}"})
            if action == "set_volume" and not isinstance(body.get("value"), (int, float)):
                return self._send(400, {"error": "set_volume wymaga liczby 0-100 w polu value"})
            try:
                backend.media_action(action, body.get("value"))
                if action in ("playpause", "next", "prev"):
                    time.sleep(0.4)  # odtwarzacz potrzebuje chwili, zanim pokaże nowy utwór
                return self._send(200, backend.media_state())
            except Exception as e:
                return self._send(500, {"error": f"Nie udało się: {e}"})
        if path == "/api/capture":
            # body: {"name": "...", "icon": "💼", "overwrite": "id-profilu" (opcjonalnie)}
            body = self._json_body()
            try:
                pid, prof, apps = save_current_layout(
                    name=body.get("name"), icon=body.get("icon"),
                    overwrite_id=body.get("overwrite"),
                    hide_others=bool(body.get("hide_others", True)))
            except KeyError as e:
                return self._send(404, {"error": str(e.args[0])})
            except Exception as e:
                return self._send(500, {"error": f"Nie udało się zapisać układu: {e}"})
            print(f"💾 Zapisano układ jako profil: {pid} ({', '.join(apps)})")
            return self._send(200, {"profile": profile_summary(pid, prof), "steps": prof["steps"]})
        if path.startswith("/api/run/"):
            pid = unquote(path[len("/api/run/"):])
            try:
                profiles = visible_profiles()
            except Exception as e:
                return self._send(500, {"error": f"profiles.json: {e}"})
            if pid not in profiles:
                return self._send(404, {"error": f"Brak profilu {pid}"})
            if not run_lock.acquire(blocking=False):
                return self._send(409, {"error": "Inny profil jest właśnie uruchamiany"})
            try:
                print(f"▶ Uruchamiam profil: {pid}")
                log = run_profile(profiles[pid])
            finally:
                run_lock.release()
            return self._send(200, {"profile": pid, "log": log,
                                    "ok": all(s["ok"] for s in log)})
        return self._send(404, {"error": "Not found"})


# --------------------------------------------------------------------------
# Wykrywanie w sieci: odpowiadamy na rozgłoszenie UDP z tabletu
# --------------------------------------------------------------------------

def discovery_responder(port):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", port))
    except OSError as e:
        print("Wykrywanie UDP wyłączone:", e)
        return
    reply = json.dumps(server_info(port), ensure_ascii=False).encode()
    while True:
        try:
            data, addr = s.recvfrom(1024)
            if data.strip() == DISCOVERY_MAGIC:
                s.sendto(reply, addr)
        except OSError:
            time.sleep(1)


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    global backend, TOKEN
    ap = argparse.ArgumentParser(description="Desk Remote server")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--dry-run", action="store_true",
                    help="nic nie uruchamiaj, tylko wypisuj co by się stało (do testów)")
    ap.add_argument("--fake-os", choices=["mac", "windows"], help="system udawany w trybie --dry-run")
    ap.add_argument("--run", metavar="PROFIL",
                    help="uruchom profil od razu z terminala i zakończ (test)")
    ap.add_argument("--diagnose", nargs="?", const="", metavar="APLIKACJA",
                    help="sprawdź uprawnienia i przetestuj przesuwanie okien (np. --diagnose Safari)")
    ap.add_argument("--capture", metavar="NAZWA",
                    help="zapisz obecny układ okien jako nowy profil i zakończ")
    a = ap.parse_args()
    backend = make_backend(a.dry_run, a.fake_os)
    TOKEN = get_token()

    if a.diagnose is not None:
        if hasattr(backend, "diagnose"):
            backend.diagnose(a.diagnose or None)
        else:
            print("Diagnostyka jest dostępna tylko na macOS.")
        return

    if a.capture:
        pid, prof, apps = save_current_layout(name=a.capture)
        print(f"💾 Zapisano profil '{pid}':")
        for st in prof["steps"]:
            print("   ", st.get("label") or st["app"], st["layout"],
                  f"(okno {st['window']})" if "window" in st else "")
        return

    if a.run:
        profiles = visible_profiles()
        if a.run not in profiles:
            print(f"Brak profilu '{a.run}' dla tego systemu. Dostępne: {', '.join(profiles) or 'brak'}")
            return
        for entry in run_profile(profiles[a.run]):
            print(("✅ " if entry["ok"] else "❌ ") + entry["step"], entry.get("error", ""))
        return

    httpd = ThreadingHTTPServer(("0.0.0.0", a.port), Handler)
    ip = lan_ip()
    stop_advertising = backend.advertise(a.port, ip)
    threading.Thread(target=discovery_responder, args=(a.port,), daemon=True).start()
    url = f"http://{ip}:{a.port}/?token={TOKEN}"
    print("=" * 64)
    print(f" Desk Remote działa na: {backend.computer_name()} ({backend.os_label})")
    print(f" Aplikacja na tablecie znajdzie ten komputer sama (adres: {ip})")
    print(f" Przeglądarka na tablecie:  {url}")
    if backend.permissions_hint:
        print(f" Uprawnienia: {backend.permissions_hint}")
    print("=" * 64)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStop.")
    finally:
        if stop_advertising:
            stop_advertising()


if __name__ == "__main__":
    main()
