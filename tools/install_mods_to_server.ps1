# One-time server setup: links workshop mods into the server dir (junctions),
# copies signing keys (workshop mods plus our own isu_survivor.bikey from build\)
# and the dev server config. ASCII only (PowerShell 5.1 safe).
#
# Prerequisite: subscribe the three workshop items with the Steam client first.
# CF and Expansion-Core are already on this machine; Expansion-AI may be missing.

param(
    [string]$ServerDir   = $(if ($env:DAYZ_SERVER_DIR) { $env:DAYZ_SERVER_DIR } else { "C:\Program Files (x86)\Steam\steamapps\common\DayZServer" }),
    [string]$WorkshopDir = $(if ($env:DAYZ_WORKSHOP_DIR) { $env:DAYZ_WORKSHOP_DIR } else { "C:\Program Files (x86)\Steam\steamapps\workshop\content\221100" }),
    [switch]$ResetConfig   # replace an existing serverDZ-isu.cfg by the template (old one kept as .bak-<time>)
)

. (Join-Path $PSScriptRoot 'isu_server_config.ps1')

if (-not (Test-Path $ServerDir)) { Write-Error "Server dir not found: $ServerDir"; exit 1 }

$mods = @(
    @{ Name = "@CF";                        Id = "1559212036" },
    @{ Name = "@DF";                        Id = "2545327648" },  # Dabs Framework
    @{ Name = "@DayZ-Expansion-Bundle";     Id = "2572331007" },  # enthaelt Core+AI+Chat+Market+...
    @{ Name = "@DayZ-Expansion-Licensed";   Id = "2116157322" },
    @{ Name = "@DayZ-Expansion-Animations"; Id = "2793893086" },
    @{ Name = "@VPPAdminTools";             Id = "1828439124" },
    # Nur Junctions, NICHT in -mod laden (im Bundle enthalten; doppelt = Konflikt):
    @{ Name = "@DayZ-Expansion-Core";       Id = "2291785308" },
    @{ Name = "@DayZ-Expansion-AI";         Id = "2792982069" }
)

$missing = 0
foreach ($m in $mods) {
    $src = Join-Path $WorkshopDir $m.Id
    $dst = Join-Path $ServerDir $m.Name

    if (-not (Test-Path $src)) {
        Write-Warning ("{0}: workshop item {1} not found. Subscribe first: steam://url/CommunityFilePage/{1}" -f $m.Name, $m.Id)
        $missing++
        continue
    }

    if (-not (Test-Path $dst)) {
        New-Item -ItemType Junction -Path $dst -Target $src | Out-Null
        Write-Host ("Junction: {0} -> {1}" -f $m.Name, $src)
    } else {
        Write-Host ("Exists:   {0}" -f $m.Name)
    }

    $keysDst = Join-Path $ServerDir "keys"
    if (-not (Test-Path $keysDst)) { New-Item -ItemType Directory -Force $keysDst | Out-Null }
    foreach ($keyDirName in @("keys", "Keys", "key", "Key")) {
        $keysSrc = Join-Path $src $keyDirName
        if (Test-Path $keysSrc) {
            Copy-Item (Join-Path $keysSrc "*.bikey") $keysDst -Force -ErrorAction SilentlyContinue
        }
    }
}

# Own mods: copy the public signing key (.bikey) of the packed builds into the server keys
# folder. A server with verifySignatures = 2 only lets clients in whose @IsuVoice is signed
# with a key from there. build\@<Mod>\keys is created by tools\pack_mod.ps1.
$projectDir = Split-Path $PSScriptRoot -Parent
$ownKeysDst = Join-Path $ServerDir "keys"
$ownKeysCopied = 0
foreach ($own in @("IsuVoice", "IsuSurvivor")) {
    $ownKeys = Join-Path $projectDir "build\@$own\keys"
    if (-not (Test-Path $ownKeys)) { continue }
    New-Item -ItemType Directory -Force $ownKeysDst | Out-Null
    foreach ($k in Get-ChildItem $ownKeys -Filter "*.bikey") {
        Copy-Item $k.FullName $ownKeysDst -Force
        Write-Host ("Key:      {0} (from @{1}) -> {2}" -f $k.Name, $own, $ownKeysDst)
        $ownKeysCopied++
    }
}
if ($ownKeysCopied -eq 0) {
    Write-Warning "No signing key found in build\@IsuVoice\keys / build\@IsuSurvivor\keys. Only needed for servers with verifySignatures = 2: run tools\create_sign_key.ps1 and tools\pack_mod.ps1 (both mods), then this script again."
}

# Dev server config (BattlEye off, signature check off - LOCAL DEVELOPMENT ONLY).
# An existing serverDZ-isu.cfg is KEPT: a host may have hardened it for a public server.
# -ResetConfig replaces it by the template, the old one stays as .bak-<time>.
# The template carries no admin password (the repo is public): every fresh config gets its own
# random one, shown once, stored only in the server folder.
$cfgSrc = Join-Path $PSScriptRoot "serverDZ-isu.cfg"
$cfgDst = Join-Path $ServerDir "serverDZ-isu.cfg"
if ((Test-Path $cfgDst) -and -not $ResetConfig) {
    Write-Host "Config:   existing serverDZ-isu.cfg kept (-ResetConfig replaces it by the template)"
    $mig = Update-IsuLegacyAdminPassword -CfgPath $cfgDst
    if ($mig.Changed) {
        Write-Host "SECURITY: the old public admin password was replaced by a random one." -ForegroundColor Yellow
        Write-Host ("          New admin password (shown only now): {0}" -f $mig.Password) -ForegroundColor Yellow
        Write-Host ("          Stored in {0}, old config kept as {1}" -f $cfgDst, $mig.Backup) -ForegroundColor Yellow
    } elseif ($mig.Error) {
        Write-Warning ("Could not check the admin password: " + $mig.Error)
    }
} else {
    if (Test-Path $cfgDst) {
        $cfgBak = $cfgDst + ".bak-" + (Get-Date -Format "yyyyMMdd-HHmmss")
        Copy-Item $cfgDst $cfgBak -Force
        Write-Host "Config:   old serverDZ-isu.cfg kept as $cfgBak"
    }
    Copy-Item $cfgSrc $cfgDst -Force
    $adminPw = Set-IsuAdminPassword -CfgPath $cfgDst
    Write-Host "Config:   serverDZ-isu.cfg created"
    Write-Host "SECURITY: random admin password for this server (shown only now): $adminPw" -ForegroundColor Yellow
    Write-Host "          Stored in $cfgDst (passwordAdmin). For internet play also set a password there." -ForegroundColor Yellow
}

# Profile dir (state.json/commands.json will live here)
New-Item -ItemType Directory -Force (Join-Path $ServerDir "profiles") | Out-Null

if ($missing -gt 0) {
    Write-Warning "$missing workshop item(s) missing - subscribe in Steam, let it download, then re-run this script."
    exit 1
}
Write-Host "Setup complete. Next: tools\pack_mod.ps1, then tools\start_server.ps1"
