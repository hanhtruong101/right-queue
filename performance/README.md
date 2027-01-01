## Local Docker performance tests

Use Docker Desktop with Linux containers and a current Docker Compose v2.
Run PowerShell from the repository root. The stack is independent of the host
PostgreSQL instance, the E2E stack and performance/.env. Do not load the host
environment or run migrations manually. The default profile is small.

    $env:PERF_PROFILE = "small"
    docker compose -f compose.performance.yml up -d --build --wait
    docker compose -f compose.performance.yml ps

Open http://localhost:8089 and keep the target set to http://api:8000.
Use one user at one user/second for a one-minute smoke run. For a baseline,
use ten users at one user/second for five minutes after a fresh reset.
Do not run interactive and headless workloads simultaneously.

For a headless run instead of the dashboard, start from a stopped stack:

    $env:PERF_PROFILE = "small"
    docker compose -f compose.performance.yml build
    docker compose -f compose.performance.yml up -d --wait backend
    $run = "$env:PERF_PROFILE-baseline-$(Get-Date -Format yyyyMMdd-HHmmss)"
    docker compose -f compose.performance.yml run --rm --no-deps locust --headless -u 10 -r 1 -t 5m --html "/results/$run.html" --csv "/results/$run" --csv-full-history

Headless reports remain in performance/results on the host. Download web UI
reports before stopping the dashboard. To inspect startup or resource usage:

    docker compose -f compose.performance.yml logs --tail 100 backend
    docker compose -f compose.performance.yml stats

Stop containers while retaining the database:

    docker compose -f compose.performance.yml down

For a fresh comparison, explicitly remove this project's disposable database
volume before starting again. This deletes all tickets in the Compose database,
including those submitted during the last run. It leaves saved reports intact.

    docker compose -f compose.performance.yml down --volumes

Choose small (100 accounts), medium (1,000) or large (5,000) before starting.
Reset before changing profiles. Seeding is additive and may take time, especially
for large profiles. Requests are distributed across accounts and organizations.
The 50/30/20 workload includes writes, so retained data changes the starting point.

The test uses two Gunicorn workers, keyword routing and PostgreSQL 18. Locust
calls the API directly over HTTP. Only the dashboard is published to localhost.
The database uses loopback in the shared backend/database network namespace.
The local settings override secure cookies for HTTP only. Never deploy these
settings or disposable credentials to Azure. All containers share Docker Desktop
resources, so local measurements do not establish production capacity.

## Automated runs with resource monitoring

From the repository root, run one scenario in PowerShell with Docker Desktop running.

    ./performance/run-performance.ps1 -Test smoke -Dataset small
    ./performance/run-performance.ps1 -Test baseline -Dataset small -SampleSeconds 5

The runner creates a fresh Compose project, starts the monitor after seeding,
runs Locust and cleans up its own stack. The dashboard and direct Docker commands
above bypass this automation. Sampling defaults to five seconds (range 3 to 15).
Slow commands can extend the interval. Missing service samples fail the run.

Each performance/results/<run> folder includes the HTML report, Locust CSVs and:

* containers.csv records Docker CPU percent, memory in MiB and memory percent
  per backend, database and Locust container. CPU can exceed 100% across cores.
* database.csv records current connections, active clients and lock waiters,
  plus cumulative commits, rollbacks, row changes, buffer hits, block reads
  and deadlocks for rightqueue_performance. Subtract consecutive counter values
  and divide by elapsed seconds for rates. Row changes include all tables.

Match Unix timestamps to the nearest Locust history sample. The database samples
bracket the run and include startup and shutdown time. The first and last Docker
samples may omit Locust. Snapshots can miss brief peaks. Monitoring adds some
overhead, and the three containers share host resources. Use the same interval
across comparisons. CI and manual workflow artifacts include these files.

## Capacity and recovery (manual only)

    ./performance/run-performance.ps1 -Test stress -Dataset small
    ./performance/run-performance.ps1 -Test spike -Dataset small

Stress starts at 10 users, then targets 25, 50, 75 and 100 at 5 new users/s.
Medium and large continue to 150, 200, 300, 400 and 500. Spike goes directly
from 10 to 100 at 90 new users/s. Both finish with a return to 10 users.
Each target settles for 10 seconds before 60 seconds of measurement.

Use stages.csv alongside the resource samples. Subtract measurement_seconds
from end_unix to locate the window. Business counts and nearest-rank p95 use
responses completed during that window, excluding login and CSRF. Authentication
failures and HTTP 500s are checked even during transitions. A stage missing an
endpoint, reaching 1% failures or reaching 500 ms p95 on any business endpoint
skips further increases and attempts recovery. Early exits also cover lost
concurrency, no traffic for the first 15 seconds and at least five failures
at a rate of 5% or more. These are internal experimental limits.

A missed target marks the run unsuccessful even after successful recovery.
The runner also rejects any recorded Locust failures. Inspect the stage file
before diagnosing a failed run. Compare recovery with baseline using p95 and
throughput. Passing at the last stage only establishes the highest tested load.
Repeat a candidate load for longer before drawing sustainability conclusions.

## Separate capacity and overload experiment

    ./performance/run-performance.ps1 -Test capacity -Dataset medium

The local runner defaults capacity to medium and rejects other sizes. In the
manual GitHub workflow choose capacity and medium. No automatic CI runs use it.
Use only the isolated stack. It seeds 1,000 accounts and 10,000 requests.
Keep the same machine and sampling interval for the baseline and comparisons.

Targets: 10, 25, 50, 100, 150, 200, 300, 400 and 500 concurrent users, then 10.
After reaching a target, allow 10 seconds to settle. Measure for 60 seconds
per stage and 120 seconds in recovery. Increases after baseline use 5 users/s.
The existing stress and spike tests retain the earlier stop policy.

A business endpoint p95 of 500 ms or higher, at least 1% failed business
requests, or an HTTP 500 flags degradation. Capacity continues until the cap
or a safety condition. A 15-second rolling window with at least 20 business
responses and 10% failures for 10 consecutive seconds triggers recovery.
Other triggers include five timeouts in 15 seconds, no HTTP responses for
15 seconds, failed authentication, unavailable concurrency, missing endpoints,
or a sampled container at 90% of its Docker memory limit. This is not a host
RAM guard. Docker samples can miss short peaks. A 10-second HTTP timeout is
applied only in this scenario. A safety trigger during recovery ends the run.

Review stages.csv even on nonzero exit. A missed target remains a failed
experiment after recovery. Locust also flags individual failed requests.
Compare business_rps (completed business requests/s) with successful_rps
(successful business requests/s) and each endpoint p95. Authentication is
excluded from those rates. The first missed stage brackets a possible limit
with the preceding passing stage. Do not infer a breaking point if the test
simply reached 500. Repeat candidate loads for longer before reporting
sustainable capacity. Compare recovery with the initial 10-user stage.
