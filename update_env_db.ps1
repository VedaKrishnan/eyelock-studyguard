$ErrorActionPreference = "Stop"

$venvPython = "C:\Users\vedak\.antigravity-ide\pdd eyelock\backend\.venv\Scripts\python.exe"
$pgBin = "C:\Program Files\PostgreSQL\16\bin"
$envDir = "C:\Users\vedak\.antigravity-ide\pdd eyelock\backend"
$envFile = Join-Path $envDir ".env"

if (-not (Test-Path $venvPython)) { throw "Backend Python venv not found: $venvPython" }
if (-not (Test-Path $envFile)) { throw "backend/.env not found: $envFile" }

$preSvc = Get-Service -Name "postgresql-x64-16" -ErrorAction Stop
if ($preSvc.Status -ne "Running") {
    throw "Pre-check failed: PostgreSQL service 'postgresql-x64-16' is '$($preSvc.Status)' (expected 'Running')."
}

function Get-NormalizedDaclSignature {
    param([System.Security.AccessControl.FileSecurity]$Acl)
    $rules = $Acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    $items = @($rules | ForEach-Object {
        "$($_.IdentityReference.Value)|$([int]$_.FileSystemRights)|$($_.AccessControlType)|$($_.IsInherited)|$([int]$_.InheritanceFlags)|$([int]$_.PropagationFlags)"
    } | Sort-Object -Unique)
    return "Protected=$($Acl.AreAccessRulesProtected)::" + ($items -join ";")
}

function New-RestrictedFileWithBytes {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][byte[]]$Bytes,
        [Parameter(Mandatory = $true)][System.Security.AccessControl.FileSecurity]$Acl
    )
    $fsInit = [System.IO.File]::Open($Path, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    $fsInit.Dispose()

    Set-Acl -Path $Path -AclObject $Acl -ErrorAction Stop

    $fsWrite = [System.IO.File]::Open($Path, [System.IO.FileMode]::Truncate, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        if ($Bytes.Length -gt 0) {
            $fsWrite.Write($Bytes, 0, $Bytes.Length)
        }
        $fsWrite.Flush()
    }
    finally {
        $fsWrite.Dispose()
    }
}

$sec = $null
$plain = $null
$encoded = $null
$newUrl = $null
$expectedActiveLine = $null
$envRaw = $null
$envUpdatedText = $null
$verifyRaw = $null
$postRaw = $null
$newAssignBytes = $null
$expectedSuffixBytes = $null
$stagedBytes = $null
$verifyBytes = $null
$preReplaceBytes = $null
$postEnvBytes = $null
$envBytes = $null
$origEnvHashBytes = $null
$envTempFile = $null
$envBackupFile = $null
$envPostVerified = $false
$isolatedPgPass = Join-Path $env:TEMP ("eyelock_no_pgpass_" + [guid]::NewGuid().ToString("N") + ".conf")
$prevPath = $env:PATH
$prevDbUrlEnv = $env:DATABASE_URL
$prevPgPassFile = $env:PGPASSFILE
$prevPgPassword = $env:PGPASSWORD
$prevPgClientEncoding = $env:PGCLIENTENCODING
$prevOutputEncoding = $OutputEncoding

try {
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $env:PGCLIENTENCODING = "UTF8"
    $env:PGPASSFILE = $isolatedPgPass
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    $env:PATH = "$pgBin;$prevPath"

    $sec = Read-Host "Enter your existing PostgreSQL password for user 'postgres'" -AsSecureString
    if ($null -eq $sec -or $sec.Length -eq 0) {
        throw "Password cannot be empty."
    }

    $bstr = [IntPtr]::Zero
    try {
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    }
    finally {
        if ($bstr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    }

    if ([string]::IsNullOrWhiteSpace($plain)) { throw "Password cannot be empty." }
    if ($plain -cmatch '\p{Cc}') { throw "Password cannot contain control characters (including NUL, CR, or LF)." }

    # 1. Verify password against existing PostgreSQL databases before editing backend/.env
    $pyCheck = @'
import json, os, sys
os.environ["PATH"] = r"C:\Program Files\PostgreSQL\16\bin;" + os.environ.get("PATH", "")
import psycopg
pw = json.loads(sys.stdin.buffer.read().decode("utf-8"))
try:
    for db in ("postgres", "eyelock_studyguard"):
        with psycopg.connect(host="localhost", port=5432, user="postgres", password=pw, dbname=db) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_database();")
                if cur.fetchone()[0] != db:
                    raise RuntimeError(f"Database verification mismatch for {db}")
except Exception as exc:
    msg = str(exc).replace(pw, "<REDACTED>") if pw else str(exc)
    print(f"PostgreSQL check error ({type(exc).__name__}): {msg}", file=sys.stderr)
    sys.exit(1)
finally:
    pw = None
'@
    $pyCheckB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($pyCheck))
    $prevEap = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        (ConvertTo-Json -InputObject $plain -Compress) | & $venvPython -c "import base64; exec(base64.b64decode('$pyCheckB64').decode('utf-8'))"
        $pyCheckExit = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevEap
    }
    if ($pyCheckExit -ne 0) {
        throw "PostgreSQL password verification failed against 'postgres' or 'eyelock_studyguard'. backend/.env was not modified."
    }

    # 2. Safely update only DATABASE_URL in backend/.env preserving existing settings, BOM, line endings, and ACL
    $encoded = [uri]::EscapeDataString($plain)
    $plain = $null
    $newUrl = "DATABASE_URL=postgresql+psycopg://postgres:$encoded@localhost:5432/eyelock_studyguard"
    $encoded = $null

    $envTempFile = Join-Path $envDir (".env.tmp." + [guid]::NewGuid().ToString("N"))
    $envBackupFile = Join-Path $envDir (".env.bak." + [guid]::NewGuid().ToString("N"))

    $currentUserSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $adminsSid = New-Object System.Security.Principal.SecurityIdentifier("S-1-5-32-544")
    $systemSid = New-Object System.Security.Principal.SecurityIdentifier("S-1-5-18")

    $restrictiveAcl = New-Object System.Security.AccessControl.FileSecurity
    $restrictiveAcl.SetAccessRuleProtection($true, $false)
    $restrictiveAcl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($currentUserSid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)))
    $restrictiveAcl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($adminsSid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)))
    $restrictiveAcl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($systemSid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)))
    $restrictiveSig = Get-NormalizedDaclSignature -Acl $restrictiveAcl

    $origAcl = Get-Acl -Path $envFile -ErrorAction Stop
    $origNormSig = Get-NormalizedDaclSignature -Acl $origAcl
    $origRules = $origAcl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])

    $denyRules = @($origRules | Where-Object { $_.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Deny })
    if ($denyRules.Count -gt 0) {
        throw "Aborted: backend/.env contains $($denyRules.Count) explicit Deny ACE(s)."
    }

    $allowedSidValues = @($currentUserSid.Value, $adminsSid.Value, $systemSid.Value)
    $permissiveRules = @($origRules | Where-Object {
        $_.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Allow -and
        ($allowedSidValues -notcontains $_.IdentityReference.Value)
    })

    $tightenAcl = $permissiveRules.Count -gt 0
    if ($tightenAcl) {
        Write-Warning "Original backend/.env ACL allowed unintended principal(s); replacement will enforce restrictive ACL."
        $expectedAclSig = $restrictiveSig
        $expectedProtected = $true
    }
    else {
        $expectedAclSig = $origNormSig
        $expectedProtected = $origAcl.AreAccessRulesProtected
    }

    $envBytes = [System.IO.File]::ReadAllBytes($envFile)
    $sha256 = [System.Security.Cryptography.SHA256]::Create()
    try {
        $origEnvHashBytes = $sha256.ComputeHash($envBytes)
        $origEnvHash = [BitConverter]::ToString($origEnvHashBytes).Replace("-", "")
    }
    finally {
        $sha256.Dispose()
        if ($origEnvHashBytes) { [Array]::Clear($origEnvHashBytes, 0, $origEnvHashBytes.Length); $origEnvHashBytes = $null }
    }

    $envHasBom = ($envBytes.Length -ge 3 -and $envBytes[0] -eq 0xEF -and $envBytes[1] -eq 0xBB -and $envBytes[2] -eq 0xBF)
    $bomLen = if ($envHasBom) { 3 } else { 0 }
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false, $true)
    $envEncoding = [System.Text.UTF8Encoding]::new($envHasBom, $true)

    $envRaw = $envEncoding.GetString($envBytes)
    if ($envHasBom -and $envRaw.Length -gt 0 -and $envRaw[0] -eq [char]0xFEFF) {
        $envRaw = $envRaw.Substring(1)
    }

    $lineTokens = @([regex]::Matches($envRaw, '([^\r\n]*)(\r\n|\n|\r|$)') | Where-Object { $_.Length -gt 0 })
    $activeDbUrlMatches = @($lineTokens | Where-Object { $_.Groups[1].Value -match '^\s*DATABASE_URL\s*=' })

    if ($activeDbUrlMatches.Count -gt 1) {
        throw "Found $($activeDbUrlMatches.Count) active DATABASE_URL entries in $envFile; please deduplicate manually."
    }
    elseif ($activeDbUrlMatches.Count -eq 1) {
        $targetGroup = $activeDbUrlMatches[0].Groups[1]
        $leadWs = ([regex]::Match($targetGroup.Value, '^(\s*)')).Groups[1].Value
        $expectedActiveLine = $leadWs + $newUrl
        $envUpdatedText = $envRaw.Substring(0, $targetGroup.Index) + $expectedActiveLine + $envRaw.Substring($targetGroup.Index + $targetGroup.Length)
        $isReplacement = $true

        $prefixByteCount = $bomLen + $utf8NoBom.GetByteCount($envRaw.Substring(0, $targetGroup.Index))
        $oldAssignByteCount = $utf8NoBom.GetByteCount($targetGroup.Value)
        $suffixStartByte = $prefixByteCount + $oldAssignByteCount
        $newAssignBytes = $utf8NoBom.GetBytes($expectedActiveLine)
    }
    else {
        $nonEmptyTerminators = @($lineTokens | ForEach-Object { $_.Groups[2].Value } | Where-Object { $_ -ne "" })
        $defaultNewline = if ($nonEmptyTerminators.Count -gt 0) { $nonEmptyTerminators[$nonEmptyTerminators.Count - 1] } else { [Environment]::NewLine }
        $expectedActiveLine = $newUrl
        $isReplacement = $false

        if ($envRaw.Length -eq 0) {
            $appendText = $expectedActiveLine + $defaultNewline
        }
        elseif ($lineTokens[$lineTokens.Count - 1].Groups[2].Value -ne "") {
            $appendText = $expectedActiveLine + $lineTokens[$lineTokens.Count - 1].Groups[2].Value
        }
        else {
            $appendText = $defaultNewline + $expectedActiveLine
        }
        $envUpdatedText = $envRaw + $appendText
        $expectedSuffixBytes = $utf8NoBom.GetBytes($appendText)
        $appendText = $null
    }
    $newUrl = $null

    $stagedPayloadBytes = $utf8NoBom.GetBytes($envUpdatedText)
    $envUpdatedText = $null
    if ($envHasBom) {
        $stagedBytes = New-Object byte[] (3 + $stagedPayloadBytes.Length)
        $stagedBytes[0] = 0xEF; $stagedBytes[1] = 0xBB; $stagedBytes[2] = 0xBF
        [Array]::Copy($stagedPayloadBytes, 0, $stagedBytes, 3, $stagedPayloadBytes.Length)
        [Array]::Clear($stagedPayloadBytes, 0, $stagedPayloadBytes.Length)
    }
    else {
        $stagedBytes = $stagedPayloadBytes
    }
    $stagedPayloadBytes = $null

    try {
        New-RestrictedFileWithBytes -Path $envTempFile -Bytes $stagedBytes -Acl $restrictiveAcl
    }
    finally {
        if ($stagedBytes) { [Array]::Clear($stagedBytes, 0, $stagedBytes.Length); $stagedBytes = $null }
    }

    $verifyBytes = [System.IO.File]::ReadAllBytes($envTempFile)
    $verifyHasBom = ($verifyBytes.Length -ge 3 -and $verifyBytes[0] -eq 0xEF -and $verifyBytes[1] -eq 0xBB -and $verifyBytes[2] -eq 0xBF)
    if ($verifyHasBom -ne $envHasBom) { throw "Temp file check failed: UTF-8 BOM status mismatch." }

    $verifyEncoding = [System.Text.UTF8Encoding]::new($verifyHasBom, $true)
    $verifyRaw = $verifyEncoding.GetString($verifyBytes)
    if ($verifyHasBom -and $verifyRaw.Length -gt 0 -and $verifyRaw[0] -eq [char]0xFEFF) {
        $verifyRaw = $verifyRaw.Substring(1)
    }
    $verifyDbMatches = @([regex]::Matches($verifyRaw, '([^\r\n]*)(\r\n|\n|\r|$)') | Where-Object { $_.Length -gt 0 -and $_.Groups[1].Value -match '^\s*DATABASE_URL\s*=' })
    if ($verifyDbMatches.Count -ne 1) {
        throw "Temp file check failed: expected 1 active DATABASE_URL entry, found $($verifyDbMatches.Count)."
    }
    $verifyRaw = $null

    if ($isReplacement) {
        $suffixByteCount = $envBytes.Length - $suffixStartByte
        $expectedLen = $prefixByteCount + $newAssignBytes.Length + $suffixByteCount
        if ($verifyBytes.Length -ne $expectedLen) { throw "Temp file check failed: unexpected byte length." }
        for ($i = 0; $i -lt $prefixByteCount; $i++) {
            if ($verifyBytes[$i] -ne $envBytes[$i]) { throw "Temp file check failed: byte mismatch before DATABASE_URL at offset $i." }
        }
        for ($i = 0; $i -lt $newAssignBytes.Length; $i++) {
            if ($verifyBytes[$prefixByteCount + $i] -ne $newAssignBytes[$i]) { throw "Temp file check failed: DATABASE_URL assignment mismatch." }
        }
        $verifySuffixStart = $prefixByteCount + $newAssignBytes.Length
        for ($i = 0; $i -lt $suffixByteCount; $i++) {
            if ($verifyBytes[$verifySuffixStart + $i] -ne $envBytes[$suffixStartByte + $i]) { throw "Temp file check failed: byte mismatch after DATABASE_URL at offset $($suffixStartByte + $i)." }
        }
    }
    else {
        $expectedLen = $envBytes.Length + $expectedSuffixBytes.Length
        if ($verifyBytes.Length -ne $expectedLen) { throw "Temp file check failed: unexpected byte length." }
        for ($i = 0; $i -lt $envBytes.Length; $i++) {
            if ($verifyBytes[$i] -ne $envBytes[$i]) { throw "Temp file check failed: original byte modified at offset $i." }
        }
        for ($i = 0; $i -lt $expectedSuffixBytes.Length; $i++) {
            if ($verifyBytes[$envBytes.Length + $i] -ne $expectedSuffixBytes[$i]) { throw "Temp file check failed: appended DATABASE_URL mismatch." }
        }
    }

    New-RestrictedFileWithBytes -Path $envBackupFile -Bytes $envBytes -Acl $restrictiveAcl

    $bakVerifyBytes = [System.IO.File]::ReadAllBytes($envBackupFile)
    if ($bakVerifyBytes.Length -ne $envBytes.Length) { throw "Backup verification failed: byte length mismatch." }
    for ($i = 0; $i -lt $envBytes.Length; $i++) {
        if ($bakVerifyBytes[$i] -ne $envBytes[$i]) { throw "Backup verification failed: byte mismatch at offset $i." }
    }
    [Array]::Clear($bakVerifyBytes, 0, $bakVerifyBytes.Length); $bakVerifyBytes = $null

    $preReplaceBytes = [System.IO.File]::ReadAllBytes($envFile)
    if ($preReplaceBytes.Length -ne $envBytes.Length) { throw "TOCTOU check failed: backend/.env changed before replacement." }
    for ($i = 0; $i -lt $envBytes.Length; $i++) {
        if ($preReplaceBytes[$i] -ne $envBytes[$i]) { throw "TOCTOU check failed: backend/.env changed at offset $i." }
    }
    $sha256Pre = [System.Security.Cryptography.SHA256]::Create()
    try {
        $preHashBytes = $sha256Pre.ComputeHash($preReplaceBytes)
        $preReplaceHash = [BitConverter]::ToString($preHashBytes).Replace("-", "")
    }
    finally {
        $sha256Pre.Dispose()
        if ($preHashBytes) { [Array]::Clear($preHashBytes, 0, $preHashBytes.Length); $preHashBytes = $null }
    }
    $preReplaceAclSig = Get-NormalizedDaclSignature -Acl (Get-Acl -Path $envFile -ErrorAction Stop)
    if ($preReplaceHash -ne $origEnvHash -or $preReplaceAclSig -cne $origNormSig) {
        throw "TOCTOU check failed: backend/.env hash or ACL changed before replacement."
    }
    [Array]::Clear($preReplaceBytes, 0, $preReplaceBytes.Length); $preReplaceBytes = $null

    [System.IO.File]::Replace($envTempFile, $envFile, [NullString]::Value)

    $postAclNow = Get-Acl -Path $envFile -ErrorAction Stop
    $postAclSigNow = Get-NormalizedDaclSignature -Acl $postAclNow
    if ($tightenAcl) {
        if ($postAclSigNow -cne $restrictiveSig -or -not $postAclNow.AreAccessRulesProtected) {
            Set-Acl -Path $envFile -AclObject $restrictiveAcl -ErrorAction Stop
        }
    }
    elseif ($postAclSigNow -cne $origNormSig) {
        Set-Acl -Path $envFile -AclObject $restrictiveAcl -ErrorAction Stop
        $expectedAclSig = $restrictiveSig
        $expectedProtected = $true
        $tightenAcl = $true
    }

    $postEnvBytes = [System.IO.File]::ReadAllBytes($envFile)
    if ($postEnvBytes.Length -ne $verifyBytes.Length) { throw "Post-replace check failed: byte length mismatch." }
    for ($i = 0; $i -lt $verifyBytes.Length; $i++) {
        if ($postEnvBytes[$i] -ne $verifyBytes[$i]) { throw "Post-replace check failed: byte mismatch at offset $i." }
    }

    $postRaw = $verifyEncoding.GetString($postEnvBytes)
    if ($verifyHasBom -and $postRaw.Length -gt 0 -and $postRaw[0] -eq [char]0xFEFF) {
        $postRaw = $postRaw.Substring(1)
    }
    $postDbMatches = @([regex]::Matches($postRaw, '([^\r\n]*)(\r\n|\n|\r|$)') | Where-Object { $_.Length -gt 0 -and $_.Groups[1].Value -match '^\s*DATABASE_URL\s*=' })
    if ($postDbMatches.Count -ne 1) {
        throw "Post-replace check failed: expected 1 active DATABASE_URL entry, found $($postDbMatches.Count)."
    }

    $postAclFinal = Get-Acl -Path $envFile -ErrorAction Stop
    $postRulesFinal = $postAclFinal.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    $postDeny = @($postRulesFinal | Where-Object { $_.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Deny })
    $postPermissive = @($postRulesFinal | Where-Object {
        $_.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Allow -and
        ($allowedSidValues -notcontains $_.IdentityReference.Value)
    })
    $postSigFinal = Get-NormalizedDaclSignature -Acl $postAclFinal
    if ($postDeny.Count -gt 0 -or $postPermissive.Count -gt 0 -or ($postSigFinal -cne $expectedAclSig) -or ($postAclFinal.AreAccessRulesProtected -ne $expectedProtected)) {
        throw "Post-replace check failed: ACL mismatch."
    }

    $envPostVerified = $true

    # 3. Verify SQLAlchemy connection using backend/.env (without printing password or DATABASE_URL)
    Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
    Push-Location $envDir
    try {
        $pySqlAlchemy = @'
from sqlalchemy import text
from app.core.config import get_settings
from app.core.database import engine

get_settings.cache_clear()
with engine.connect() as conn:
    db_name, db_user = conn.execute(text("SELECT current_database(), current_user;")).one()
    print(f"SQLAlchemy verified: database={db_name} user={db_user}")
'@
        $pySqlB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($pySqlAlchemy))
        & $venvPython -c "import base64; exec(base64.b64decode('$pySqlB64').decode('utf-8'))"
        if ($LASTEXITCODE -ne 0) {
            throw "SQLAlchemy connection check failed."
        }
    }
    finally {
        Pop-Location
    }

    Write-Output "Success: backend/.env DATABASE_URL updated safely and SQLAlchemy connection verified."
}
finally {
    if ($sec) { $sec.Dispose(); $sec = $null }
    $plain = $null; $encoded = $null; $newUrl = $null; $expectedActiveLine = $null
    $envRaw = $null; $envUpdatedText = $null; $verifyRaw = $null; $postRaw = $null
    if ($newAssignBytes) { [Array]::Clear($newAssignBytes, 0, $newAssignBytes.Length); $newAssignBytes = $null }
    if ($expectedSuffixBytes) { [Array]::Clear($expectedSuffixBytes, 0, $expectedSuffixBytes.Length); $expectedSuffixBytes = $null }
    if ($stagedBytes) { [Array]::Clear($stagedBytes, 0, $stagedBytes.Length); $stagedBytes = $null }
    if ($verifyBytes) { [Array]::Clear($verifyBytes, 0, $verifyBytes.Length); $verifyBytes = $null }
    if ($preReplaceBytes) { [Array]::Clear($preReplaceBytes, 0, $preReplaceBytes.Length); $preReplaceBytes = $null }
    if ($postEnvBytes) { [Array]::Clear($postEnvBytes, 0, $postEnvBytes.Length); $postEnvBytes = $null }
    if ($envBytes) { [Array]::Clear($envBytes, 0, $envBytes.Length); $envBytes = $null }
    if ($origEnvHashBytes) { [Array]::Clear($origEnvHashBytes, 0, $origEnvHashBytes.Length); $origEnvHashBytes = $null }
    if ($envTempFile -and (Test-Path $envTempFile)) { Remove-Item -Path $envTempFile -Force -ErrorAction SilentlyContinue }
    if ($envPostVerified -and $envBackupFile -and (Test-Path $envBackupFile)) { Remove-Item -Path $envBackupFile -Force -ErrorAction SilentlyContinue }
    $env:PATH = $prevPath
    if ($null -ne $prevDbUrlEnv) { $env:DATABASE_URL = $prevDbUrlEnv } else { Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue }
    if ($null -ne $prevPgClientEncoding) { $env:PGCLIENTENCODING = $prevPgClientEncoding } else { Remove-Item Env:PGCLIENTENCODING -ErrorAction SilentlyContinue }
    if ($null -ne $prevPgPassFile) { $env:PGPASSFILE = $prevPgPassFile } else { Remove-Item Env:PGPASSFILE -ErrorAction SilentlyContinue }
    if ($null -ne $prevPgPassword) { $env:PGPASSWORD = $prevPgPassword } else { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
    $OutputEncoding = $prevOutputEncoding
    [System.GC]::Collect()
}
