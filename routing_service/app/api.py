"""Stateless prediction API. This application has no RightQueue database access."""
import hmac
import os
from pathlib import Path

from flask import Flask, jsonify, request

from .inference import load_bundle, predict_request


def create_app(model_path=None, token=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    model_path = model_path or os.environ.get("ROUTING_MODEL_PATH", "")
    token = token if token is not None else os.environ.get("ROUTING_SERVICE_TOKEN", "")
    if not token:
        raise ValueError("ROUTING_SERVICE_TOKEN is required.")
    ready = False
    version = Path(model_path).parent.name
    try:
        if not model_path or not version or len(version) > 100:
            raise ValueError("A versioned model path is required.")
        load_bundle(str(model_path))
        predict_request("readiness", "check", model_path)
        ready = True
    except Exception:
        app.logger.error("Routing model could not be initialized.")

    @app.get("/health/live")
    def live():
        return jsonify(status="alive")

    @app.get("/health/ready")
    def readiness():
        return jsonify(status="ready" if ready else "unavailable"), 200 if ready else 503

    @app.post("/v1/predict")
    def predict():
        nonlocal ready
        provided = request.headers.get("Authorization", "")
        if not hmac.compare_digest(provided.encode("utf-8"), ("Bearer " + token).encode("utf-8")):
            return jsonify(error="Unauthorized"), 401
        if not ready:
            return jsonify(error="Prediction unavailable"), 503
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) != {"title", "description"}:
            return jsonify(error="Provide only title and description"), 400
        if any(not isinstance(data[key], str) or not data[key].strip() for key in data):
            return jsonify(error="Title and description must be nonempty strings"), 400
        if len(data["title"]) > 150:
            return jsonify(error="Title is too long"), 400
        try:
            prediction = predict_request(data["title"], data["description"], model_path)
        except Exception:
            ready = False
            app.logger.error("Routing inference failed; restart after resolving the model issue.")
            return jsonify(error="Prediction unavailable"), 503
        return jsonify(
            outcome="ROUTE" if prediction.label else "MANUAL_TRIAGE",
            team_label=prediction.label,
            decision_score=prediction.score,
            margin=prediction.margin,
            reason_code=None if prediction.label else (
                "NO_KNOWN_FEATURES" if "no recognized" in prediction.reason else "LOW_CONFIDENCE"
            ),
            model_version=version,
        )

    return app
