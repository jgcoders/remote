#!/bin/bash
# Desk Remote - autostart serwera na macOS (LaunchAgent).
# Uruchom dwuklikiem w Finderze albo w Terminalu:  bash autostart/mac-install.command
set -e
pause() { [ -t 0 ] && read -r -p "Enter, aby zamknąć..." _ || true; }
DIR="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.deskremote.server"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/DeskRemote.log"
PORT=8765

echo "== Desk Remote: autostart na Macu =="
echo "Folder serwera: $DIR"

case "$DIR" in
  "$HOME/Desktop"*|"$HOME/Documents"*|"$HOME/Downloads"*|"$HOME/Library/Mobile Documents"*)
    echo
    echo "UWAGA: folder leży w Biurku / Dokumentach / Pobranych / iCloud."
    echo "macOS nie pozwala usługom w tle czytać tych folderów, więc autostart by nie zadziałał."
    echo "Przenieś folder do katalogu domowego (np. $HOME/mac-remote) i uruchom skrypt stamtąd."
    pause; exit 1;;
esac

if ! command -v python3 >/dev/null 2>&1; then
  echo "Nie znaleziono python3. Uruchom w Terminalu 'python3', zainstaluj narzędzia i spróbuj ponownie."
  pause; exit 1
fi
# Prawdziwa ścieżka Pythona - to jej trzeba nadać uprawnienie „Dostępność”
# Prawdziwy plik (bez skrótów) - macOS przypisuje uprawnienia do konkretnego pliku programu
PY="$(python3 -c 'import os, sys; print(os.path.realpath(sys.executable))')"
echo "Python: $PY"

# Stare wersje usługi (jeśli były)
for old in "$LABEL" com.macremote; do
  launchctl bootout "gui/$(id -u)/$old" 2>/dev/null || true
  [ "$old" != "$LABEL" ] && rm -f "$HOME/Library/LaunchAgents/$old.plist"
done

if lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  echo
  echo "UWAGA: port $PORT jest zajęty - prawdopodobnie serwer działa w oknie Terminala."
  echo "Zamknij tamto okno (Ctrl+C) i uruchom ten skrypt jeszcze raz."
  pause; exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cat > "$PLIST" <<PLISTEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>$DIR/server.py</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>ProcessType</key><string>Interactive</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONIOENCODING</key><string>utf-8</string>
    <key>PYTHONUNBUFFERED</key><string>1</string>
  </dict>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLISTEOF

launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Usługa zainstalowana: $PLIST"

# Sprawdzenie, czy serwer odpowiada
for i in 1 2 3 4 5 6 7 8 9 10; do
  if curl -s "http://127.0.0.1:$PORT/api/info" >/dev/null 2>&1; then OK=1; break; fi
  sleep 1
done
echo
if [ -n "$OK" ]; then
  echo "✅ Serwer działa i będzie startował automatycznie po zalogowaniu."
else
  echo "❌ Serwer nie odpowiada. Zobacz log: $LOG"
fi

cat <<INFO

WAŻNE - jednorazowo nadaj uprawnienie do przesuwania okien:
  Ustawienia systemowe → Prywatność i ochrona → Dostępność → przycisk „+”
  i wskaż plik:
    $PY
  (w oknie wyboru naciśnij Cmd+Shift+G i wklej tę ścieżkę).
Przy pierwszym uruchomieniu profilu macOS zapyta też o dostęp do „System Events” - kliknij „Pozwól”.

Log serwera:   $LOG
Wyłączenie:    autostart/mac-uninstall.command
INFO
open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility" 2>/dev/null || true
pause
