# Ein-Klick-Start fuer den Menue-Workflow: Server + Arena-Supervisor +
# Spiel-Client. Die Agenten selbst werden danach IM SPIEL gestartet
# (Taste Einfg -> Arena-Menue). UTF-8 BOM for Windows PowerShell 5.1.

param([ValidateSet('de', 'en')][string]$UiLanguage)

$repo = Split-Path $PSScriptRoot -Parent
$serverDir = $(if ($env:DAYZ_SERVER_DIR) { $env:DAYZ_SERVER_DIR } else { "C:\Program Files (x86)\Steam\steamapps\common\DayZServer" })
$state = Join-Path $serverDir "profiles\IsuSurvivor\state_viktor.json"
$cfgFile = Join-Path $serverDir "serverDZ-isu.cfg"
$activeMapFile = Join-Path $repo "arena\active_map.txt"
$campFile = Join-Path $serverDir "profiles\IsuSurvivor\camp.txt"

. (Join-Path $PSScriptRoot 'ui_language.ps1')
. (Join-Path $PSScriptRoot 'isu_server_config.ps1')
$isuLanguageArgs = @{ StatePath = (Join-Path $serverDir 'profiles\IsuSurvivor\ui_language.txt') }
if ($PSBoundParameters.ContainsKey('UiLanguage')) { $isuLanguageArgs.UiLanguage = $UiLanguage }
$UiLanguage = Select-IsuUiLanguage @isuLanguageArgs
function Get-IsuLaunchText([string]$English, [string]$German) {
    Get-IsuUiText -English $English -German $German -UiLanguage $UiLanguage
}

Write-Host (Get-IsuLaunchText '=== ISU SURVIVOR - LAUNCH ===' '=== ISU SURVIVOR - SPIELSTART ===') -ForegroundColor Cyan

# 0) Karte wählen. Jede Karte = eigene Mission + eigene Persistenz; auf Sakhal
#    spawnen die NPCs mit Winterkleidung, das Lager liegt an einem Landpunkt.
#    Map-Schluessel -> Mission-Template, Standard-Lagerpunkt (x,z auf Land).
$maps = @{
    "1" = @{ key = "chernarus"; template = "dayzOffline.chernarusplus"; name = "Chernarus"; camp = "4233.7,8512.2" }
    "2" = @{ key = "enoch";     template = "dayzOffline.enoch";         name = "Livonia (DLC)"; camp = "7900,6700" }
    "3" = @{ key = "sakhal";    template = "dayzOffline.sakhal";        name = "Sakhal (DLC, Winter)"; camp = "7680,7800" }
    "4" = @{ key = "nasdara";   template = "dayzOffline.nasdara";       name = "Nasdara (Badlands DLC)"; camp = "8528,8669" }
}
$lastMap = ""
if (Test-Path $activeMapFile) { $lastMap = (Get-Content $activeMapFile -TotalCount 1).Trim() }

Write-Host (Get-IsuLaunchText '[0/4] Choose a map:' '[0/4] Karte wählen:') -ForegroundColor Cyan
Write-Host (Get-IsuLaunchText '      1) Chernarus            (base game)' '      1) Chernarus            (Basisspiel)')
Write-Host (Get-IsuLaunchText '      2) Livonia             (requires Livonia DLC on Steam)' '      2) Livonia             (braucht Livonia-DLC im Steam-Konto)')
Write-Host (Get-IsuLaunchText '      3) Sakhal / Winter     (requires Frostline DLC on Steam)' '      3) Sakhal / Winter     (braucht Frostline-DLC im Steam-Konto)')
Write-Host (Get-IsuLaunchText '      4) Nasdara / Desert    (requires Badlands DLC on Steam)' '      4) Nasdara / Wüste     (braucht Badlands-DLC im Steam-Konto)')
$mapAns = Read-Host (Get-IsuLaunchText '      Number (Enter = previous/Chernarus)' '      Nummer (Enter = letzte/Chernarus)')
$sel = $maps[$mapAns]
if (-not $sel) {
    if ($lastMap) { $sel = ($maps.Values | Where-Object { $_.key -eq $lastMap } | Select-Object -First 1) }
    if (-not $sel) { $sel = $maps["1"] }
}
Write-Host ((Get-IsuLaunchText '      Map: {0}' '      Karte: {0}') -f $sel.name) -ForegroundColor Green

# Claude-Login VOR dem Serverstart prüfen (16.10.: abgelaufener OAuth-Login
# kam sonst erst im Spiel als NPC-Sprechblase an). Rein lokal, kein Modellaufruf;
# bei Bedarf startet preflight --fix direkt 'claude auth login'.
Write-Host (Get-IsuLaunchText '      Checking Claude login...' '      Prüfe Claude-Login...')
python (Join-Path $repo "daemon\preflight.py") --login --fix
if ($LASTEXITCODE -ne 0) {
    Write-Host (Get-IsuLaunchText "      WARNING: Claude login missing/expired - plan-model NPCs stay silent. Fix: new terminal -> 'claude auth login'." "      WARNUNG: Claude-Login fehlt/abgelaufen - NPCs mit Plan-Modell bleiben stumm. Abhilfe: neues Terminal -> 'claude auth login'.") -ForegroundColor Yellow
}

# Die tatsächliche Server-Config entscheidet über den Kartenwechsel.
# Bei derselben Karte hält der laufende Server die Datei zum Schreiben gesperrt.
if (-not (Test-Path -LiteralPath $cfgFile -PathType Leaf)) {
    Write-Host (Get-IsuLaunchText 'ERROR: serverDZ-isu.cfg missing - run tools\install_mods_to_server.ps1 first.' 'FEHLER: serverDZ-isu.cfg fehlt - tools\install_mods_to_server.ps1 zuerst laufen lassen.') -ForegroundColor Red
    exit 1
}
try {
    $mapChange = (Get-IsuMissionTemplate -CfgPath $cfgFile) -ne $sel.template
    $running = [bool](Get-IsuServerProcess -ServerDir $serverDir)
    if ($mapChange) {
        if ($running) {
            Write-Host (Get-IsuLaunchText '[1/4] Saving and stopping the server for the map change...' '[1/4] Kartenwechsel – Server speichert und fährt herunter ...')
            powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'stop_server.ps1') -ServerDir $serverDir | Out-Null
            if ($LASTEXITCODE -ne 0 -or (Get-IsuServerProcess -ServerDir $serverDir)) {
                throw (Get-IsuLaunchText 'Server shutdown incomplete. Map unchanged.' 'Server noch nicht beendet. Karte bleibt unverändert.')
            }
            $running = $false
        }
        Set-IsuMissionTemplate -CfgPath $cfgFile -Template $sel.template
    }
} catch {
    Write-Host ((Get-IsuLaunchText 'Launch cancelled. Check serverDZ-isu.cfg and the server process. {0}' 'Start abgebrochen. Bitte serverDZ-isu.cfg und Serverprozess prüfen. {0}') -f $_.Exception.Message) -ForegroundColor Red
    exit 1
}
Write-Host ((Get-IsuLaunchText '      Mission template confirmed: {0}' '      Mission bestätigt: {0}') -f $sel.template) -ForegroundColor Green

# Eine alte Passwortvorgabe nur vor einem tatsächlichen Serverstart ersetzen.
if (-not $running) {
    $pwMig = Update-IsuLegacyAdminPassword -CfgPath $cfgFile
    if ($pwMig.Changed) {
        Write-Host ((Get-IsuLaunchText 'A new admin password was saved in serverDZ-isu.cfg. Backup: {0}' 'Neues Admin-Passwort in serverDZ-isu.cfg gespeichert. Sicherung: {0}') -f (Split-Path $pwMig.Backup -Leaf)) -ForegroundColor Yellow
    } elseif ($pwMig.Error) {
        Write-Host ((Get-IsuLaunchText 'Note: could not check the admin password ({0}).' 'Hinweis: Admin-Passwort konnte nicht geprüft werden ({0}).') -f $pwMig.Error) -ForegroundColor Yellow
    }
}

# Map-Wahl fuer den Supervisor (Winter-Loadouts + Spawn-Koordinaten)
New-Item -ItemType Directory -Force (Split-Path $activeMapFile) | Out-Null
Set-Content -Path $activeMapFile -Value $sel.key -Encoding ASCII
# Lagerpunkt der Karte vorgeben, damit das Zelt auf Land spawnt (nur bei
# Map-Wechsel ueberschreiben, sonst die im Spiel gesetzte Position behalten)
if ($mapChange -or ($sel.key -ne $lastMap) -or -not (Test-Path $campFile)) {
    New-Item -ItemType Directory -Force (Split-Path $campFile) | Out-Null
    $xz = $sel.camp.Split(",")
    Set-Content -Path $campFile -Value @($xz[0], $xz[1]) -Encoding ASCII
}

# Admin-Whitelist für das Arena-Menü (Taste Einfg): fehlt admins.txt und lässt sich die
# Steam-ID des Hosts sauber ermitteln, wird sie eingetragen. Ohne die Datei bleibt das Menü
# für alle offen (Solo-Setup), mit der Datei darf nur noch ein Eingetragener es bedienen.
function Get-IsuHostSteamId {
    # 1) Steam läuft und ist eingeloggt: ActiveUser ist die 32-Bit-Konto-ID, SteamID64 = Basis + ID
    try {
        $active = [uint32](Get-ItemProperty 'HKCU:\Software\Valve\Steam\ActiveProcess' -ErrorAction Stop).ActiveUser
        if ($active -ne 0) { return [string]([int64]76561197960265728 + [int64]$active) }
    } catch { }
    # 2) Steam läuft nicht: nur wenn in loginusers.vdf genau EIN Konto steht
    try {
        $steamPath = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction Stop).SteamPath
        $vdf = Join-Path $steamPath 'config\loginusers.vdf'
        if (Test-Path $vdf) {
            $found = @([regex]::Matches((Get-Content $vdf -Raw), '"(7656119\d{10})"\s*\{') | ForEach-Object { $_.Groups[1].Value })
            if ($found.Count -eq 1) { return $found[0] }
        }
    } catch { }
    return $null
}
$adminsFile = Join-Path $serverDir "profiles\IsuSurvivor\admins.txt"
if (-not (Test-Path $adminsFile)) {
    $hostSteamId = Get-IsuHostSteamId
    if ($hostSteamId) {
        New-Item -ItemType Directory -Force (Split-Path $adminsFile) | Out-Null
        $adminLines = @(
            '# ISU Survivor: Admin-Liste. Eine Steam64-ID pro Zeile, alles ab # ist Kommentar.',
            '# Nur diese Spieler dürfen im Arena-Menü (Einfg) KI-Gehirne starten und stoppen und das Lager verlegen.',
            '# Die Datei wird alle paar Sekunden neu gelesen, ein Serverneustart ist nicht nötig.',
            '# Fehlt die Datei ganz, ist das Menü für alle offen (Solo-Setup).',
            '# Das Befehlsrad ist standardmäßig für alle offen. Nur für Admins: Zeile  npc_commands = admins',
            '',
            "$hostSteamId   # Host"
        )
        [System.IO.File]::WriteAllLines($adminsFile, $adminLines, (New-Object System.Text.UTF8Encoding($false)))
        Write-Host ((Get-IsuLaunchText 'Admin list: admins.txt created with your Steam ID ({0}). Only listed players may use the arena menu, add more IDs line by line.' 'Admin-Liste: admins.txt mit deiner Steam-ID ({0}) angelegt. Nur eingetragene Spieler dürfen das Arena-Menü bedienen, weitere IDs zeilenweise ergänzen.') -f $hostSteamId) -ForegroundColor Green
    } else {
        Write-Host (Get-IsuLaunchText 'Note: Steam ID not detected (Steam not running or several accounts) - no admins.txt written, the arena menu stays open for everyone (solo setup).' 'Hinweis: Steam-ID nicht ermittelt (Steam läuft nicht oder mehrere Konten) - keine admins.txt angelegt, das Arena-Menü bleibt für alle offen (Solo-Setup).') -ForegroundColor Yellow
    }
}

# Server starten, falls nicht (mehr) laufend
if ($running) {
    Write-Host (Get-IsuLaunchText '[1/4] Server already running (same map).' '[1/4] Server läuft schon (gleiche Karte).')
} else {
    Write-Host (Get-IsuLaunchText '[1/4] Starting server...' '[1/4] Starte Server...')
    powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "start_server.ps1") -ServerDir $serverDir -UiLanguage $UiLanguage | Out-Null
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

# 2) Auf die Bridge warten
Write-Host (Get-IsuLaunchText '[2/4] Waiting for bridge (first start may take 2-4 minutes)...' '[2/4] Warte auf Bridge (erster Start kann 2-4 Minuten dauern)...')
$deadline = (Get-Date).AddSeconds(420)
$alive = $false
while ((Get-Date) -lt $deadline) {
    if (Test-Path $state) {
        $age = ((Get-Date) - (Get-Item $state).LastWriteTime).TotalSeconds
        if ($age -lt 3) { $alive = $true; break }
    }
    Start-Sleep -Seconds 5
}
if (-not $alive) {
    Write-Host (Get-IsuLaunchText "ERROR: Bridge inactive. Check RPT: $serverDir\profiles\*.RPT" "FEHLER: Bridge nicht aktiv. RPT prüfen: $serverDir\profiles\*.RPT") -ForegroundColor Red
    exit 1
}
Write-Host (Get-IsuLaunchText '      Bridge is active.' '      Bridge lebt.')

# Gegenpruefung: hat der Server wirklich die gewaehlte Karte geladen?
$rpt = Get-ChildItem (Join-Path $serverDir "profiles") -Filter *.RPT -ErrorAction SilentlyContinue |
       Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($rpt -and (Select-String -Path $rpt.FullName -Pattern $sel.template -SimpleMatch -Quiet)) {
    Write-Host ((Get-IsuLaunchText '      Map load confirmed: {0}' '      Karte bestätigt geladen: {0}') -f $sel.name) -ForegroundColor Green
} elseif ($rpt) {
    Write-Host ((Get-IsuLaunchText "WARNING: RPT does not show '{0}'. Another server may still be running a different map. Use tools\stop_server.ps1 and restart." "WARNUNG: RPT zeigt nicht '{0}'. Evtl. läuft noch ein alter Server auf einer anderen Karte - mit tools\stop_server.ps1 stoppen und neu starten.") -f $sel.template) -ForegroundColor Yellow
}

# Umgebungs-Hinweise
if (-not $env:DISCORD_BOT_TOKEN) {
    Write-Host (Get-IsuLaunchText '      Note: DISCORD_BOT_TOKEN missing -> Discord radio stays OFF.' '      Hinweis: DISCORD_BOT_TOKEN fehlt -> Discord-Funk bleibt AUS.') -ForegroundColor Yellow
}
if (-not $env:ELEVENLABS_API_KEY) {
    Write-Host (Get-IsuLaunchText '      Note: ELEVENLABS_API_KEY missing -> no TTS/microphone.' '      Hinweis: ELEVENLABS_API_KEY fehlt -> kein TTS/Mikro.') -ForegroundColor Yellow
}
# Mikrofon wählen - IMMER anbieten, damit man bei Stille oder einem nicht
# erkannten/falschen Gerät jederzeit neu wählen kann (nicht nur beim ersten
# Mal). Erststart: Default JA. Spaeter: Default NEIN (Enter ueberspringt).
if ($env:ELEVENLABS_API_KEY) {
    $micCfg = Join-Path $repo "arena\mic.json"
    if (Test-Path $micCfg) {
        $micAns = Read-Host (Get-IsuLaunchText '      Select/check microphone again? (y/N) - if silent or using the wrong device' '      Mikrofon neu wählen/prüfen? (j/N) - bei Stille oder falschem Gerät')
        $doMic = ($micAns -match '^[jJyY]')
    } else {
        $micAns = Read-Host (Get-IsuLaunchText '      Microphone not configured yet - select now? (Y/n)' '      Mikrofon noch nicht eingerichtet - jetzt wählen? (J/n)')
        $doMic = (-not $micAns -or $micAns -match '^[jJyY]')
    }
    if ($doMic) {
        python (Join-Path $repo "daemon\mic_select.py")
    }
}

# 3) Arena-Supervisor starten (falls nicht schon einer läuft)
$sup = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match "arena_supervisor\.py" }
if ($sup) {
    Write-Host (Get-IsuLaunchText '[3/4] Supervisor already running.' '[3/4] Supervisor läuft schon.')
} else {
    Write-Host (Get-IsuLaunchText '[3/4] Starting arena supervisor in the background...' '[3/4] Starte Arena-Supervisor im Hintergrund...')
    Start-Process powershell -ArgumentList @("-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "start_supervisor.ps1")) -WindowStyle Hidden
}

# 4) Spiel-Client starten (mit allen Mods inkl. @IsuVoice) - OHNE
#    Auto-Connect: selbst joinen ist stabiler (Auto-Connect kickte, wenn
#    der Server noch nicht ganz bereit war)
$client = Get-Process -Name "DayZ_x64" -ErrorAction SilentlyContinue
if ($client) {
    Write-Host (Get-IsuLaunchText '[4/4] Client already running.' '[4/4] Client läuft schon.')
} else {
    Write-Host (Get-IsuLaunchText '[4/4] Starting game client with BattlEye (DayZ_BE.exe, no auto-connect)...' '[4/4] Starte Spiel-Client mit BattlEye (DayZ_BE.exe, ohne Auto-Connect)...')
    powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "start_client.ps1") -NoConnect
}

Write-Host ""
Write-Host (Get-IsuLaunchText 'READY. Next steps:' 'FERTIG. So geht es weiter:') -ForegroundColor Green
Write-Host (Get-IsuLaunchText '  1. Join through the in-game server browser (LAN/Community: 127.0.0.1:2302)' '  1. Im Spiel über den Server-Browser joinen (LAN/Community: 127.0.0.1:2302)') -ForegroundColor Green
Write-Host (Get-IsuLaunchText '  2. Insert -> Arena menu (survivors, models, mode, camp, start/stop)' '  2. Einfg  -> Arena-Menü (Überlebende, Modelle, Modus, Lager, Start/Stop)') -ForegroundColor Green
