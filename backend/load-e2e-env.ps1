$envFile = Join-Path $PSScriptRoot '.env.e2e'

$entries = @(Get-Content -LiteralPath $envFile -ErrorAction Stop |
    Where-Object { $_ -match '^DATABASE_URL=' })

if ($entries.Count -ne 1) {
    throw 'Expected one DATABASE_URL entry in .env.e2e.'
}

$databaseUrl = ($entries[0] -split '=', 2)[1].Trim()
$database = [uri]$databaseUrl

if ($database.Scheme -notin @('postgres', 'postgresql') -or
    $database.Host -notin @('localhost', '127.0.0.1') -or
    $database.AbsolutePath -cne '/rightqueue_e2e') {
    throw 'E2E requires the local rightqueue_e2e database.'
}

$passwordEntries = @(Get-Content -LiteralPath $envFile -ErrorAction Stop |
    Where-Object { $_ -cmatch '^E2E_REQUESTER_PASSWORD=' })

if ($passwordEntries.Count -ne 1 -or
    [string]::IsNullOrWhiteSpace(($passwordEntries[0] -split '=', 2)[1])) {
    throw 'Expected one non-empty E2E_REQUESTER_PASSWORD entry in .env.e2e.'
}

$env:E2E_REQUESTER_PASSWORD = ($passwordEntries[0] -split '=', 2)[1]
$env:DATABASE_URL = $databaseUrl
Write-Host 'Loaded local rightqueue_e2e database settings.'