import json
import math
import re
import warnings
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.exceptions import InconsistentVersionWarning
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC


TEAM_LABELS = frozenset({
    "issd", "student_desk_fontys_ict", "student_desk_fontys_r10", "student_plus",
})
NORMALIZATION = "join title and description; collapse whitespace"


@dataclass(frozen=True)
class ModelPrediction:
    label: str | None
    score: float
    margin: float
    reason: str


@lru_cache(maxsize=4)
def load_bundle(model_path):
    """Load once per worker. Use a new versioned path and restart to replace it.

    Only server-controlled paths are accepted by the calling service. Joblib
    artifacts are executable pickle data and must come from a trusted source.
    """
    path = Path(model_path)
    metadata = json.loads(path.with_name("experiment.json").read_text(encoding="utf-8"))
    if metadata.get("sklearn_version") != sklearn.__version__:
        raise ValueError("The model and runtime scikit-learn versions must match.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", InconsistentVersionWarning)
        bundle = joblib.load(path)
    if not isinstance(bundle, dict):
        raise ValueError("Expected a routing model bundle.")
    pipeline = bundle.get("pipeline")
    if not isinstance(pipeline, Pipeline) or list(pipeline.named_steps) != ["tfidf", "classifier"]:
        raise ValueError("Expected the TF-IDF and LinearSVC pipeline.")
    if not isinstance(pipeline.named_steps["tfidf"], TfidfVectorizer):
        raise ValueError("Unsupported text preprocessing.")
    classifier = pipeline.named_steps["classifier"]
    if not isinstance(classifier, LinearSVC) or set(classifier.classes_) != TEAM_LABELS:
        raise ValueError("Unsupported classifier or routing labels.")
    if bundle.get("triage_label") != "MANUAL_TRIAGE" or bundle.get("normalization") != NORMALIZATION:
        raise ValueError("Unsupported routing export contract.")
    score = float(bundle["score_threshold"])
    margin = float(bundle["margin_threshold"])
    # Infinity is a valid notebook export: it deliberately declines everything.
    if math.isnan(score) or math.isnan(margin) or margin < 0:
        raise ValueError("Invalid rejection thresholds.")
    return bundle


def predict_request(title, description, model_path):
    """Apply exactly the notebook's normalization and rejection policy."""
    bundle = load_bundle(str(model_path))
    pipeline = bundle["pipeline"]
    text = re.sub(r"\s+", " ", title + " " + description).strip()
    vectors = pipeline.named_steps["tfidf"].transform([text])
    if vectors.getnnz() == 0:
        return ModelPrediction(None, 0.0, 0.0, "ML routing: no recognized text features.")
    classifier = pipeline.named_steps["classifier"]
    scores = np.asarray(classifier.decision_function(vectors))
    if scores.shape != (1, 4) or not np.isfinite(scores).all():
        raise ValueError("Invalid model decision scores.")
    order = np.argsort(scores[0])
    highest = float(scores[0, order[-1]])
    gap = highest - float(scores[0, order[-2]])
    if gap <= 0 or highest < bundle["score_threshold"] or gap < bundle["margin_threshold"]:
        return ModelPrediction(None, highest, gap, "ML routing: uncertain or ambiguous prediction.")
    label = str(classifier.classes_[order[-1]])
    return ModelPrediction(
        label, highest, gap,
        f"LinearSVC selected '{label}' (decision score {highest:.3f}, margin {gap:.3f}).",
    )
