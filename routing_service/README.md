# RightQueue prediction service

This process owns TF-IDF + LinearSVC inference and rejection thresholds. Django owns authentication, organization membership, service/team resolution, request persistence and status history. There is no shared database and no Django dependency in this service.

## Structure

- `app/inference.py`: model validation, preprocessing, scoring and rejection (moved from Django).
- `app/api.py`: authenticated HTTP contract and health/readiness endpoints.
- `run.py`: loads local `.env`, starts Waitress on localhost port 8001.
- `tests/`: inference and API tests using temporary synthetic models.
- `../models/artifacts/<version>/`: immutable trusted model exports, supplied by path; never uploaded through the API.

The service is intentionally synchronous and stateless. No queue, database, service discovery or deployment platform is required. It can run independently from Django and has its own virtual environment.

## Setup (PowerShell)

```powershell
cd D:\right-queue\routing_service
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The local integration already creates `.env` and a matching shared token in `backend/.env`. For a new environment, copy `.env.example` to `.env`, choose the model path, and set a random shared token in both services. Do not commit it. The model path must point to a trusted joblib file with `experiment.json` beside it. Joblib can execute code when loading; never accept arbitrary uploaded models.

Backend configuration:

```dotenv
ROUTING_SERVICE_URL=http://127.0.0.1:8001
ROUTING_SERVICE_TOKEN=<same-secret-as-the-service>
ROUTING_SERVICE_TIMEOUT_SECONDS=2
```

`ROUTING_ML_CONFIG` in Django keeps only the organization opt-in and label-to-service/team mappings. Model paths now belong exclusively to the prediction service. The Fontys mappings are preserved. Other organizations still use keyword routing. This service serves one Fontys-trained model: opt in other organizations only when that model and label semantics are appropriate.

## Run

Terminal 1:

```powershell
cd D:\right-queue\routing_service
.\.venv\Scripts\python.exe run.py
```

Terminal 2:

```powershell
cd D:\right-queue\backend
.\.venv\Scripts\python.exe manage.py runserver
```

Readiness check:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health/ready
```

Liveness (`/health/live`) returns 200 while the process runs. Readiness returns 200 only after the model validates and an inference probe succeeds, otherwise 503. Failed inference marks the process unready; fix the issue and restart. Missing authentication configuration fails startup. Restart workers after changing a model or configuration; no automatic newest-model selection occurs.

## HTTP contract

`POST /v1/predict`, with `Authorization: Bearer <shared-secret>`:

```json
{"title":"Wi-Fi problem","description":"My laptop cannot connect at R10."}
```

Successful prediction (scores shown only as an example):

```json
{"outcome":"ROUTE","team_label":"issd","decision_score":0.8,"margin":0.5,"reason_code":null,"model_version":"linear_svc_20261209T200456_402197Z"}
```

Rejection uses `outcome=MANUAL_TRIAGE`, a null team label, and `reason_code=LOW_CONFIDENCE` or `NO_KNOWN_FEATURES`. Scores are not probabilities. Only title/description are accepted; organization details and database IDs are not sent. The model version is the immutable artifact directory name. Title length is limited to 150 characters and the service caps request bodies at 1 MiB; oversized submissions fall back to triage in Django.

HTTP 401 means invalid service authentication; 400 means invalid input; 503 means unavailable inference. Django rejects malformed responses and unknown team labels, uses a configurable socket timeout with no retries, refuses redirects, and declines to triage on errors. The service is synchronous; the timeout is a socket timeout, not a hard end-to-end deadline. Keep it private; use TLS for cross-host communication. Public frontend clients continue to call Django only.

## Transactions and safety

Django validates the request and membership before HTTP. After prediction it opens a short transaction, refreshes the organization/membership and revalidates permissions. It resolves the configured active service and expected active default team within the same organization. Submission history precedes routing history, with `changed_by=None` for routing. Database failures roll back all submission writes. A rejected or unavailable prediction never falls through to keyword routing. No frontend or database migration changes are required.

## Tests

Microservice (no running server or database required):

```powershell
cd D:\right-queue\routing_service
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Backend focused tests (prediction service need not be running):

```powershell
cd D:\right-queue\backend
.\.venv\Scripts\python.exe manage.py test routing cases --noinput
```

Full backend verification:

```powershell
cd D:\right-queue\backend
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test --noinput
```

Tests cover actual model round trips, thresholds/ties, invalid artifacts, authentication, API validation/readiness, HTTP errors/timeouts/invalid responses, organization boundaries, membership changes during prediction, history and rollback. Existing inference tests were moved to this service; backend integration tests now patch the HTTP client boundary. Neither test suite depends on the private exported model.

Synthetic model results still require validation on real requests. scikit-learn must match the export (1.6.1 currently). Capture complete dependency versions in future exports. Performance tests should measure both the prediction endpoint and complete Django submission; an HTTP 201 alone does not prove inference was available, so inspect routing history and logs.
