import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import joblib
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC

from app.api import create_app
from app.inference import NORMALIZATION, TEAM_LABELS, load_bundle


class PredictionAPITests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(load_bundle.cache_clear)
        self.path = Path(directory.name) / "model.joblib"
        pipeline = Pipeline([("tfidf", TfidfVectorizer()), ("classifier", LinearSVC(random_state=42))])
        pipeline.fit(["wifi cable", "tq enrolment", "r10 paperwork", "personal coaching"], sorted(TEAM_LABELS))
        joblib.dump({"pipeline": pipeline, "score_threshold": 0.1, "margin_threshold": 0.2,
                     "triage_label": "MANUAL_TRIAGE", "normalization": NORMALIZATION}, self.path)
        self.path.with_name("experiment.json").write_text(json.dumps({"sklearn_version": sklearn.__version__}))
        self.app = create_app(str(self.path), "test-secret")
        self.client = self.app.test_client()
        self.headers = {"Authorization": "Bearer test-secret"}

    def test_prediction_with_actual_model(self):
        response = self.client.post("/v1/predict", json={"title": "wifi", "description": "cable"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual((data["outcome"], data["team_label"]), ("ROUTE", "issd"))
        self.assertEqual(data["model_version"], self.path.parent.name)
        self.assertGreater(data["margin"], 0)
        self.assertNotIn("service_id", data)

    def test_unknown_text_returns_triage(self):
        response = self.client.post("/v1/predict", json={"title": "zzzz", "description": "qqqq"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["outcome"], "MANUAL_TRIAGE")
        self.assertIsNone(response.json["team_label"])

    def test_token_is_required(self):
        for token in [None, "Bearer incorrect"]:
            response = self.client.post("/v1/predict", json={"title": "wifi", "description": "cable"},
                                        headers={} if token is None else {"Authorization": token})
            self.assertEqual(response.status_code, 401)

    def test_input_validation(self):
        for data in [{}, [], {"title": "wifi", "description": ""}, {"title": 2, "description": "cable"},
                     {"title": "x" * 151, "description": "cable"},
                     {"title": "wifi", "description": "cable", "organization": 1}]:
            with self.subTest(data=data):
                self.assertEqual(self.client.post("/v1/predict", json=data, headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post("/v1/predict", data="bad json", content_type="application/json", headers=self.headers).status_code, 400)

    def test_oversized_body_is_rejected(self):
        response = self.client.post("/v1/predict", json={"title": "wifi", "description": "x" * (1024 * 1024)}, headers=self.headers)
        self.assertEqual(response.status_code, 413)

    def test_health_and_unavailable_model(self):
        self.assertEqual(self.client.get("/health/live").status_code, 200)
        self.assertEqual(self.client.get("/health/ready").status_code, 200)
        with self.assertLogs(self.app.logger.name, level="ERROR"):
            unavailable = create_app(str(self.path.with_name("missing.joblib")), "test-secret").test_client()
        self.assertEqual(unavailable.get("/health/live").status_code, 200)
        self.assertEqual(unavailable.get("/health/ready").status_code, 503)
        self.assertEqual(unavailable.post("/v1/predict", json={"title": "wifi", "description": "cable"}, headers=self.headers).status_code, 503)

    def test_inference_error_is_generic_and_marks_unready(self):
        with patch("app.api.predict_request", side_effect=ValueError("private/path")), self.assertLogs(self.app.logger.name, level="ERROR"):
            response = self.client.post("/v1/predict", json={"title": "wifi", "description": "cable"}, headers=self.headers)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.get_data(as_text=True))
        self.assertEqual(self.client.get("/health/ready").status_code, 503)

    def test_missing_service_token_fails_startup(self):
        with self.assertRaises(ValueError):
            create_app(str(self.path), "")
