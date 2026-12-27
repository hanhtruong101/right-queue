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
