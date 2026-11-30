"""Backend testowy (--dry-run): nic nie uruchamia, tylko wypisuje, co by zrobił."""
import socket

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

    def advertise(self, port, ip):
        return None
