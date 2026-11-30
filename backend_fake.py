"""Backend testowy (--dry-run): nic nie uruchamia, tylko wypisuje, co by zrobił."""
import random
import socket

from pngenc import encode_png

SAMPLE_WINDOWS = {
    "mac": [
        {"key": "Visual Studio Code", "step": {"app": "Visual Studio Code"}, "x": 756, "y": 25, "w": 756, "h": 920},
        {"key": "Safari", "step": {"app": "Safari"}, "x": 0, "y": 25, "w": 756, "h": 920},
        {"key": "Safari", "step": {"app": "Safari"}, "x": 100, "y": 125, "w": 600, "h": 500},
        {"key": "Slack", "step": {"app": "Slack"}, "x": 300, "y": 200, "w": 900, "h": 600},
    ],
    "windows": [
        {"key": "code", "step": {"app": "Code", "label": "Visual Studio Code",
                                 "path": r"C:\Users\Ja\AppData\Local\Programs\Microsoft VS Code\Code.exe"},
         "x": 960, "y": 0, "w": 960, "h": 1032},
        {"key": "msedge", "step": {"app": "msedge", "label": "Microsoft Edge",
                                   "path": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"},
         "x": 0, "y": 0, "w": 960, "h": 1032},
        {"key": "spotify", "step": {"app": "Spotify", "label": "Spotify"},
         "x": 1920, "y": 0, "w": 1280, "h": 984},
    ],
}
SAMPLE_SCREENS = {
    "mac": [{"x": 0, "y": 25, "w": 1512, "h": 920}],
    "windows": [{"x": 0, "y": 0, "w": 1920, "h": 1032}, {"x": 1920, "y": 0, "w": 1280, "h": 984}],
}


class FakeBackend:
    os_label = "test"
    permissions_hint = ""

    def __init__(self, os_name="mac"):
        self.os_name = os_name
        self._media = {"volume": 40, "muted": False,
                       "track": {"title": "Midnight City", "artist": "M83", "playing": True, "app": "Spotify"}}

    def _log(self, *a):
        print("  [dry-run]", *a)

    def computer_name(self):
        return socket.gethostname()

    def screens(self):
        return SAMPLE_SCREENS[self.os_name]

    def open_app(self, step):
        self._log("otwórz", step["app"], step.get("open", ""))

    def place_window(self, step, x, y, w, h):
        self._log(f"ustaw okno {step['app']} #{step.get('window', 1)} -> x={x} y={y} w={w} h={h}")

    def hide_others(self, keep_apps):
        self._log("schowaj pozostałe okna (zostaw:", ", ".join(keep_apps) + ")")

    def quit_app(self, app):
        self._log("zamknij", app)

    def focus(self, app):
        self._log("fokus", app)

    def windows(self):
        return SAMPLE_WINDOWS[self.os_name]

    def ask_pairing(self, device):
        self._log(f"parowanie z '{device}' - automatycznie zaakceptowane")
        return True

    def media_state(self):
        return {**self._media, "track": dict(self._media["track"])}

    def media_action(self, action, value=None):
        self._log("muzyka:", action, "" if value is None else value)
        m = self._media
        if action == "playpause":
            m["track"]["playing"] = not m["track"]["playing"]
        elif action in ("next", "prev"):
            m["track"]["title"] = "Następny utwór" if action == "next" else "Poprzedni utwór"
        elif action == "set_volume":
            m["volume"], m["muted"] = max(0, min(100, int(value))), False
        elif action in ("volume_up", "volume_down"):
            step = int(value or 6) * (1 if action == "volume_up" else -1)
            m["volume"], m["muted"] = max(0, min(100, m["volume"] + step)), False
        elif action == "mute":
            m["muted"] = not m["muted"]
        else:
            raise ValueError(f"Nieznana akcja: {action}")

    def stats(self):
        return {"cpu": random.randint(5, 40), "ram": 61, "ram_total_gb": 16,
                "battery": {"percent": 84, "charging": False} if self.os_name == "mac" else None,
                "disk_free_gb": 120, "disk_total_gb": 500, "uptime_s": 3 * 86400 + 5 * 3600}

    def quick_action(self, action, text=None):
        self._log("akcja:", action, repr(text) if text is not None else "")
        if action == "clipboard_get":
            return {"text": getattr(self, "_clip", "Tekst ze schowka komputera")}
        if action == "clipboard_set":
            self._clip = text or ""
        elif action not in ("lock", "display_off", "sleep"):
            raise ValueError(f"Nieznana akcja: {action}")
        return {}

    def screenshot(self):
        w, h = 320, 180  # gradient zamiast prawdziwego ekranu
        rows = [bytes(v for x in range(w) for v in (x * 255 // w, y * 255 // h, 160)) for y in range(h)]
        return encode_png(w, h, rows), "image/png"

    def advertise(self, port, ip):
        return None
