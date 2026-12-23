# Shared helpers for the server config (serverDZ-isu.cfg): random admin password and the
# migration of the old public default. Dot-source this file; it starts no processes.
# ASCII only (PowerShell 5.1 safe).

# Admin passwords that were ever shipped in the public repo. A server that still uses one of
# them is open to everybody who read the repo, so the next install or start replaces it.
$script:IsuLegacyAdminPasswords = @('isu2026')

# Only the ISU instance in this installation owns the launcher's config.
function Get-IsuServerProcess {
    param([Parameter(Mandatory = $true)][string]$ServerDir)
    $exe = Join-Path $ServerDir 'DayZServer_x64.exe'
    $cfg = [regex]::Escape((Join-Path $ServerDir 'serverDZ-isu.cfg'))
    $arg = '(?:^|\s)"?-config="?(?:serverDZ-isu\.cfg|' + $cfg + ')"?(?=\s|$)'
    Get-CimInstance Win32_Process -Filter "Name='DayZServer_x64.exe'" -ErrorAction Stop |
        Where-Object { $_.ExecutablePath -eq $exe -and $_.CommandLine -match $arg }
}

function Get-IsuMissionTemplate {
    param([Parameter(Mandatory = $true)][string]$CfgPath)
    $template = Get-IsuCfgValue -Text ([IO.File]::ReadAllText($CfgPath)) -Key 'template'
    if (-not $template) { throw 'Missing mission template in serverDZ-isu.cfg' }
    return $template
}

# DayZ permits reading its active config but holds a write lock until shutdown.
function Set-IsuMissionTemplate {
    param(
        [Parameter(Mandatory = $true)][string]$CfgPath,
        [Parameter(Mandatory = $true)][string]$Template
    )
    $text = [IO.File]::ReadAllText($CfgPath)
    $current = Get-IsuCfgValue -Text $text -Key 'template'
    if (-not $current) { throw 'Missing mission template in serverDZ-isu.cfg' }
    if ($current -eq $Template) { return }
    $updated = Set-IsuCfgValue -Text $text -Key 'template' -Value $Template
    [IO.File]::WriteAllText($CfgPath, $updated, (New-Object System.Text.UTF8Encoding($false)))
    if ((Get-IsuMissionTemplate -CfgPath $CfgPath) -ne $Template) {
        throw 'Mission template verification failed in serverDZ-isu.cfg'
    }
}

function New-IsuAdminPassword {
    param([int]$Length = 20)
    # No look-alike characters (0 O o 1 l I) and nothing the cfg parser could trip over
    # (quotes, semicolon, backslash, dollar).
    $alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789'
    $limit = 256 - (256 % $alphabet.Length)   # rejection sampling: no modulo bias
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $chars = New-Object System.Collections.Generic.List[char]
        $buf = New-Object byte[] 64
        while ($chars.Count -lt $Length) {
            $rng.GetBytes($buf)
            foreach ($b in $buf) {
                if ($b -lt $limit -and $chars.Count -lt $Length) { $chars.Add($alphabet[$b % $alphabet.Length]) }
            }
        }
        return (-join $chars)
    } finally {
        $rng.Dispose()
    }
}

function Get-IsuCfgValue {
    param([Parameter(Mandatory = $true)][string]$Text, [Parameter(Mandatory = $true)][string]$Key)
    $m = [regex]::Match($Text, '(?m)^[ \t]*' + [regex]::Escape($Key) + '[ \t]*=[ \t]*"([^"]*)"[ \t]*;')
    if ($m.Success) { return $m.Groups[1].Value }
    return $null
}

function Set-IsuCfgValue {
    param(
        [Parameter(Mandatory = $true)][string]$Text,
        [Parameter(Mandatory = $true)][string]$Key,
        [Parameter(Mandatory = $true)][string]$Value
    )
    $pattern = '(?m)^([ \t]*' + [regex]::Escape($Key) + '[ \t]*=[ \t]*)"[^"]*"([ \t]*;)'
    if ([regex]::IsMatch($Text, $pattern)) {
        $safe = $Value.Replace('$', '$$')
        return [regex]::Replace($Text, $pattern, ('${1}"' + $safe + '"${2}'))
    }
    return $Text.TrimEnd() + "`n" + $Key + ' = "' + $Value + '";' + "`n"
}

# Writes a (random) admin password into the cfg and returns it. UTF-8 without BOM, line endings
# of the file stay as they are.
function Set-IsuAdminPassword {
    param([Parameter(Mandatory = $true)][string]$CfgPath, [string]$Password)
    if (-not $Password) { $Password = New-IsuAdminPassword }
    $text = [System.IO.File]::ReadAllText($CfgPath)
    $text = Set-IsuCfgValue -Text $text -Key 'passwordAdmin' -Value $Password
    [System.IO.File]::WriteAllText($CfgPath, $text, (New-Object System.Text.UTF8Encoding($false)))
    return $Password
}

# If the cfg still carries a legacy public admin password: keep the old file as .bak-<time> and
# replace the value by a random one. Returns Changed / Password / Backup / Error. Never throws,
# so a locked file (running server) only produces an Error text for the caller to show.
function Update-IsuLegacyAdminPassword {
    param([Parameter(Mandatory = $true)][string]$CfgPath)
    $result = [pscustomobject]@{ Changed = $false; Password = ''; Backup = ''; Error = '' }
    if (-not (Test-Path -LiteralPath $CfgPath)) { return $result }
    try {
        $text = [System.IO.File]::ReadAllText($CfgPath)
        $current = Get-IsuCfgValue -Text $text -Key 'passwordAdmin'
        if ($null -ne $current -and ($script:IsuLegacyAdminPasswords -contains $current)) {
            $backup = $CfgPath + '.bak-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
            Copy-Item -LiteralPath $CfgPath -Destination $backup -Force
            $result.Password = Set-IsuAdminPassword -CfgPath $CfgPath
            $result.Backup = $backup
            $result.Changed = $true
        }
    } catch {
        $result.Error = $_.Exception.Message
    }
    return $result
}
