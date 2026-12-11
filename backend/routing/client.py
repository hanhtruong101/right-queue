"""Internal prediction API adapter. No model dependencies or database access."""
import json
import math
from dataclasses import dataclass
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings


TEAM_LABELS = {"issd", "student_desk_fontys_ict", "student_desk_fontys_r10", "student_plus"}


@dataclass(frozen=True)
class ModelPrediction:
    label: str | None
    score: float
    margin: float
    reason: str


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_prediction(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid prediction response.")
    version = data.get("model_version")
    if not isinstance(version, str) or not version or len(version) > 100:
        raise ValueError("Missing model version.")
    score, margin = data.get("decision_score"), data.get("margin")
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in (score, margin)) or margin < 0:
        raise ValueError("Invalid prediction scores.")
    outcome, label = data.get("outcome"), data.get("team_label")
    if outcome == "MANUAL_TRIAGE" and label is None:
        if data.get("reason_code") not in {"LOW_CONFIDENCE", "NO_KNOWN_FEATURES"}:
            raise ValueError("Invalid rejection reason.")
        return ModelPrediction(None, score, margin, "ML routing: uncertain or unrecognized request.")
    if outcome != "ROUTE" or not isinstance(label, str) or label not in TEAM_LABELS or margin <= 0:
        raise ValueError("Invalid routing outcome.")
    return ModelPrediction(label, score, margin,
        f"LinearSVC selected '{label}' (decision score {score:.3f}, margin {margin:.3f}; model {version}).")


def predict_request(title, description):
    token = settings.ROUTING_SERVICE_TOKEN
    timeout = settings.ROUTING_SERVICE_TIMEOUT_SECONDS
    if not token or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Prediction service is not configured.")
    request = Request(
        settings.ROUTING_SERVICE_URL.rstrip("/") + "/v1/predict",
        data=json.dumps({"title": title, "description": description}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
        method="POST",
    )
    # Do not forward the shared token to a redirected destination. No retries:
    # a failed call should return the requester to manual triage promptly.
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        if response.status != 200:
            raise ValueError("Prediction service returned an unexpected status.")
        body = response.read(16385)
        if len(body) > 16384:
            raise ValueError("Prediction response is too large.")
    return parse_prediction(json.loads(body))
