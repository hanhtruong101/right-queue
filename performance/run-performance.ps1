[CmdletBinding()]
param(
    [ValidateSet('smoke','baseline','load','soak')]
    [string]$Test = 'smoke',
    [ValidateSet('small','medium','large')]
    [string]$Dataset = 'small'
)
$ErrorActionPreference = 'Stop'
$profiles = @{
    smoke    = @{ users = 1; rate = 1; duration = '1m' }
    baseline = @{ users = 10; rate = 1; duration = '5m' }
    load     = @{ users = 50; rate = 5; duration = '10m' }
    soak     = @{ users = 25; rate = 2; duration = '60m' }
}
$profile = $profiles[$Test]
$id = [guid]::NewGuid().ToString('N').Substring(0,12)
$project = "rqperf-$id"
$compose = Join-Path (Split-Path $PSScriptRoot) 'compose.performance.yml'
$run = "$(Get-Date -Format yyyyMMdd-HHmmss)-$Dataset-$Test-$id"
$results = Join-Path $PSScriptRoot "results/$run"
$previous = $env:PERF_PROFILE

function Invoke-PerformanceCompose {
    docker compose -p $project -f $compose @args
    if ($LASTEXITCODE -ne 0) { throw "Compose failed ($LASTEXITCODE): $args" }
}

try {
    $env:PERF_PROFILE = $Dataset.ToLowerInvariant()
    New-Item -ItemType Directory -Path $results -Force | Out-Null
    Write-Host "Run $run | $($profile.users) users | $($profile.duration) | $results"
    Invoke-PerformanceCompose build
    Invoke-PerformanceCompose up -d --wait --wait-timeout 5400 backend
    $smoke = [int]($Test -eq 'smoke')
    $options = @('run','--rm','--no-deps','-e',"PERF_SMOKE=$smoke",'locust',
        '--headless','-u',$profile.users,'-r',$profile.rate,'-t',$profile.duration,
        '--exit-code-on-error','1','--html',"/results/$run/report.html",
        '--csv',"/results/$run/locust",'--csv-full-history')
    Invoke-PerformanceCompose @options
    $stats = Import-Csv (Join-Path $results 'locust_stats.csv')
    $total = $stats | Where-Object Name -eq 'Aggregated'
    if (!$total -or [int]$total.'Request Count' -lt 1 -or [int]$total.'Failure Count' -ne 0) {
        throw 'Missing statistics, no traffic or failed requests.'
    }
    if ($smoke) {
        foreach ($endpoint in '/auth/csrf/', '/auth/login/', ':slug/services/', ':slug/requests/', 'POST /requests/') {
            $row = $stats | Where-Object Name -like "*$endpoint*"
            if ([int]$row.'Request Count' -lt 1) { throw "No traffic recorded for $endpoint" }
        }
    }
    Write-Host "Passed: $($total.'Request Count') requests, zero failures. Reports: $results"
}
catch {
    docker compose -p $project -f $compose logs --no-color --tail 60 backend db
    throw
}
finally {
    $env:PERF_PROFILE = $previous
    # Each run owns a unique project. Never remove the interactive stack.
    Invoke-PerformanceCompose down --volumes --remove-orphans --rmi local
}
