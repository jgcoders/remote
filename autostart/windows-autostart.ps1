# Desk Remote - autostart serwera na Windows (skrót w folderze Autostart, bez okna konsoli).
# Uruchamiany przez windows-install.bat / windows-uninstall.bat.
param([switch]$Uninstall)

$ErrorActionPreference = 'Stop'
$Port = 8765
$Dir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Server = Join-Path $Dir 'server.py'
$Startup = [Environment]::GetFolderPath('Startup')
$Lnk = Join-Path $Startup 'Desk Remote.lnk'

function Stop-DeskRemote {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe' OR Name='py.exe'" |
        Where-Object { $_.CommandLine -like '*server.py*' } |
        ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }
}

if ($Uninstall) {
    Write-Host '== Desk Remote: wyłączanie autostartu =='
    if (Test-Path $Lnk) { Remove-Item $Lnk -Force }
    Stop-DeskRemote
    Write-Host 'OK - autostart wyłączony, serwer zatrzymany.' -ForegroundColor Green
    exit 0
}

Write-Host '== Desk Remote: autostart na Windows =='
Write-Host "Folder serwera: $Dir"
if (-not (Test-Path $Server)) { Write-Host "Nie znaleziono $Server" -ForegroundColor Red; exit 1 }

# --- znajdź Pythona i jego wersję bez konsoli (pythonw.exe)
$exe = $null
foreach ($cmd in @('py', 'python')) {
    if (Get-Command $cmd -ErrorAction SilentlyContinue) {
        try { $exe = (& $cmd -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1) } catch { }
        if ($exe -and (Test-Path $exe)) { break } else { $exe = $null }
    }
}
if (-not $exe) {
    Write-Host 'Nie znaleziono Pythona. Zainstaluj go z python.org (zaznacz "Add python.exe to PATH").' -ForegroundColor Red
    exit 1
}
$pyw = Join-Path (Split-Path $exe) 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $exe }
Write-Host "Python: $pyw"

# --- czy serwer już działa (np. w oknie start-windows.bat)?
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($busy[0].OwningProcess)" -ErrorAction SilentlyContinue
    if ($owner -and $owner.CommandLine -like '*server.py*') {
        Write-Host 'Zatrzymuję serwer działający w oknie konsoli...'
        Stop-DeskRemote
        Start-Sleep -Seconds 1
    } else {
        Write-Host "Port $Port jest zajęty przez inny program ($($owner.Name)). Zmień port albo zamknij ten program." -ForegroundColor Red
        exit 1
    }
}

# --- skrót w folderze Autostart
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($Lnk)
$s.TargetPath = $pyw
$s.Arguments = "`"$Server`""
$s.WorkingDirectory = $Dir
$s.WindowStyle = 7
$s.Description = 'Desk Remote - serwer sterowania z tabletu'
$s.Save()
Write-Host "Skrót autostartu: $Lnk"

# --- uruchom od razu i sprawdź
Start-Process -FilePath $pyw -ArgumentList "`"$Server`"" -WorkingDirectory $Dir -WindowStyle Hidden
$ok = $false
for ($i = 0; $i -lt 10; $i++) {
    Start-Sleep -Seconds 1
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://127.0.0.1:$Port/api/info" | Out-Null
        $ok = $true; break
    } catch { }
}
Write-Host ''
if ($ok) {
    Write-Host 'OK - serwer działa w tle i będzie startował razem z Windows.' -ForegroundColor Green
} else {
    Write-Host "Serwer nie odpowiada. Zobacz plik: $(Join-Path $Dir 'server.log')" -ForegroundColor Red
}
Write-Host ''
Write-Host 'Jeśli pojawi się okno Zapory Windows dla "pythonw", zaznacz Sieci prywatne i kliknij Zezwól.'
Write-Host "Komunikaty serwera: $(Join-Path $Dir 'server.log')"
Write-Host 'Wyłączenie: autostart\windows-uninstall.bat'
