import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch

from cases.models import RequestStatusHistory, ServiceRequest

from service_catalogue.models import Service

from .engine import Candidate, RoutingDecision, select_decision
from .models import RoutingKeyword, RoutingRule


logger = logging.getLogger(__name__)


def _candidates(organization_id):
    rules = RoutingRule.objects.filter(
        organization_id=organization_id, is_active=True,
        service__organization_id=organization_id, service__is_active=True,
        service__default_team__organization_id=organization_id, service__default_team__is_active=True,
    ).select_related("service__default_team").prefetch_related(
        Prefetch("keywords", queryset=RoutingKeyword.objects.filter(is_active=True), to_attr="active_keywords")
    )
    for rule in rules:
        yield Candidate(
            rule.pk, rule.name, rule.service_id, rule.service.default_team_id, rule.minimum_score,
            tuple((keyword.phrase, keyword.weight) for keyword in rule.active_keywords),
        )


def prepare_prediction(organization, title, description):
    """Perform remote inference before opening the submission transaction."""
    if organization.slug not in settings.ROUTING_ML_CONFIG:
        return None
    from .client import ModelPrediction, predict_request

    try:
        return predict_request(title, description)
    except Exception:
        logger.error("Prediction service unavailable for organization %s", organization.pk)
        return ModelPrediction(None, 0, 0, "ML routing unavailable; manual review required.")


def _ml_decision(service_request, config, prediction):
    def triage(reason):
        return RoutingDecision(None, None, ServiceRequest.Status.PENDING_TRIAGE, None, 0, reason)

    if prediction is None:
        return triage("ML routing unavailable; manual review required.")
    if prediction.label is None:
        return triage(prediction.reason)
    target = config.get("destinations", {}).get(prediction.label)
    if not isinstance(target, dict) or not target.get("service") or not target.get("team"):
        return triage("ML routing: no configured destination for the predicted team.")

    service = Service.objects.filter(
        organization_id=service_request.organization_id,
        slug=target["service"], is_active=True,
        default_team__organization_id=service_request.organization_id,
        default_team__slug=target["team"], default_team__is_active=True,
    ).first()
    if service is None:
        return triage("ML routing: configured service or team is unavailable.")
    return RoutingDecision(
        service.pk, service.default_team_id, ServiceRequest.Status.QUEUED,
        None, prediction.score, prediction.reason,
    )


@transaction.atomic
def route_service_request(service_request, *, prediction=None):
    """Apply initial routing to a newly submitted request, including its history."""
    if service_request.current_status != ServiceRequest.Status.SUBMITTED:
        raise ValidationError("Initial routing requires a submitted request.")
    configurations = settings.ROUTING_ML_CONFIG
    organization_slug = service_request.organization.slug
    if organization_slug in configurations:
        decision = _ml_decision(service_request, configurations[organization_slug], prediction)
    else:
        decision = select_decision(
            service_request.title, service_request.description, _candidates(service_request.organization_id)
        )
    service_request.service_id = decision.service_id
    service_request.assigned_team_id = decision.team_id
    service_request.current_status = decision.status
    service_request.full_clean()
    service_request.save(update_fields=["service", "assigned_team", "current_status", "updated_at"])

    event = RequestStatusHistory(
        request=service_request, from_status=ServiceRequest.Status.SUBMITTED, to_status=decision.status,
        changed_by=None, reason=decision.reason,
    )
    event.full_clean()
    event.save()
    return service_request
