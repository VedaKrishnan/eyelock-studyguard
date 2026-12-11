$ErrorActionPreference = "Stop"

# 0. Require elevated Administrator PowerShell and verify PostgreSQL service is running
$currentPrincipal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $currentPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Pre-check failed: this script must be run from an elevated Administrator PowerShell session."
}

$preSvc = Get-Service -Name "postgresql-x64-16" -ErrorAction Stop
if ($preSvc.Status -ne "Running") {
    throw "Pre-check failed: PostgreSQL service 'postgresql-x64-16' is '$($preSvc.Status)' (expected 'Running')."
}

$hba = "C:\Program Files\PostgreSQL\16\data\pg_hba.conf"
$backup = "C:\Program Files\PostgreSQL\16\data\pg_hba.conf.backup"
$psql = "C:\Program Files\PostgreSQL\16\bin\psql.exe"
$venvPython = "C:\Users\vedak\.antigravity-ide\pdd eyelock\backend\.venv\Scripts\python.exe"
$envFile = "C:\Users\vedak\.antigravity-ide\pdd eyelock\backend\.env"
$isolatedPgPass = Join-Path $env:TEMP ("eyelock_no_pgpass_" + [guid]::NewGuid().ToString("N") + ".conf")

if (-not (Test-Path $hba)) { throw "pg_hba.conf not found: $hba" }
if (-not (Test-Path $backup)) { throw "Backup file not found: $backup" }
if (-not (Test-Path $psql)) { throw "psql.exe not found: $psql" }
if (-not (Test-Path $venvPython)) { throw "Backend Python venv not found: $venvPython" }
if (-not (Test-Path $envFile)) { throw "backend/.env not found: $envFile" }

# 1. Verify backend venv can import psycopg (including ClientCursor) and sqlalchemy before making any changes
$pgBin = "C:\Program Files\PostgreSQL\16\bin"
$prevPath = $env:PATH
try {
    $env:PATH = "$pgBin;$prevPath"
    $pyImportCheck = "import psycopg, sqlalchemy; assert hasattr(psycopg, 'ClientCursor')"
    & $venvPython -c $pyImportCheck | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Pre-check failed: backend virtual environment cannot import psycopg (ClientCursor) or sqlalchemy."
    }
}
finally {
    $env:PATH = $prevPath
}

# 2. Verify pg_hba.conf matches pg_hba.conf.backup before any changes
$preHash = (Get-FileHash -Path $hba -Algorithm SHA256).Hash
$bakHash = (Get-FileHash -Path $backup -Algorithm SHA256).Hash
if ($preHash -ne $bakHash) {
    throw "Pre-check failed: $hba SHA-256 hash differs from $backup. Aborting without changes."
}

# 3. Validate strict UTF-8 encoding (with or without BOM), preserve CRLF/LF/CR per line, and require exact localhost rules
$rawBytes = [System.IO.File]::ReadAllBytes($hba)
$hasUtf8Bom = ($rawBytes.Length -ge 3 -and $rawBytes[0] -eq 0xEF -and $rawBytes[1] -eq 0xBB -and $rawBytes[2] -eq 0xBF)
$hbaEncoding = [System.Text.UTF8Encoding]::new($hasUtf8Bom, $true)
try {
    $rawText = $hbaEncoding.GetString($rawBytes)
}
catch [System.Text.DecoderFallbackException] {
    throw "Pre-check failed: $hba is not valid UTF-8. Aborting without changes."
}
if ($hasUtf8Bom -and $rawText.Length -gt 0 -and $rawText[0] -eq [char]0xFEFF) {
    $rawText = $rawText.Substring(1)
}

$hbaTokens = @([regex]::Matches($rawText, '([^\r\n]*)(\r\n|\n|\r|$)') | Where-Object { $_.Length -gt 0 })
$ipv4Matches = 0
$ipv6Matches = 0
$modifiedBuilder = New-Object System.Text.StringBuilder

foreach ($tok in $hbaTokens) {
    $lineBody = $tok.Groups[1].Value
    $lineTerm = $tok.Groups[2].Value

    if ($lineBody -match "^host\s+all\s+all\s+127\.0\.0\.1/32\s+scram-sha-256(\s*)$") {
        $ipv4Matches++
        [void]$modifiedBuilder.Append(($lineBody -replace "scram-sha-256(\s*)$", "trust`$1"))
        [void]$modifiedBuilder.Append($lineTerm)
    }
    elseif ($lineBody -match "^host\s+all\s+all\s+::1/128\s+scram-sha-256(\s*)$") {
        $ipv6Matches++
        [void]$modifiedBuilder.Append(($lineBody -replace "scram-sha-256(\s*)$", "trust`$1"))
        [void]$modifiedBuilder.Append($lineTerm)
    }
    else {
        [void]$modifiedBuilder.Append($tok.Value)
    }
}

if ($ipv4Matches -ne 1 -or $ipv6Matches -ne 1) {
    throw "Pre-check failed: expected exactly 1 IPv4 (127.0.0.1/32) and 1 IPv6 (::1/128) scram-sha-256 rule, found IPv4=$ipv4Matches IPv6=$ipv6Matches. Aborting without changes."
}

$modifiedText = $modifiedBuilder.ToString()

function Get-NormalizedDaclSignature {
    param([System.Security.AccessControl.FileSecurity]$Acl)
    $rules = $Acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    $items = @($rules | ForEach-Object {
        "$($_.IdentityReference.Value)|$([int]$_.FileSystemRights)|$($_.AccessControlType)|$($_.IsInherited)|$([int]$_.InheritanceFlags)|$([int]$_.PropagationFlags)"
    } | Sort-Object -Unique)
    return "Protected=$($Acl.AreAccessRulesProtected)::" + ($items -join ";")
}

# 4. Securely prompt for the new password with outermost cleanup
$plain1 = $null
$plain2 = $null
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
$prevPgPassFile = $env:PGPASSFILE
$prevPgPassword = $env:PGPASSWORD
$prevPgClientEncoding = $env:PGCLIENTENCODING
$prevOutputEncoding = $OutputEncoding
$sec1 = $null
$sec2 = $null

try {
    # Ensure PowerShell 5.1 pipes UTF-8 (no BOM) to native Python stdin
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $env:PGCLIENTENCODING = "UTF8"

    $sec1 = Read-Host "Enter NEW password for PostgreSQL user 'postgres'" -AsSecureString
    if ($null -eq $sec1 -or $sec1.Length -eq 0) {
        throw "Password cannot be empty."
    }

    $b1 = [IntPtr]::Zero
    try {
        $b1 = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec1)
        $plain1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b1)
    }
    finally {
        if ($b1 -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b1) }
    }

    if ([string]::IsNullOrWhiteSpace($plain1)) { throw "Password cannot be empty." }
    if ($plain1 -cmatch '\p{Cc}') { throw "Password cannot contain control characters (including NUL, CR, or LF)." }

    $sec2 = Read-Host "Confirm NEW password" -AsSecureString
    if ($null -eq $sec2 -or $sec2.Length -eq 0) {
        throw "Confirmation password cannot be empty."
    }

    $b2 = [IntPtr]::Zero
    try {
        $b2 = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec2)
        $plain2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b2)
    }
    finally {
        if ($b2 -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b2) }
    }

    if (-not [string]::Equals($plain1, $plain2, [System.StringComparison]::Ordinal)) {
        throw "Passwords do not match."
    }
    $plain2 = $null

    $resetError = $null
    $restoreError = $null
    $restartError = $null

    # 5. Temporary localhost-only trust window using parameterized psycopg ClientCursor over UTF-8 stdin + guaranteed restoration
    $pyReset = @'
import json, os, sys
os.environ["PATH"] = r"C:\Program Files\PostgreSQL\16\bin;" + os.environ.get("PATH", "")
import psycopg
pw = json.loads(sys.stdin.buffer.read().decode("utf-8"))
try:
    with psycopg.connect(
        host="localhost",
        port=5432,
        user="postgres",
        dbname="postgres",
        autocommit=True,
        cursor_factory=psycopg.ClientCursor,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute("SET password_encryption = 'scram-sha-256'")
            try:
                cur.execute("ALTER USER postgres WITH PASSWORD %s", (pw,))
            except Exception as exc:
                raise RuntimeError(f"Failed to alter postgres password ({type(exc).__name__})") from None
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", ("eyelock_studyguard",))
            if cur.fetchone() is None:
                cur.execute("CREATE DATABASE eyelock_studyguard OWNER postgres")
finally:
    pw = None
'@

    try {
        $env:PGPASSFILE = $isolatedPgPass
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        [System.IO.File]::WriteAllText($hba, $modifiedText, $hbaEncoding)
        Restart-Service postgresql-x64-16 -ErrorAction Stop

        $pyResetB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($pyReset))
        (ConvertTo-Json -InputObject $plain1 -Compress) | & $venvPython -c "import base64; exec(base64.b64decode('$pyResetB64').decode('utf-8'))"
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to reset postgres password or create database 'eyelock_studyguard' via psycopg."
        }
    }
    catch {
        $resetError = $_
    }
    finally {
        try {
            try {
                Copy-Item -Path $backup -Destination $hba -Force -ErrorAction Stop
            }
            catch {
                $restoreError = $_
            }
        }
        finally {
            try {
                Restart-Service postgresql-x64-16 -ErrorAction Stop
            }
            catch {
                $restartError = $_
            }
        }
    }

    # 6. Exception-safe post-restore verification; always print manual recovery steps on any failure
    $verifyRestoreError = $null
    $postHash = $null
    $svc = $null
    $fileTrustHits = $null
    try {
        $postHash = (Get-FileHash -Path $hba -Algorithm SHA256 -ErrorAction Stop).Hash
        $svc = Get-Service postgresql-x64-16 -ErrorAction Stop
        $fileTrustHits = Select-String -Path $hba -Pattern "^\s*(local|host)\s+.*\btrust\b" -ErrorAction Stop
    }
    catch {
        $verifyRestoreError = $_
    }

    if ($restoreError -or $restartError -or $verifyRestoreError -or ($null -eq $postHash) -or ($postHash -ne $bakHash) -or ($null -eq $svc) -or ($svc.Status -ne "Running") -or $fileTrustHits) {
        Write-Warning "CONFIGURATION RESTORATION OR POSTGRESQL RESTART FAILED."
        if ($restoreError) { Write-Warning "Restore error: $($restoreError.Exception.Message)" }
        if ($restartError) { Write-Warning "Restart error: $($restartError.Exception.Message)" }
        if ($verifyRestoreError) { Write-Warning "Verification error: $($verifyRestoreError.Exception.Message)" }
        if ($postHash -and $postHash -ne $bakHash) { Write-Warning "SHA-256 mismatch: $hba does not match $backup." }
        if ($svc -and $svc.Status -ne "Running") { Write-Warning "Service status: $($svc.Status)" }
        if ($fileTrustHits) { Write-Warning "Trust authentication rule(s) still present in $hba." }
        Write-Warning @"
Run these commands immediately in Administrator PowerShell to restore manually:
  Copy-Item "$backup" "$hba" -Force
  Restart-Service postgresql-x64-16
  Get-Service postgresql-x64-16
  Select-String -Path "$hba" -Pattern "trust"
"@
        if ($resetError) { Write-Warning "Original reset error: $($resetError.Exception.Message)" }
        throw "Aborted: PostgreSQL restoration or service verification failed."
    }

    if ($resetError) {
        Write-Warning "Original pg_hba.conf was safely restored (SHA-256 verified, 0 trust rules, PostgreSQL running), but the password-reset step failed."
        throw $resetError
    }

    # 7. Verify unauthenticated connection fails AND verify new password via UTF-8 stdin to psycopg
    $env:PGPASSFILE = $isolatedPgPass
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    $prevEap = $ErrorActionPreference
    $unauthExit = 0
    try {
        $ErrorActionPreference = "Continue"
        & $psql -h localhost -p 5432 -U postgres -d postgres -w -c "SELECT 1;" 2>$null
        $unauthExit = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevEap
    }
    if ($unauthExit -eq 0) {
        throw "Security check failed: unauthenticated psql connection succeeded."
    }

    $pyVerify = @'
import json, os, sys
os.environ["PATH"] = r"C:\Program Files\PostgreSQL\16\bin;" + os.environ.get("PATH", "")
import psycopg
pw = json.loads(sys.stdin.buffer.read().decode("utf-8"))
try:
    try:
        with psycopg.connect(host="localhost", port=5432, user="postgres", password="", dbname="postgres"):
            raise RuntimeError("Empty password unexpectedly succeeded")
    except psycopg.OperationalError:
        pass
    with psycopg.connect(host="localhost", port=5432, user="postgres", password=pw, dbname="postgres") as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_hba_file_rules WHERE auth_method = 'trust';")
            if cur.fetchone()[0] != 0:
                raise RuntimeError("Live pg_hba_file_rules still contains trust rules")
            cur.execute(
                "SELECT count(*) FROM pg_hba_file_rules "
                "WHERE type='host' AND 'all' = ANY(database) AND address IN ('127.0.0.1','::1') AND auth_method='scram-sha-256';"
            )
            if cur.fetchone()[0] < 2:
                raise RuntimeError("Localhost scram-sha-256 rules not active in PostgreSQL")
    with psycopg.connect(host="localhost", port=5432, user="postgres", password=pw, dbname="eyelock_studyguard") as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database();")
            if cur.fetchone()[0] != "eyelock_studyguard":
                raise RuntimeError("Connected database mismatch")
finally:
    pw = None
'@

    $pyVerifyB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($pyVerify))
    (ConvertTo-Json -InputObject $plain1 -Compress) | & $venvPython -c "import base64; exec(base64.b64decode('$pyVerifyB64').decode('utf-8'))"
    if ($LASTEXITCODE -ne 0) {
        throw "SCRAM-SHA-256 authentication verification failed against 'postgres' or 'eyelock_studyguard'."
    }

    # 8. Deterministic ACL check (including Deny rules & inherited vs explicit ACEs), ACL-restricted temp staging, byte-for-byte verification, TOCTOU check, and atomic replacement
    $envPostVerified = $false
    try {
        $encoded = [uri]::EscapeDataString($plain1)
        $plain1 = $null
        $newUrl = "DATABASE_URL=postgresql+psycopg://postgres:$encoded@localhost:5432/eyelock_studyguard"
        $encoded = $null

        $envDir = Split-Path -Path $envFile -Parent
        $envTempFile = Join-Path $envDir (".env.tmp." + [guid]::NewGuid().ToString("N"))
        $envBackupFile = Join-Path $envDir (".env.bak." + [guid]::NewGuid().ToString("N"))

        # Build restrictive ACL (inheritance disabled; current user + BUILTIN\Administrators + NT AUTHORITY\SYSTEM)
        $currentUserSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
        $adminsSid = New-Object System.Security.Principal.SecurityIdentifier("S-1-5-32-544")
        $systemSid = New-Object System.Security.Principal.SecurityIdentifier("S-1-5-18")

        $restrictiveAcl = New-Object System.Security.AccessControl.FileSecurity
        $restrictiveAcl.SetAccessRuleProtection($true, $false)
        $restrictiveAcl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($currentUserSid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)))
        $restrictiveAcl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($adminsSid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)))
        $restrictiveAcl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($systemSid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)))
        $restrictiveSig = Get-NormalizedDaclSignature -Acl $restrictiveAcl

        # Capture original ACL and check Deny ACEs + unintended Allow principals
        $origAcl = Get-Acl -Path $envFile -ErrorAction Stop
        $origNormSig = Get-NormalizedDaclSignature -Acl $origAcl
        $origRules = $origAcl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])

        $denyRules = @($origRules | Where-Object {
            $_.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Deny
        })
        if ($denyRules.Count -gt 0) {
            throw "Aborted: backend/.env contains $($denyRules.Count) explicit Deny ACE(s); review file permissions manually before modifying."
        }

        $allowedSidValues = @($currentUserSid.Value, $adminsSid.Value, $systemSid.Value)
        $permissiveRules = @($origRules | Where-Object {
            $_.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Allow -and
            ($allowedSidValues -notcontains $_.IdentityReference.Value)
        })

        $tightenAcl = $permissiveRules.Count -gt 0
        if ($tightenAcl) {
            Write-Warning "Original backend/.env ACL allowed unintended principal(s); replacement will enforce restrictive ACL (current user, Administrators, SYSTEM)."
            $expectedAclSig = $restrictiveSig
            $expectedProtected = $true
        }
        else {
            $expectedAclSig = $origNormSig
            $expectedProtected = $origAcl.AreAccessRulesProtected
        }

        # Read original bytes once and compute initial SHA-256 directly from $envBytes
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

        # Create temp file WITH restrictive ACL before writing any secret bytes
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

        $fsTemp = [System.IO.File]::Create($envTempFile, 4096, [System.IO.FileOptions]::None, $restrictiveAcl)
        try {
            $fsTemp.Write($stagedBytes, 0, $stagedBytes.Length)
            $fsTemp.Flush()
        }
        finally {
            $fsTemp.Dispose()
            if ($stagedBytes) { [Array]::Clear($stagedBytes, 0, $stagedBytes.Length); $stagedBytes = $null }
        }

        # Verify temp file BOM, single active DATABASE_URL, and byte-for-byte unchanged original portions
        $verifyBytes = [System.IO.File]::ReadAllBytes($envTempFile)
        $verifyHasBom = ($verifyBytes.Length -ge 3 -and $verifyBytes[0] -eq 0xEF -and $verifyBytes[1] -eq 0xBB -and $verifyBytes[2] -eq 0xBF)
        if ($verifyHasBom -ne $envHasBom) {
            throw "Temp file check failed: UTF-8 BOM status mismatch."
        }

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
            if ($verifyBytes.Length -ne $expectedLen) {
                throw "Temp file check failed: unexpected byte length after DATABASE_URL replacement."
            }
            for ($i = 0; $i -lt $prefixByteCount; $i++) {
                if ($verifyBytes[$i] -ne $envBytes[$i]) {
                    throw "Temp file check failed: byte mismatch before DATABASE_URL at offset $i."
                }
            }
            for ($i = 0; $i -lt $newAssignBytes.Length; $i++) {
                if ($verifyBytes[$prefixByteCount + $i] -ne $newAssignBytes[$i]) {
                    throw "Temp file check failed: DATABASE_URL assignment bytes do not match intended value."
                }
            }
            $verifySuffixStart = $prefixByteCount + $newAssignBytes.Length
            for ($i = 0; $i -lt $suffixByteCount; $i++) {
                if ($verifyBytes[$verifySuffixStart + $i] -ne $envBytes[$suffixStartByte + $i]) {
                    throw "Temp file check failed: byte mismatch after DATABASE_URL at offset $($suffixStartByte + $i)."
                }
            }
        }
        else {
            $expectedLen = $envBytes.Length + $expectedSuffixBytes.Length
            if ($verifyBytes.Length -ne $expectedLen) {
                throw "Temp file check failed: unexpected byte length after DATABASE_URL insertion."
            }
            for ($i = 0; $i -lt $envBytes.Length; $i++) {
                if ($verifyBytes[$i] -ne $envBytes[$i]) {
                    throw "Temp file check failed: original byte modified at offset $i."
                }
            }
            for ($i = 0; $i -lt $expectedSuffixBytes.Length; $i++) {
                if ($verifyBytes[$envBytes.Length + $i] -ne $expectedSuffixBytes[$i]) {
                    throw "Temp file check failed: appended DATABASE_URL bytes do not match intended value."
                }
            }
        }

        # Create recoverable backup WITH restrictive ACL and verify byte-for-byte parity with $envBytes
        $fsBak = [System.IO.File]::Create($envBackupFile, 4096, [System.IO.FileOptions]::None, $restrictiveAcl)
        try {
            $fsBak.Write($envBytes, 0, $envBytes.Length)
            $fsBak.Flush()
        }
        finally {
            $fsBak.Dispose()
        }

        $bakVerifyBytes = [System.IO.File]::ReadAllBytes($envBackupFile)
        if ($bakVerifyBytes.Length -ne $envBytes.Length) {
            throw "Backup verification failed: byte length mismatch."
        }
        for ($i = 0; $i -lt $envBytes.Length; $i++) {
            if ($bakVerifyBytes[$i] -ne $envBytes[$i]) {
                throw "Backup verification failed: byte mismatch at offset $i."
            }
        }
        [Array]::Clear($bakVerifyBytes, 0, $bakVerifyBytes.Length); $bakVerifyBytes = $null

        # Pre-replace TOCTOU check (narrows concurrent modification window; cannot eliminate it completely)
        $preReplaceBytes = [System.IO.File]::ReadAllBytes($envFile)
        if ($preReplaceBytes.Length -ne $envBytes.Length) {
            throw "TOCTOU check failed: backend/.env byte length changed since initial read."
        }
        for ($i = 0; $i -lt $envBytes.Length; $i++) {
            if ($preReplaceBytes[$i] -ne $envBytes[$i]) {
                throw "TOCTOU check failed: backend/.env byte changed at offset $i since initial read."
            }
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
            throw "TOCTOU check failed: backend/.env hash or normalized ACL changed externally before replacement."
        }
        [Array]::Clear($preReplaceBytes, 0, $preReplaceBytes.Length); $preReplaceBytes = $null

        # Atomically replace original backend/.env
        [System.IO.File]::Replace($envTempFile, $envFile, [NullString]::Value)

        # Deterministically enforce target ACL without SDDL inheritance-flag drift
        $postAclNow = Get-Acl -Path $envFile -ErrorAction Stop
        $postAclSigNow = Get-NormalizedDaclSignature -Acl $postAclNow
        if ($tightenAcl) {
            if ($postAclSigNow -cne $restrictiveSig -or -not $postAclNow.AreAccessRulesProtected) {
                [System.IO.File]::SetAccessControl($envFile, $restrictiveAcl)
            }
        }
        elseif ($postAclSigNow -cne $origNormSig) {
            [System.IO.File]::SetAccessControl($envFile, $restrictiveAcl)
            $expectedAclSig = $restrictiveSig
            $expectedProtected = $true
            $tightenAcl = $true
        }

        # Post-replacement verification: byte-for-byte content, single DATABASE_URL, and canonical ACL + protection parity
        $postEnvBytes = [System.IO.File]::ReadAllBytes($envFile)
        if ($postEnvBytes.Length -ne $verifyBytes.Length) {
            throw "Post-replace check failed: backend/.env byte length mismatch."
        }
        for ($i = 0; $i -lt $verifyBytes.Length; $i++) {
            if ($postEnvBytes[$i] -ne $verifyBytes[$i]) {
                throw "Post-replace check failed: backend/.env byte mismatch at offset $i."
            }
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
            throw "Post-replace check failed: backend/.env ACL permissions did not match expected restrictive policy."
        }

        $envPostVerified = $true
        $expectedActiveLine = $null
        $envRaw = $null
        $postRaw = $null
    }
    catch {
        $plain1 = $null; $encoded = $null; $newUrl = $null; $expectedActiveLine = $null
        $envRaw = $null; $envUpdatedText = $null; $verifyRaw = $null; $postRaw = $null
        Write-Warning "PostgreSQL password reset and SCRAM-SHA-256 verification SUCCEEDED, but updating or verifying backend/.env failed: $($_.Exception.Message)"
        if ($envBackupFile -and (Test-Path $envBackupFile)) {
            Write-Warning "A recoverable backup of your original .env was preserved with restrictive ACL at: $envBackupFile"
        }
        Write-Warning "Backend configuration is incomplete. Manually verify or restore '$envFile' and set DATABASE_URL with the URL-encoded password."
        throw
    }
    finally {
        $plain1 = $null; $encoded = $null; $newUrl = $null; $expectedActiveLine = $null
        $envRaw = $null; $envUpdatedText = $null; $verifyRaw = $null; $postRaw = $null
        if ($newAssignBytes) { [Array]::Clear($newAssignBytes, 0, $newAssignBytes.Length); $newAssignBytes = $null }
        if ($expectedSuffixBytes) { [Array]::Clear($expectedSuffixBytes, 0, $expectedSuffixBytes.Length); $expectedSuffixBytes = $null }
        if ($stagedBytes) { [Array]::Clear($stagedBytes, 0, $stagedBytes.Length); $stagedBytes = $null }
        if ($verifyBytes) { [Array]::Clear($verifyBytes, 0, $verifyBytes.Length); $verifyBytes = $null }
        if ($preReplaceBytes) { [Array]::Clear($preReplaceBytes, 0, $preReplaceBytes.Length); $preReplaceBytes = $null }
        if ($postEnvBytes) { [Array]::Clear($postEnvBytes, 0, $postEnvBytes.Length); $postEnvBytes = $null }
        if ($envBytes) { [Array]::Clear($envBytes, 0, $envBytes.Length); $envBytes = $null }
        if ($origEnvHashBytes) { [Array]::Clear($origEnvHashBytes, 0, $origEnvHashBytes.Length); $origEnvHashBytes = $null }
        if ($envTempFile -and (Test-Path $envTempFile)) {
            Remove-Item -Path $envTempFile -Force -ErrorAction SilentlyContinue
        }
        if ($envPostVerified -and $envBackupFile -and (Test-Path $envBackupFile)) {
            Remove-Item -Path $envBackupFile -Force -ErrorAction SilentlyContinue
        }
    }

    Get-Service postgresql-x64-16
    Write-Output "Verified: pg_hba.conf restored (SHA-256 parity, 0 trust rules), SCRAM-SHA-256 verified against 'postgres' and 'eyelock_studyguard', and backend/.env atomically updated with verified ACL and byte-for-byte parity."
}
finally {
    if ($sec1) { $sec1.Dispose(); $sec1 = $null }
    if ($sec2) { $sec2.Dispose(); $sec2 = $null }
    $plain1 = $null
    $plain2 = $null
    $encoded = $null
    $newUrl = $null
    $expectedActiveLine = $null
    $envRaw = $null
    $envUpdatedText = $null
    $verifyRaw = $null
    $postRaw = $null
    if ($newAssignBytes) { [Array]::Clear($newAssignBytes, 0, $newAssignBytes.Length); $newAssignBytes = $null }
    if ($expectedSuffixBytes) { [Array]::Clear($expectedSuffixBytes, 0, $expectedSuffixBytes.Length); $expectedSuffixBytes = $null }
    if ($stagedBytes) { [Array]::Clear($stagedBytes, 0, $stagedBytes.Length); $stagedBytes = $null }
    if ($verifyBytes) { [Array]::Clear($verifyBytes, 0, $verifyBytes.Length); $verifyBytes = $null }
    if ($preReplaceBytes) { [Array]::Clear($preReplaceBytes, 0, $preReplaceBytes.Length); $preReplaceBytes = $null }
    if ($postEnvBytes) { [Array]::Clear($postEnvBytes, 0, $postEnvBytes.Length); $postEnvBytes = $null }
    if ($envBytes) { [Array]::Clear($envBytes, 0, $envBytes.Length); $envBytes = $null }
    if ($origEnvHashBytes) { [Array]::Clear($origEnvHashBytes, 0, $origEnvHashBytes.Length); $origEnvHashBytes = $null }
    if ($envTempFile -and (Test-Path $envTempFile)) {
        Remove-Item -Path $envTempFile -Force -ErrorAction SilentlyContinue
    }
    $OutputEncoding = $prevOutputEncoding
    if ($null -ne $prevPgClientEncoding) { $env:PGCLIENTENCODING = $prevPgClientEncoding } else { Remove-Item Env:PGCLIENTENCODING -ErrorAction SilentlyContinue }
    if ($null -ne $prevPgPassFile) { $env:PGPASSFILE = $prevPgPassFile } else { Remove-Item Env:PGPASSFILE -ErrorAction SilentlyContinue }
    if ($null -ne $prevPgPassword) { $env:PGPASSWORD = $prevPgPassword } else { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
    [System.GC]::Collect()
}
