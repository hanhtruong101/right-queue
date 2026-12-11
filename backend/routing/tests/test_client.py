import json
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from django.test import SimpleTestCase, override_settings

from routing.client import NoRedirect, parse_prediction, predict_request


@override_settings(ROUTING_SERVICE_URL="http://127.0.0.1:8001", ROUTING_SERVICE_TOKEN="test-secret",
                   ROUTING_SERVICE_TIMEOUT_SECONDS=0.25)
class PredictionClientTests(SimpleTestCase):
    def setUp(self):
        self.payload = {"outcome": "ROUTE", "team_label": "issd", "decision_score": 0.8,
                        "margin": 0.5, "model_version": "test-v1"}

    def test_request_contract_and_timeout(self):
        response = MagicMock()
        response.status = 200
        response.read.return_value = json.dumps(self.payload).encode()
        with patch("routing.client.build_opener") as builder:
            builder.return_value.open.return_value.__enter__.return_value = response
            result = predict_request("Wi-Fi issue", "My laptop is offline")
        self.assertEqual(result.label, "issd")
        args, kwargs = builder.return_value.open.call_args
        self.assertEqual(args[0].full_url, "http://127.0.0.1:8001/v1/predict")
        self.assertEqual(json.loads(args[0].data), {"title": "Wi-Fi issue", "description": "My laptop is offline"})
        self.assertEqual(args[0].get_header("Authorization"), "Bearer test-secret")
        self.assertEqual(kwargs["timeout"], 0.25)
        response.read.assert_called_once_with(16385)

    def test_triage_contract(self):
        self.payload.update(outcome="MANUAL_TRIAGE", team_label=None, reason_code="LOW_CONFIDENCE")
        self.assertIsNone(parse_prediction(self.payload).label)

    def test_malformed_predictions_are_rejected(self):
        for changes in [{"team_label": "unknown"}, {"team_label": ["issd"]},
                        {"outcome": "other"}, {"decision_score": float("nan")},
                        {"decision_score": True}, {"margin": -1}, {"margin": 0},
                        {"model_version": ""}, {"model_version": None},
                        {"outcome": "MANUAL_TRIAGE"}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                parse_prediction(dict(self.payload, **changes))

    def test_invalid_json_and_oversized_response(self):
        for body in [b"not json", b"x" * 16385]:
            response = MagicMock(status=200)
            response.read.return_value = body
            with patch("routing.client.build_opener") as builder:
                builder.return_value.open.return_value.__enter__.return_value = response
                with self.assertRaises(ValueError):
                    predict_request("Title", "Description")

    def test_network_errors_propagate_to_triage_boundary_without_retries(self):
        errors = [TimeoutError(), URLError("offline"), HTTPError("url", 503, "Unavailable", {}, None)]
        for error in errors:
            with self.subTest(error=type(error).__name__), patch("routing.client.build_opener") as builder:
                builder.return_value.open.side_effect = error
                with self.assertRaises(type(error)):
                    predict_request("Title", "Description")
                self.assertEqual(builder.return_value.open.call_count, 1)

    def test_missing_authentication_configuration(self):
        with override_settings(ROUTING_SERVICE_TOKEN=""), patch("routing.client.build_opener") as builder:
            with self.assertRaises(ValueError):
                predict_request("Title", "Description")
            builder.assert_not_called()

    def test_redirect_is_not_followed(self):
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "Found", {}, "http://elsewhere"))
