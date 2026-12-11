import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import joblib
import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC
from app.inference import NORMALIZATION, TEAM_LABELS, load_bundle, predict_request

class ModelInferenceTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(load_bundle.cache_clear)
        load_bundle.cache_clear()
        self.path = Path(self.directory.name) / "routing_linear_svc.joblib"
        pipeline = Pipeline([
            ("tfidf", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
            ("classifier", LinearSVC(random_state=42)),
        ])
        pipeline.fit(["wifi cable", "tq enrolment", "r10 paperwork", "personal coaching"],
                     sorted(TEAM_LABELS))
        self.bundle = {
            "pipeline": pipeline, "score_threshold": 0.1, "margin_threshold": 0.2,
            "triage_label": "MANUAL_TRIAGE", "normalization": NORMALIZATION,
        }
        self.metadata = self.path.with_name("experiment.json")
        self.metadata.write_text(json.dumps({"sklearn_version": sklearn.__version__}), encoding="utf-8")
        joblib.dump(self.bundle, self.path)

    def test_real_export_round_trip_and_cache(self):
        result = predict_request("wifi", "cable", self.path)
        self.assertEqual(result.label, "issd")
        with patch("app.inference.joblib.load", side_effect=AssertionError("Must use cache")):
            self.assertEqual(predict_request("wifi", "cable", self.path), result)

    def test_unknown_features_decline(self):
        result = predict_request("zzzzzz", "qqqqqq", self.path)
        self.assertIsNone(result.label)
        self.assertIn("no recognized", result.reason)

    def test_thresholds_ties_and_nonfinite_scores(self):
        classifier = self.bundle["pipeline"].named_steps["classifier"]
        cases = [([0.6, 0.2, 0.0, -0.1], "issd"),
                 ([0.05, 0.0, -0.2, -0.3], None),
                 ([0.6, 0.5, 0.0, -0.1], None),
                 ([0.6, 0.6, 0.0, -0.1], None)]
        with patch("app.inference.load_bundle", return_value=self.bundle):
            for scores, expected in cases:
                with self.subTest(scores=scores), patch.object(classifier, "decision_function", return_value=np.array([scores])):
                    self.assertEqual(predict_request("wifi", "cable", self.path).label, expected)
            with patch.object(classifier, "decision_function", return_value=np.array([[np.nan, 0, 0, 0]])):
                with self.assertRaises(ValueError):
                    predict_request("wifi", "cable", self.path)

    def test_matches_notebook_whitespace_normalization(self):
        self.assertEqual(predict_request("  WIFI\n", "  cable \t", self.path),
                         predict_request("WIFI", "cable", self.path))

    def test_infinite_threshold_declines_everything(self):
        self.bundle["score_threshold"] = float("inf")
        joblib.dump(self.bundle, self.path)
        self.assertIsNone(predict_request("wifi", "cable", self.path).label)

    def test_version_mismatch_is_rejected_before_deserialization(self):
        self.metadata.write_text('{"sklearn_version": "0.0"}', encoding="utf-8")
        with patch("app.inference.joblib.load") as loader, self.assertRaises(ValueError):
            load_bundle(str(self.path))
        loader.assert_not_called()

    def test_missing_and_corrupt_artifacts(self):
        self.path.unlink()
        with self.assertRaises(FileNotFoundError):
            load_bundle(str(self.path))
        self.path.write_bytes(b"not a model")
        with self.assertRaises(Exception):
            load_bundle(str(self.path))

    def test_invalid_export_contract(self):
        for field, value in [("triage_label", "other"), ("normalization", "other"),
                             ("margin_threshold", -1), ("score_threshold", float("nan")),
                             ("pipeline", None)]:
            with self.subTest(field=field):
                bad = dict(self.bundle, **{field: value})
                joblib.dump(bad, self.path)
                load_bundle.cache_clear()
                with self.assertRaises(ValueError):
                    load_bundle(str(self.path))


