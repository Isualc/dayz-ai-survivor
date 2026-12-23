# Packs mod\<ModName> into build\@<ModName>\addons\<ModName>.pbo, signs it and
# deploys it to the DayZ server directory. ASCII only (PowerShell 5.1 safe).
#
# Signing (needed by servers with verifySignatures = 2, i.e. every public server):
#   * Private key: -PrivateKey, else env ISU_SIGN_KEY, else the single *.biprivatekey in
#     %USERPROFILE%\.isu-signing (create it once with tools\create_sign_key.ps1).
#   * The private key stays OUTSIDE the project. A key inside the project folder is refused.
#   * The matching public key (<name>.bikey) must lie next to the private key. It is copied
#     to build\@<ModName>\keys; tools\install_mods_to_server.ps1 puts it into <Server>\keys.
#   * No key found: the PBO is packed UNSIGNED (fine for the local dev server with
#     verifySignatures = 0). -NoSign forces that, -RequireSign turns a missing key into an error.
#
# If the AddonBuilder CLI flags ever change, use the GUI fallback documented
# in README.md (section "Mod packen"). A PBO packed that way is unsigned.

param(
    [string]$DayZToolsDir = $(if ($env:DAYZ_TOOLS_DIR) { $env:DAYZ_TOOLS_DIR } else { "C:\Program Files (x86)\Steam\steamapps\common\DayZ Tools" }),
    [string]$ServerDir   = $(if ($env:DAYZ_SERVER_DIR) { $env:DAYZ_SERVER_DIR } else { "C:\Program Files (x86)\Steam\steamapps\common\DayZServer" }),
    [string]$ProjectDir  = (Split-Path $PSScriptRoot -Parent),
    [string]$ModName     = "IsuSurvivor",   # oder IsuVoice
    [string]$PrivateKey  = "",              # path to <authority>.biprivatekey (kept outside the repo)
    [switch]$NoSign,
    [switch]$RequireSign
)

function Test-IsInside([string]$path, [string]$root) {
    $p = [System.IO.Path]::GetFullPath($path).TrimEnd('\') + '\'
    $r = [System.IO.Path]::GetFullPath($root).TrimEnd('\') + '\'
    return $p.StartsWith($r, [System.StringComparison]::OrdinalIgnoreCase)
}

$src = Join-Path $ProjectDir "mod\$ModName"
$out = Join-Path $ProjectDir "build\@$ModName\addons"
$keysOut = Join-Path $ProjectDir "build\@$ModName\keys"
$include = Join-Path $PSScriptRoot "packing_include.txt"

if (-not (Test-Path $src)) { Write-Error "Mod source not found: $src"; exit 1 }

$ab = Join-Path $DayZToolsDir "Bin\AddonBuilder\AddonBuilder.exe"
if (-not (Test-Path $ab)) {
    Write-Error "AddonBuilder.exe not found at $ab - is DayZ Tools installed via Steam?"
    exit 1
}

# --- Signing key ------------------------------------------------------------
$signKey = ""
$pubKey = ""
if (-not $NoSign) {
    $candidate = $PrivateKey
    if (-not $candidate -and $env:ISU_SIGN_KEY) { $candidate = $env:ISU_SIGN_KEY }
    if (-not $candidate) {
        $keyHome = Join-Path $env:USERPROFILE ".isu-signing"
        if (Test-Path $keyHome) {
            $found = @(Get-ChildItem $keyHome -Filter "*.biprivatekey" -File -ErrorAction SilentlyContinue)
            if ($found.Count -eq 1) { $candidate = $found[0].FullName }
            elseif ($found.Count -gt 1) { Write-Warning "Several private keys in $keyHome - pick one with -PrivateKey." }
        }
    }
    if ($candidate) {
        if (-not (Test-Path $candidate)) { Write-Error "Private key not found: $candidate"; exit 1 }
        $candidate = (Resolve-Path $candidate).Path
        if (Test-IsInside $candidate $ProjectDir) {
            Write-Error "Refusing a private key inside the project folder ($candidate). Move it out (see tools\create_sign_key.ps1)."
            exit 1
        }
        $pubKey = [System.IO.Path]::ChangeExtension($candidate, ".bikey")
        if (-not (Test-Path $pubKey)) { Write-Error "Public key not found next to the private key: $pubKey"; exit 1 }
        $signKey = $candidate
    }
}
if (-not $signKey -and -not $NoSign) {
    if ($RequireSign) {
        Write-Error "No signing key found (-PrivateKey, env ISU_SIGN_KEY or %USERPROFILE%\.isu-signing). Run tools\create_sign_key.ps1 first."
        exit 1
    }
    Write-Warning "No signing key found - packing UNSIGNED. A server with verifySignatures = 2 kicks clients that load this mod."
}

# --- Pack (and sign) ----------------------------------------------------------
New-Item -ItemType Directory -Force $out | Out-Null
# Neither an old PBO nor a signature of an older build or key may survive a re-pack:
# AddonBuilder can fail with exit code 0, and a leftover PBO would then be deployed as "fresh".
Get-ChildItem $out -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -eq ".pbo" -or $_.Extension -eq ".bisign" } | Remove-Item -Force

$abArgs = @($src, $out, "-clear", "-packonly", "-include=$include", "-prefix=$ModName")
if ($signKey) { $abArgs += "-sign=$signKey" }

Write-Host "Packing $src -> $out"
& $ab @abArgs
if ($LASTEXITCODE -ne 0) {
    Write-Error "AddonBuilder failed with exit code $LASTEXITCODE. Use the GUI fallback (README, 'Mod packen')."
    exit 1
}

$pbo = Get-ChildItem $out -Filter "*.pbo" | Select-Object -First 1
if ($null -eq $pbo) {
    Write-Error "No PBO produced - check AddonBuilder output above."
    exit 1
}

# --- Verify the signature, publish the public key --------------------------------
if ($signKey) {
    $bisigns = @(Get-ChildItem $out -Filter "*.bisign")
    if ($bisigns.Count -lt 1) {
        Write-Error "AddonBuilder produced no .bisign - signing failed."
        exit 1
    }
    New-Item -ItemType Directory -Force $keysOut | Out-Null
    Get-ChildItem $keysOut -Filter "*.bikey" -ErrorAction SilentlyContinue | Remove-Item -Force
    Copy-Item $pubKey $keysOut -Force

    $dsCheck = Join-Path $DayZToolsDir "Bin\DsUtils\DSCheckSignatures.exe"
    if (Test-Path $dsCheck) {
        # DSCheckSignatures always exits 0, so the text is the verdict.
        $res = (& $dsCheck $out $keysOut | Out-String)
        $okCount = ([regex]::Matches($res, 'is OK')).Count
        if ($okCount -ne $bisigns.Count) {
            Write-Error "Signature check failed:`n$res"
            exit 1
        }
        Write-Host "Signature check OK: $($bisigns[0].Name)"
    } else {
        Write-Warning "DSCheckSignatures.exe not found - signature not verified."
    }
}

# --- Deploy to the server directory --------------------------------------------
$dstAddons = Join-Path $ServerDir "@$ModName\addons"
New-Item -ItemType Directory -Force $dstAddons | Out-Null
try {
    Copy-Item (Join-Path $out "*.pbo") $dstAddons -Force -ErrorAction Stop
} catch {
    Write-Error "Deploy failed (server still running and locking the PBO?): $_"
    Write-Host "Stop the server first, then re-run this script or copy manually from $out"
    exit 1
}
# The PBO was just replaced, so any signature next to it belongs to an older build.
Get-ChildItem $dstAddons -Filter "*.bisign" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $out "*.bisign") $dstAddons -Force -ErrorAction SilentlyContinue

Write-Host "OK: deployed $($pbo.Name) to $dstAddons"
if ($signKey) {
    Write-Host "Public key: $keysOut"
    Write-Host "Servers with verifySignatures = 2 need that .bikey in their keys folder (tools\install_mods_to_server.ps1 copies it)."
}
Write-Host "Restart the server to load the new build."
