import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from cases.models import ServiceRequest
from organizations.models import Organization, OrganizationMembership, OrganizationMembershipRole
from routing.engine import normalize_text, select_decision
from routing.models import RoutingKeyword, RoutingRule
from routing.services import _candidates
from service_catalogue.models import Service, ServiceTeam


ORG_SLUG = "fontys-e2e"


def require_local_database():
    db = connection.settings_dict
    if (
        connection.vendor != "postgresql"
        or db["HOST"] not in ("localhost", "127.0.0.1")
        or db["NAME"] != "rightqueue_e2e"
    ):
        raise CommandError("Only local PostgreSQL database rightqueue_e2e is allowed.")

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), host(inet_server_addr())")
        name, address = cursor.fetchone()
    if name != "rightqueue_e2e" or address not in ("127.0.0.1", "::1"):
        raise CommandError("The connected database is not the local E2E database.")


class Command(BaseCommand):
    help = "Prepare the local requester and Wi-Fi route for Playwright."

    def handle(self, *args, **options):
        require_local_database()
        password = os.environ.get("E2E_REQUESTER_PASSWORD", "")
        if not password.strip():
            raise CommandError("Set E2E_REQUESTER_PASSWORD before seeding.")
        if ORG_SLUG in settings.ROUTING_ML_CONFIG:
            raise CommandError("Remove fontys-e2e from ROUTING_ML_CONFIG to use keyword routing.")

        with transaction.atomic():
            org, _ = Organization.objects.update_or_create(
                slug=ORG_SLUG, defaults={"name": "Fontys E2E", "is_active": True}
            )
            requester = self.seed_requester(org, password)
            self.seed_route(org)
            self.seed_history(org, requester)

        self.stdout.write(self.style.SUCCESS("Ready: e2e_requester in fontys-e2e, Wi-Fi -> ISSD."))

    def seed_requester(self, org, password):
        user, _ = get_user_model().objects.get_or_create(username="e2e_requester")
        if user.is_staff or user.is_superuser:
            raise CommandError("Refusing to change a privileged account.")
        user.is_active = True
        if not user.check_password(password):
            user.set_password(password)
        user.save(update_fields=["password", "is_active"])

        return self.membership(org, user)

    def membership(self, org, user):
        membership, _ = OrganizationMembership.objects.update_or_create(
            organization=org, user=user, defaults={"is_active": True}
        )
        OrganizationMembershipRole.objects.get_or_create(
            membership=membership, role=OrganizationMembershipRole.Role.REQUESTER
        )

        return membership

    def seed_history(self, org, requester):
        second, _ = Organization.objects.update_or_create(
            slug="campus-e2e", defaults={"name": "Campus E2E", "is_active": True}
        )
        restricted, _ = Organization.objects.update_or_create(
            slug="restricted-e2e", defaults={"name": "Restricted E2E", "is_active": True}
        )
        if OrganizationMembership.objects.filter(
            organization=restricted, user=requester.user, is_active=True
        ).exists():
            raise CommandError("The E2E requester must not have access to restricted-e2e.")

        other, created = get_user_model().objects.get_or_create(username="e2e_other_requester")
        if created:
            other.set_unusable_password()
            other.save(update_fields=["password"])
        elif other.is_staff or other.is_superuser or other.has_usable_password():
            raise CommandError("Cannot reuse an existing login as the history fixture.")

        for member, title in (
            (requester, "E2E Fontys personal ticket"),
            (self.membership(org, other), "E2E Fontys private ticket"),
            (self.membership(second, requester.user), "E2E Campus personal ticket"),
        ):
            ServiceRequest.objects.get_or_create(
                organization=member.organization, requester=member, title=title,
                defaults={"description": "Example request for history visibility checks."},
            )

    def seed_route(self, org):
        team, _ = ServiceTeam.objects.update_or_create(
            organization=org, slug="issd", defaults={"name": "ISSD", "is_active": True}
        )
        service, _ = Service.objects.update_or_create(
            organization=org, slug="wifi",
            defaults={"name": "Wi-Fi support", "default_team": team, "is_active": True},
        )
        rule, _ = RoutingRule.objects.update_or_create(
            organization=org, name="E2E Wi-Fi",
            defaults={"service": service, "minimum_score": 3, "is_active": True},
        )
        RoutingKeyword.objects.update_or_create(
            rule=rule, phrase=normalize_text("Wi-Fi"), defaults={"weight": 4, "is_active": True}
        )

        # Roll back instead of disabling existing rules if another route competes.
        decision = select_decision(
            "Wi-Fi", "I cannot connect to the campus network.", _candidates(org.pk)
        )
        if decision.rule_id != rule.pk:
            raise CommandError("The Wi-Fi rule is not the unique winner. Seed rolled back.")
