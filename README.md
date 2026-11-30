# Desk Remote: tablet steruje Makiem i komputerem z Windows

Tablet (Android) i komputer są w tej samej sieci Wi-Fi. Na komputerze działa mały serwer,
a na tablecie masz aplikację z kafelkami profili. Klikasz „Work” i programy
otwierają się po kolei, każdy w swoim miejscu na ekranie.

```
[Tablet: aplikacja] --Wi-Fi--> [Mac:     server.py] --AppleScript--> okna
                          └--> [Windows: server.py] --WinAPI-------> okna
```

Ten sam folder i ten sam `server.py` działają na obu systemach.

## Kilka komputerów naraz: podzielony ekran
Tablet może być sparowany z kilkoma komputerami, np. MacBookiem i PC. Ekran dzieli się wtedy na części:

- **tablet w poziomie:** komputery obok siebie (Mac po lewej, Windows po prawej),
- **tablet w pionie:** jeden pod drugim.

Każda połowa jest niezależna: ma nagłówek ze statusem połączenia, swoje profile, kafelek
„+ Zapisz obecny układ” i swój log. Przewija się osobno. Profil uruchamia się **tylko na komputerze,
w którego połowie go stukniesz**, nawet jeśli drugi komputer ma profil o tej samej nazwie.
Można za to odpalić jednocześnie „Work” na Macu i „Work” na PC, stukając oba kafelki.

- **Dodanie komputera:** przycisk **＋** u góry. Kolejność połówek = kolejność dodania.
- **⋯ w nagłówku połowy:** odśwież, zapisz układ, połącz ponownie (nowe parowanie), usuń z tabletu.

## Stan komputera i szybkie akcje
W nagłówku każdej połówki ekranu jest linijka ze stanem komputera, odświeżana co 5 sekund:

```
CPU 23%  ·  RAM 61% z 16 GB  ·  🔋 84% ⚡  ·  💾 120 GB wolne  ·  ⏱ 3 d 5 h
```

Robi się pomarańczowa, gdy coś wymaga uwagi: procesor ≥ 85%, pamięć ≥ 90%, mniej niż 10 GB
na dysku albo bateria poniżej 20% bez ładowania. Bateria pokazuje się tylko w laptopach.

Nad paskiem muzyki jest rząd **szybkich akcji** (przewijany w bok):

| Akcja | Mac | Windows |
|---|---|---|
| 🔒 Zablokuj | skrót Ctrl+Cmd+Q | blokada jak Win+L |
| 🌙 Wygaś ekran | wygaszenie monitora | wyłączenie monitora |
| 😴 Uśpij | uśpienie (po potwierdzeniu) | uśpienie (po potwierdzeniu) |
| 📸 Zrzut ekranu | podgląd na tablecie, opcja „Zapisz w galerii” | to samo, wszystkie monitory |
| 📤 Wyślij schowek | tekst ze schowka tabletu trafia do schowka komputera | to samo |
| 📥 Pobierz schowek | tekst ze schowka komputera trafia do schowka tabletu | to samo |

**Uprawnienia na Macu:** blokada działa przez „Dostępność” (już nadaną). **Zrzut ekranu wymaga
uprawnienia „Nagrywanie ekranu”** dla Pythona: Ustawienia systemowe → Prywatność i ochrona →
Nagrywanie ekranu i dźwięku → dodaj tę samą ścieżkę Pythona co w „Dostępności”. Bez tego zrzut
pokaże tylko tapetę.

API: `GET /api/stats`, `GET /api/screenshot` (obraz PNG/JPEG) i `POST /api/action` z
`{"action": "lock|display_off|sleep|clipboard_get|clipboard_set", "text": "..."}`.

## Muzyka i głośność
Na dole każdej połówki ekranu jest pasek sterowania muzyką tego komputera:

- **⏮ ⏯ ⏭**: poprzedni utwór, odtwarzanie/pauza, następny. Działa jak klawisze multimedialne
  na klawiaturze, więc z każdym odtwarzaczem: Spotify, Muzyka (Apple Music), YouTube w przeglądarce…
- **suwak głośności** i przycisk **wyciszenia** 🔊/🔇: głośność całego systemu.
- **co teraz gra:** na Macu ze Spotify albo z aplikacji Muzyka, na Windows ze Spotify.
  Inne odtwarzacze da się sterować, ale ich utwór się nie wyświetla.

Na Macu klawisze multimedialne wymagają tego samego uprawnienia „Dostępność” co przesuwanie okien.
Przy pierwszym odczycie utworu macOS zapyta o dostęp do Spotify lub Muzyki: kliknij „Pozwól”.

API (dla własnych skryptów): `GET /api/media` zwraca stan, a `POST /api/media` z
`{"action": "playpause|next|prev|volume_up|volume_down|mute|set_volume", "value": 0-100}` wykonuje akcję.

## 1. Uruchomienie na Macu

Wymagany jest tylko `python3`. Jeśli go nie ma, macOS zaproponuje instalację
Command Line Tools.

```bash
cd ~/mac-remote
```

```bash
python3 server.py
```

Serwer wypisze adres w stylu `http://192.168.1.23:8765/?token=AbC...`.

### Uprawnienia (jednorazowo)
Przy pierwszym uruchomieniu profilu macOS zapyta o zgody. Trzeba włączyć:
- **Ustawienia systemowe → Prywatność i ochrona → Dostępność** → Terminal
  (to pozwala przesuwać okna),
- **Automatyzacja** → Terminal → „System Events” (pojawi się okienko, kliknij „Pozwól”).

Jeśli macOS zapyta, czy Python może przyjmować połączenia przychodzące, kliknij „Pozwól”.

**Okna się nie przesuwają albo nie zmieniają rozmiaru?** Prawie zawsze brakuje uprawnienia
„Dostępność” dla aplikacji, w której działa serwer (Terminal, iTerm, VS Code…). Tablet pokaże
wtedy w logu „Brak uprawnienia „Dostępność””. Po włączeniu uprawnienia zrestartuj serwer.
Diagnostyka sprawdzi uprawnienie i na żywo przesunie okno wybranej aplikacji na lewą
i prawą połowę ekranu:

```bash
python3 server.py --diagnose Safari
```

Serwer zmienia rozmiar okien bezpośrednio przez Accessibility API macOS (jak Rectangle),
także w Chrome, Spotify i aplikacjach na Electronie. Przy kilku oknach jednej aplikacji
(np. 3 okna Findera) każde trafia na swoje miejsce. Jeśli profil ma okno, którego akurat
nie ma (np. zamknięte okno połączenia), ten krok pokaże ❌, a reszta zadziała normalnie.

Możesz sprawdzić profil bez tabletu, prosto z terminala:

```bash
python3 server.py --run work
```

## 1b. Uruchomienie na Windows 10/11

1. Zainstaluj **Pythona** ze strony python.org (Download → Windows). W instalatorze
   zaznacz **„Add python.exe to PATH”**. Nic więcej nie trzeba doinstalowywać.
2. Rozpakuj folder w dowolnym miejscu, np. `C:\Users\Ty\Desk Remote`.
3. Kliknij dwukrotnie **`start-windows.bat`**. Otworzy się czarne okno z napisem „Desk Remote działa”.
   Nie zamykaj go, bo zamknięcie wyłącza serwer. Możesz je zminimalizować.
4. **Zapora Windows** zapyta o dostęp dla Pythona: zaznacz **Sieci prywatne** i kliknij **Zezwól**.
5. Twoje Wi-Fi musi mieć w Windows profil **prywatny**: Ustawienia → Sieć i Internet → Wi-Fi →
   (Twoja sieć) → Typ profilu sieciowego → **Prywatna**. W sieci „publicznej” tablet nie znajdzie komputera.

Przy parowaniu na PC wyskoczy okienko „Desk Remote”: kliknij **Tak**.

Test bez tabletu (w wierszu poleceń, w folderze serwera):

```bash
py server.py --run win-work
```

### Specyfika Windows
- W profilach Windows program podaje się nazwą pliku `.exe` bez rozszerzenia: `msedge`, `chrome`,
  `notepad`, `explorer`, `Code` (VS Code), `Spotify`. Pole `label` to tylko ładna nazwa na tablecie.
  Przy zapisie układu wszystko wypełnia się samo, razem z pełną ścieżką do programu (`path`).
- Jeśli program już działa, serwer **nie uruchamia go drugi raz**, tylko przesuwa jego okno.
  Nowe okno otwiera się tylko wtedy, gdy krok ma `open` (np. adres strony).
- `hide_others` minimalizuje okna programów, których nie ma w profilu.
- Nie da się sterować programami ze Sklepu w starym stylu (Kalkulator, Ustawienia) ani oknami
  uruchomionymi jako administrator (np. Menedżer zadań), chyba że serwer też uruchomisz jako administrator.
- Działa skalowanie ekranu (125%, 150%…) i kilka monitorów.

## 2. Tablet: aplikacja Android (zalecane)
Projekt jest w folderze `android/` (Kotlin, bez zewnętrznych bibliotek, Android 8.0+).

1. W Android Studio wybierz **File → Open**, wskaż folder `android` i poczekaj na Gradle Sync.
2. Na tablecie włącz **Opcje programisty → Debugowanie USB** (albo debugowanie bezprzewodowe).
   Podłącz tablet, wybierz go na liście urządzeń i kliknij **Run ▶**.
   Gotowy plik APK zbudujesz przez **Build → Build App Bundle(s) / APK(s) → Build APK(s)**.
3. Aplikacja sama znajdzie komputery w sieci Wi-Fi (🍏 Mac, 🪟 Windows). Stuknij komputer,
   a na nim wyskoczy okienko z pytaniem o zgodę. Po zgodzie tablet jest sparowany na stałe.
4. Jeśli komputer się nie pojawi, wpisz jego IP ręcznie (serwer wypisuje je przy starcie).

**Emulator:** emulator nie widzi sieci Wi-Fi przez Bonjour. Wpisz ręcznie adres `10.0.2.2`,
czyli komputer, na którym działa emulator.

W ustawieniach ⚙ możesz włączyć opcję „Nie wygaszaj ekranu”, gdy tablet ma leżeć jako panel sterowania,
oraz zmienić komputer.

### Alternatywa bez aplikacji: przeglądarka
Otwórz w Chrome adres z tokenem wypisany przez serwer, a potem w menu ⋮ wybierz **Dodaj do ekranu głównego**.

Wskazówka: w ustawieniach routera przypisz Macowi stały adres IP (rezerwacja DHCP),
żeby adres się nie zmieniał.

**W `profiles.json` każdy profil ma pole `"os": "mac"` albo `"os": "windows"`.** Tablet pokazuje tylko
profile dla systemu, z którym jest połączony. Dzięki temu jeden plik może leżeć np. w iCloud albo
na OneDrive i służyć obu komputerom. Profil bez pola `os` widać na obu systemach.

## 3. Zapisywanie obecnego układu okien (najprostszy sposób na profil)
1. Ułóż okna na komputerze dokładnie tak, jak chcesz.
2. Na tablecie stuknij kafelek **„+ Zapisz obecny układ”**, wpisz nazwę i wybierz ikonę.
3. Gotowe. Nowy profil od razu pojawia się na liście.

Możesz też zapisać układ z terminala na komputerze (na Windows użyj `py` zamiast `python3`):

```bash
python3 server.py --capture "Work"
```

Szczegóły:
- Zapisują się okna widoczne na ekranie (do 3 okien na aplikację), na każdym monitorze.
  Okna zminimalizowane i z innych biurek (Spaces) są pomijane.
- Kolejność jest zachowana: okno, które było na wierzchu, na końcu też ląduje na wierzchu.
- Okna przyklejone do połówek lub ćwiartek ekranu dostają czytelne nazwy, np. `left-half`.
  Pozostałe zapisują się jako procenty ekranu, więc układ działa też po zmianie rozdzielczości.
- **Przytrzymaj kafelek** profilu na tablecie, żeby nadpisać go nowym układem albo usunąć.
  Poprzednia wersja pliku trafia do `profiles.json.bak`.
- Nie zapisują się otwarte strony ani pliki. Jeśli chcesz, żeby Safari otwierało konkretny adres,
  dopisz go do kroku w `profiles.json`, np. `"open": "https://..."`.
- Okno Terminala (lub czarne okno serwera w Windows) też się zapisze. Zminimalizuj je przed zapisem,
  jeśli nie ma być częścią profilu.

## 4. Profile (`profiles.json`)

```json
"work": {
  "name": "Work", "icon": "💼", "color": "#3b82f6",
  "hide_others": true,
  "quit": ["Music"],
  "steps": [
    { "app": "Safari", "open": "https://calendar.google.com", "layout": "left-half" },
    { "app": "Visual Studio Code", "open": "~/projekty/app", "layout": "right-half", "screen": 0 },
    { "app": "Slack", "layout": { "x": 60, "y": 0, "w": 40, "h": 50 } }
  ],
  "focus": "Visual Studio Code"
}
```

| Pole | Znaczenie |
|---|---|
| `steps` | aplikacje otwierane **w tej kolejności** |
| `app` | nazwa aplikacji, taka jak w folderze Programy |
| `open` | URL, plik lub folder (albo lista) do otwarcia w tej aplikacji |
| `layout` | gotowy układ albo `{x,y,w,h}` w % ekranu; `null` = nie ruszaj okna |
| `screen` | numer monitora (0 = główny) |
| `window` | które okno aplikacji ustawić (domyślnie 1) |
| `delay`, `timeout` | pauza po kroku i maksymalny czas czekania na okno (w sekundach) |
| `hide_others` | najpierw chowa wszystkie inne okna |
| `quit` | aplikacje do zamknięcia na start |
| `focus` | aplikacja wysunięta na wierzch na końcu |

Gotowe układy: `full`, `left-half`, `right-half`, `top-half`, `bottom-half`,
`left-third`, `center-third`, `right-third`, `left-two-thirds`, `right-two-thirds`,
`top-left`, `top-right`, `bottom-left`, `bottom-right`, `center`.

Po edycji `profiles.json` nie trzeba restartować serwera. Wystarczy odświeżyć stronę na tablecie.

## 5. Autostart (serwer startuje sam razem z komputerem)

Gotowe skrypty są w folderze `autostart/`. Uruchamiasz je raz.

### macOS
1. Folder serwera musi leżeć **w katalogu domowym** (np. `~/mac-remote`), a **nie** na Biurku,
   w Dokumentach, Pobranych ani w iCloud. macOS nie pozwala usługom w tle czytać tych miejsc.
2. Zamknij serwer, jeśli działa w Terminalu (Ctrl+C).
3. W Finderze kliknij **prawym przyciskiem** `autostart/mac-install.command` → **Otwórz** → **Otwórz**.
   Za pierwszym razem macOS pyta, bo skrypt pochodzi z internetu. Możesz też uruchomić go w Terminalu:

   ```bash
   bash ~/mac-remote/autostart/mac-install.command
   ```
4. Skrypt pokaże ścieżkę do Pythona i otworzy ustawienia **Dostępności**. Kliknij **+**,
   naciśnij **Cmd+Shift+G**, wklej tę ścieżkę i dodaj ją. Bez tego okna się nie przesuną.
5. Przy pierwszym uruchomieniu profilu kliknij **Pozwól** przy dostępie do „System Events”.

Serwer działa w tle, startuje po zalogowaniu i sam się podnosi, gdy przestanie działać.
Log: `~/Library/Logs/DeskRemote.log`. Wyłączenie: `autostart/mac-uninstall.command`.

### Windows
1. Zamknij czarne okno serwera, jeśli jest otwarte (skrypt i tak je wykryje i zatrzyma).
2. Kliknij dwukrotnie **`autostart\windows-install.bat`**.
3. Jeśli pojawi się okno **Zapory Windows** dla „pythonw”, zaznacz **Sieci prywatne** i kliknij **Zezwól**.

Serwer działa w tle, bez okna, i startuje po zalogowaniu do Windows.
Log: `server.log` w folderze serwera. Wyłączenie: `autostart\windows-uninstall.bat`.

**Uwaga:** jeśli przeniesiesz folder serwera, uruchom skrypt instalacyjny jeszcze raz.

## Bezpieczeństwo
- Serwer działa tylko w sieci lokalnej i wymaga tokenu, który jest zapisany w pliku `.token`.
  Aplikacja dostaje token dopiero po zgodzie w okienku na komputerze.
- Żeby wygenerować nowy token, usuń plik `.token` i zrestartuj serwer.
- Komunikacja odbywa się po zwykłym HTTP. Używaj tego w domowej sieci, nie w publicznym Wi-Fi.
