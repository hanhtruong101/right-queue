from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase, override_settings
from cases.models import ServiceRequest, RequestStatusHistory
from cases.services import submit_service_request
from organizations.models import Organization, OrganizationMembership, OrganizationMembershipRole
from routing.client import ModelPrediction


@override_settings(ROUTING_ML_CONFIG={"college": {"destinations": {}}})
class SubmissionBoundaryTests(TransactionTestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="College", slug="college")
        user = get_user_model().objects.create_user(username="requester")
        self.member = OrganizationMembership.objects.create(organization=self.org, user=user)
        OrganizationMembershipRole.objects.create(membership=self.member, role="REQUESTER")

    def submit(self):
        return submit_service_request(organization=self.org, requester=self.member,
                                      title="Wireless issue", description="Wifi is down")

    def test_network_call_is_before_transaction_and_writes(self):
        def prediction(*args):
            self.assertFalse(connection.in_atomic_block)
            self.assertFalse(ServiceRequest.objects.exists())
            return ModelPrediction(None, 0, 0, "Uncertain prediction")
        with patch("routing.client.predict_request", side_effect=prediction):
            request = self.submit()
        self.assertEqual(request.current_status, "PENDING_TRIAGE")
        self.assertEqual(request.status_history.count(), 2)

    def test_membership_revoked_during_prediction_is_rechecked(self):
        def prediction(*args):
            OrganizationMembership.objects.filter(pk=self.member.pk).update(is_active=False)
            return ModelPrediction("issd", 1, 1, "Selected ISSD")
        with patch("routing.client.predict_request", side_effect=prediction), self.assertRaises(ValidationError):
            self.submit()
        self.assertFalse(ServiceRequest.objects.exists())
        self.assertFalse(RequestStatusHistory.objects.exists())

    def test_organization_disabled_during_prediction_is_rechecked(self):
        def prediction(*args):
            Organization.objects.filter(pk=self.org.pk).update(is_active=False)
            return ModelPrediction("issd", 1, 1, "Selected ISSD")
        with patch("routing.client.predict_request", side_effect=prediction), self.assertRaises(ValidationError):
            self.submit()
        self.assertFalse(ServiceRequest.objects.exists())

    def test_service_timeout_preserves_submission_and_triage(self):
        with patch("routing.client.predict_request", side_effect=TimeoutError), self.assertLogs("routing.services", level="ERROR"):
            request = self.submit()
        self.assertEqual(request.current_status, "PENDING_TRIAGE")
        self.assertIsNone(request.service_id)
        first, second = request.status_history.all()
        self.assertEqual((first.to_status, second.to_status), ("SUBMITTED", "PENDING_TRIAGE"))
        self.assertIsNone(second.changed_by_id)
