[CmdletBinding()]
param(
    [ValidateSet('smoke','baseline','load','soak','stress','spike','capacity')]
    [string]$Test = 'smoke',
    [ValidateSet('small','medium','large')]
    [string]$Dataset = 'small',
    [ValidateRange(3, 15)]
    [int]$SampleSeconds = 5
)
$ErrorActionPreference = 'Stop'
$profiles = @{
    smoke    = @{ users = 1; rate = 1; duration = '1m' }
    baseline = @{ users = 10; rate = 1; duration = '5m' }
    load     = @{ users = 50; rate = 5; duration = '10m' }
    soak     = @{ users = 25; rate = 2; duration = '60m' }
}
if ($Test -eq 'capacity') {
    if ($PSBoundParameters.ContainsKey('Dataset') -and $Dataset -ne 'medium') {
        throw 'Capacity requires -Dataset medium.'
    }
    $Dataset = 'medium'
}
$profile = $profiles[$Test]
$staged = $Test -in 'stress','spike','capacity'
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
    Write-Host "Run $run | $results"
    Invoke-PerformanceCompose build
    Invoke-PerformanceCompose up -d --wait --wait-timeout 5400 backend
    $smoke = [int]($Test -eq 'smoke')
    $options = @('run','--rm','--name',"$project-locust",'--no-deps','-e',"PERF_SMOKE=$smoke",
        '-e',"PERF_SCENARIO=$($Test.ToLowerInvariant())",'-e',"PERF_STAGE_FILE=/results/$run/stages.csv",'locust',
        '--headless',
        '--exit-code-on-error','1','--html',"/results/$run/report.html",
        '--csv',"/results/$run/locust",'--csv-full-history')
    if (!$staged) {
        $options += @('-u',$profile.users,'-r',$profile.rate,'-t',$profile.duration)
    }
    $stopFile = Join-Path $results '.stop-monitor'
    $monitor = Start-Job -FilePath (Join-Path $PSScriptRoot 'monitor-resources.ps1') -ArgumentList $project,$results,$SampleSeconds
    try {
        $deadline = (Get-Date).AddSeconds(30)
        while (!(Test-Path (Join-Path $results 'database.csv'))) {
            if ($monitor.State -ne 'Running' -or (Get-Date) -gt $deadline) {
                Receive-Job $monitor
                throw 'Resource monitor did not start.'
            }
            Start-Sleep -Milliseconds 250
        }
        try {
            Invoke-PerformanceCompose @options
        }
        finally {
            if ($staged -and (Test-Path "$results/stages.csv")) {
                $stages = @(Import-Csv "$results/stages.csv")
                $stages | Format-Table phase,target_users,requests,business_rps,successful_rps,result -AutoSize
                if ($Test -eq 'capacity') {
                    $steps = @($stages | Where-Object phase -ne 'recovery')
                    $miss = $steps | Where-Object result -ne 'within targets' | Select-Object -First 1
                    $best = $steps | Where-Object result -eq 'within targets' | Select-Object -Last 1
                    if ($best) { Write-Host "Highest passing stage: $($best.target_users) users" }
                    if ($miss) { Write-Host "First missed or interrupted stage: $($miss.target_users) users ($($miss.result))" }
                    Write-Host "Recovery: $($stages[-1].result). See $results/stages.csv"
                }
            }
        }
        if ($staged -and ($stages[-1].phase -ne 'recovery' -or ($stages | Where-Object result -ne 'within targets'))) {
            throw 'Incomplete or degraded experiment. Review stages.csv including recovery.'
        }
    }
    finally {
        try {
            New-Item -ItemType File -Path $stopFile -Force | Out-Null
            if (!(Wait-Job $monitor -Timeout 20)) { throw 'Resource monitor timed out.' }
            Receive-Job $monitor
        }
        finally {
            Remove-Job $monitor -Force
            Remove-Item -LiteralPath $stopFile -ErrorAction SilentlyContinue
        }
    }
    $samples = Import-Csv (Join-Path $results 'containers.csv')
    foreach ($service in 'backend','db','locust') {
        $rows = @($samples | Where-Object service -eq $service)
        if (!$rows.Count) { throw "Missing resource samples for $service." }
        $cpu = $rows | Measure-Object cpu_percent -Maximum
        $ram = $rows | Measure-Object memory_mib -Maximum
        Write-Host "$service ($($rows.Count) samples): peak CPU $($cpu.Maximum)%, peak memory $($ram.Maximum) MiB"
    }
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
