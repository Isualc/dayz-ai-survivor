# Request a normal server shutdown. A process exit alone does not confirm
# that DayZ finished shutting down. Never force-kill the server.

param(
    [string]$ServerDir = $(if ($env:DAYZ_SERVER_DIR) { $env:DAYZ_SERVER_DIR } else { "C:\Program Files (x86)\Steam\steamapps\common\DayZServer" })
)

. (Join-Path $PSScriptRoot 'isu_server_config.ps1')
$proc = Get-IsuServerProcess -ServerDir $ServerDir
if (-not $proc) {
    Write-Host "Kein ISU-Server in dieser Installation aktiv."
    exit 0
}

# Match this run, not the previous session or another server sharing profiles.
if (@($proc).Count -ne 1) { throw 'Mehrere ISU-Instanzen gefunden. Kein Stopp gesendet.' }
$started = $proc.CreationDate
$rpt = Get-ChildItem -LiteralPath (Join-Path $ServerDir 'profiles') -Filter 'DayZServer*.RPT' |
    Where-Object { $_.CreationTime -ge $started.AddSeconds(-2) -and
        ((Get-Content -LiteralPath $_.FullName -TotalCount 4) -match 'config=.*serverDZ-isu\.cfg') } |
    Sort-Object CreationTime -Descending | Select-Object -First 1

Write-Host 'Fordere geordneten Serverstopp an ...'
taskkill.exe /PID $proc.ProcessId | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Server nahm die Stoppanforderung nicht an.' }
$deadline = (Get-Date).AddSeconds(90)
while (Get-IsuServerProcess -ServerDir $ServerDir) {
    if ((Get-Date) -ge $deadline) { throw 'Server reagiert nicht. Kein erzwungener Stopp.' }
    Start-Sleep -Seconds 1
}
if (!$rpt) { throw 'Kein passendes Serverprotokoll. Speichern nicht bestaetigt.' }
for ($attempt = 0; $attempt -lt 6; $attempt++) {
    $tail = Get-Content -LiteralPath $rpt.FullName -Tail 100
    if ($tail -match 'Exception code:|Minidump has been generated|Fault address:') {
        throw "Serverabsturz beim Beenden. Spielstand pruefen. Protokoll: $($rpt.FullName)"
    }
    if ($tail -match '--- Termination successfully completed ---') {
        Write-Host 'DayZ hat das ordnungsgemaesse Beenden bestaetigt.' -ForegroundColor Green
        exit 0
    }
    Start-Sleep -Milliseconds 500
}
throw "Serverende nicht bestaetigt. Protokoll: $($rpt.FullName)"
