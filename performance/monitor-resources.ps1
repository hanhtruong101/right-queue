[CmdletBinding()]
param(
    [string]$Project,
    [string]$Results,
    [int]$Interval
)
$ErrorActionPreference = 'Stop'
$stopFile = Join-Path $Results '.stop-monitor'
$culture = [Globalization.CultureInfo]::InvariantCulture
# This runs in its own job. Use decimal points on every runner.
[Threading.Thread]::CurrentThread.CurrentCulture = $culture
$csvOptions = @{ Append = $true }
if ($PSVersionTable.PSVersion.Major -lt 6) { $csvOptions.NoTypeInformation = $true }

function ConvertTo-MiB([string]$Usage) {
    $value = ($Usage -split '/')[0].Trim()
    if ($value -notmatch '^([0-9.]+)([KMGT]?i?B)$') { throw "Unknown memory unit: $value" }
    $factor = @{ B=1; KiB=1KB; MiB=1MB; GiB=1GB; TiB=1TB; KB=1000; MB=1000000; GB=1e9; TB=1e12 }
    [math]::Round([double]::Parse($Matches[1], $culture) * $factor[$Matches[2]] / 1MB, 3)
}

function Save-DatabaseSample {
    # Query from the maintenance database so this connection is outside the workload.
    $sql = @"
SELECT floor(extract(epoch FROM clock_timestamp()))::bigint AS timestamp,
       numbackends AS connections,
       (SELECT count(*) FROM pg_stat_activity WHERE datname = d.datname
          AND backend_type = 'client backend' AND state = 'active') AS active,
       (SELECT count(*) FROM pg_stat_activity WHERE datname = d.datname
          AND wait_event_type = 'Lock') AS lock_waiters,
       xact_commit AS commits, xact_rollback AS rollbacks,
       tup_inserted AS rows_inserted, tup_updated AS rows_updated, tup_deleted AS rows_deleted,
       blks_read AS blocks_read, blks_hit AS buffer_hits, deadlocks
FROM pg_stat_database d WHERE datname = 'rightqueue_performance';
"@
    $data = docker exec $db psql -X --csv -v ON_ERROR_STOP=1 -U performance -d postgres -c $sql
    if ($LASTEXITCODE -ne 0 -or !$data) { throw 'PostgreSQL statistics query failed.' }
    $sample = $data | ConvertFrom-Csv
    if (!$sample.timestamp) { throw 'Missing rightqueue_performance statistics.' }
    $sample | Export-Csv (Join-Path $Results 'database.csv') @csvOptions
}

function Save-ContainerSample {
    $targets = @($db, $backend)
    $running = docker ps --filter "name=^/$Project-locust$" --format '{{.Names}}'
    if ($running -eq "$Project-locust") { $targets += $running }
    $stats = docker stats --no-stream --format '{{json .}}' @targets
    if ($LASTEXITCODE -ne 0) { throw 'Docker stats failed.' }
    $time = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    foreach ($line in $stats) {
        $row = $line | ConvertFrom-Json
        if ($row.CPUPerc -eq '--') { continue }
        $service = if ($row.Name -eq $db) { 'db' } elseif ($row.Name -eq $backend) { 'backend' } else { 'locust' }
        if ([double]::Parse($row.MemPerc.TrimEnd('%'), $culture) -ge 90) {
            Set-Content -LiteralPath (Join-Path $Results 'memory-pressure.txt') -Value "$service $time" -Encoding ascii
        }
        [pscustomobject]@{
            timestamp = $time
            service = $service
            cpu_percent = [double]::Parse($row.CPUPerc.TrimEnd('%'), $culture)
            memory_mib = ConvertTo-MiB $row.MemUsage
            memory_percent = [double]::Parse($row.MemPerc.TrimEnd('%'), $culture)
        } | Export-Csv (Join-Path $Results 'containers.csv') @csvOptions
    }
}

$db = docker ps --filter "label=com.docker.compose.project=$Project" --filter "label=com.docker.compose.service=db" --format '{{.Names}}'
$backend = docker ps --filter "label=com.docker.compose.project=$Project" --filter "label=com.docker.compose.service=backend" --format '{{.Names}}'
if (!$db -or !$backend) { throw "Missing containers for $Project." }

while (!(Test-Path $stopFile)) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    Save-DatabaseSample
    try { Save-ContainerSample }
    catch {
        # A one-off Locust container can disappear during the last Docker sample.
        if (!(Test-Path $stopFile)) { throw }
    }
    while ($timer.Elapsed.TotalSeconds -lt $Interval -and !(Test-Path $stopFile)) {
        Start-Sleep -Milliseconds 250
    }
}
Save-DatabaseSample
