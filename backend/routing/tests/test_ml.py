from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from cases.models import RequestStatusHistory, ServiceRequest
from cases.services import submit_service_request
from organizations.models import Organization, OrganizationMembership, OrganizationMembershipRole
from routing.client import ModelPrediction
from routing.models import RoutingKeyword, RoutingRule
from service_catalogue.models import Service, ServiceTeam

class MLSubmissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organization.objects.create(name="ML College", slug="ml-college")
        cls.user = get_user_model().objects.create_user(username="ml-requester")
        cls.member = OrganizationMembership.objects.create(organization=cls.org, user=cls.user)
        OrganizationMembershipRole.objects.create(membership=cls.member, role="REQUESTER")
        cls.team = ServiceTeam.objects.create(organization=cls.org, name="IT", slug="it")
        cls.service = Service.objects.create(organization=cls.org, name="Technical support", slug="tech", default_team=cls.team)

    def setUp(self):
        config = {"ml-college": {
                                "destinations": {"issd": {"service": "tech", "team": "it"}}}}
        self.settings_override = override_settings(ROUTING_ML_CONFIG=config)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.predictor = patch("routing.client.predict_request", return_value=ModelPrediction(
            "issd", 0.9, 0.6, "LinearSVC selected 'issd' (decision score 0.900, margin 0.600)."))
        self.predict = self.predictor.start()
        self.addCleanup(self.predictor.stop)

    def submit(self):
        return submit_service_request(organization=self.org, requester=self.member,
                                      title="Wireless issue", description="Wifi is down")

    def assert_triage(self, request):
        self.assertEqual(request.current_status, "PENDING_TRIAGE")
        self.assertIsNone(request.service_id)
        self.assertIsNone(request.assigned_team_id)

    def test_routes_and_preserves_history(self):
        request = self.submit()
        self.assertEqual((request.current_status, request.service_id, request.assigned_team_id),
                         ("QUEUED", self.service.pk, self.team.pk))
        first, second = request.status_history.all()
        self.assertEqual((first.from_status, first.to_status, first.changed_by), (None, "SUBMITTED", self.member))
        self.assertEqual((second.from_status, second.to_status, second.changed_by), ("SUBMITTED", "QUEUED", None))
        self.assertIn("LinearSVC", second.reason)
        self.predict.assert_called_once_with("Wireless issue", "Wifi is down")

    def test_rejection_does_not_fall_back_to_keywords(self):
        rule = RoutingRule.objects.create(organization=self.org, name="Wireless", service=self.service)
        RoutingKeyword.objects.create(rule=rule, phrase="wifi", weight=10)
        self.predict.return_value = ModelPrediction(None, 0.1, 0.0, "ML routing: uncertain or ambiguous prediction.")
        request = self.submit()
        self.assert_triage(request)
        self.assertIn("uncertain", request.status_history.last().reason)

    def test_unavailable_model_keeps_submission_with_triage_history(self):
        self.predict.side_effect = ValueError("private/path")
        with self.assertLogs("routing.services", level="ERROR"):
            request = self.submit()
        self.assert_triage(request)
        self.assertEqual(request.status_history.count(), 2)
        self.assertNotIn("private", request.status_history.last().reason)

    def test_inactive_service_or_team_is_not_used(self):
        for obj in [self.service, self.team]:
            with self.subTest(model=type(obj).__name__):
                obj.is_active = False
                obj.save()
                self.assert_triage(self.submit())
                obj.is_active = True
                obj.save()

    def test_other_organization_service_and_team_are_not_used(self):
        other = Organization.objects.create(name="Other", slug="other")
        team = ServiceTeam.objects.create(organization=other, name="IT", slug="it")
        Service.objects.create(organization=other, name="Technical support", slug="tech", default_team=team)
        self.service.is_active = False
        self.service.save()
        self.assert_triage(self.submit())
        self.service.is_active = True
        self.service.default_team = team
        self.service.save()  # Deliberately simulate a pre-existing invalid database row.
        self.assert_triage(self.submit())

    def test_changed_default_team_does_not_silently_change_model_destination(self):
        team = ServiceTeam.objects.create(organization=self.org, name="Different", slug="different")
        self.service.default_team = team
        self.service.save()
        self.assert_triage(self.submit())

    def test_missing_label_mapping_declines(self):
        self.predict.return_value = ModelPrediction("student_plus", 1, 1, "Selected Student+")
        self.assert_triage(self.submit())

    def test_organization_without_ml_config_keeps_keyword_routing(self):
        with override_settings(ROUTING_ML_CONFIG={}):
            rule = RoutingRule.objects.create(organization=self.org, name="Wireless", service=self.service)
            RoutingKeyword.objects.create(rule=rule, phrase="wifi", weight=10)
            self.assertEqual(self.submit().current_status, "QUEUED")
        self.predict.assert_not_called()

    def test_history_failure_rolls_back_complete_submission(self):
        original_save = RequestStatusHistory.save
        def fail_system_history(event, *args, **kwargs):
            if event.changed_by_id is None:
                raise RuntimeError("History failed")
            return original_save(event, *args, **kwargs)
        with patch.object(RequestStatusHistory, "save", fail_system_history), self.assertRaises(RuntimeError):
            self.submit()
        self.assertFalse(ServiceRequest.objects.exists())
        self.assertFalse(RequestStatusHistory.objects.exists())

    def test_api_ignores_protected_fields_and_routes_text(self):
        client = APIClient()
        client.force_authenticate(self.user)
        url = reverse("cases:service-request-create", kwargs={"organization_slug": self.org.slug})
        response = client.post(url, {"title": "Wireless issue", "description": "Wifi is down",
                                    "service": 9999, "assigned_team": 9999,
                                    "organization": 9999, "requester": 9999,
                                    "current_status": "RESOLVED"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["current_status"], "QUEUED")
        self.assertEqual(response.data["service"], self.service.pk)
        self.assertEqual(response.data["assigned_team"], self.team.pk)

    def test_api_uncertain_text_goes_to_triage(self):
        self.predict.return_value = ModelPrediction(None, 0, 0, "Uncertain prediction")
        client = APIClient()
        client.force_authenticate(self.user)
        url = reverse("cases:service-request-create", kwargs={"organization_slug": self.org.slug})
        response = client.post(url, {"title": "Please help", "description": "Unclear"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["current_status"], "PENDING_TRIAGE")

    def test_api_authentication_and_membership_still_required(self):
        client = APIClient()
        url = reverse("cases:service-request-create", kwargs={"organization_slug": self.org.slug})
        data = {"title": "Please help", "description": "Wifi"}
        self.assertEqual(client.post(url, data).status_code, 403)
        outsider = get_user_model().objects.create_user(username="outsider")
        client.force_authenticate(outsider)
        self.assertEqual(client.post(url, data).status_code, 403)
        self.predict.assert_not_called()
