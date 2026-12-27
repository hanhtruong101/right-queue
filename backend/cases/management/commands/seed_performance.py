"""Create additive, reproducible local performance fixtures without running inference."""

import os
from datetime import timedelta
from random import Random
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from cases.models import RequestStatusHistory, ServiceRequest
from organizations.models import Organization, OrganizationMembership, OrganizationMembershipRole
from routing.engine import normalize_text
from routing.models import RoutingKeyword, RoutingRule
from service_catalogue.models import Service, ServiceTeam


# Organizations, users per organization, requests per organization.
PROFILES = {"small": (1, 100, 1000), "medium": (5, 200, 2000), "large": (10, 500, 10000)}
BATCH = 500
CATALOGUE = {
    "ISSD": [("Wi-Fi", "cannot connect to the campus network"),
             ("Password", "need help resetting my account password")],
    "Student administration": [("Enrolment", "need to update my enrolment documents"),
                               ("Tuition", "have a question about my tuition fees")],
    "Study support": [("Planning", "need advice on planning my studies"),
                      ("Coaching", "would like to arrange a coaching session")],
    "Facilities": [("Heating", "want to report a heating fault"),
                   ("Access card", "need a replacement access card")],
    "Library": [("Book loan", "need to extend a book loan"),
                ("Study room", "cannot reserve a study room")],
}
S = ServiceRequest.Status
# Fifteen events per five tickets. Every path starts with submission.
PATHS = (
    (S.SUBMITTED, S.PENDING_TRIAGE),
    (S.SUBMITTED, S.QUEUED),
    (S.SUBMITTED, S.QUEUED, S.IN_PROGRESS),
    (S.SUBMITTED, S.QUEUED, S.IN_PROGRESS, S.WAITING_FOR_REQUESTER),
    (S.SUBMITTED, S.QUEUED, S.IN_PROGRESS, S.RESOLVED),
)


def check_database():
    db = connection.settings_dict
    if (connection.vendor != "postgresql" or db["NAME"] != "rightqueue_performance"
            or db["HOST"] not in ("localhost", "127.0.0.1")):
        raise CommandError("Only local PostgreSQL rightqueue_performance is allowed.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), host(inet_server_addr())")
        name, address = cursor.fetchone()
    if name != "rightqueue_performance" or address not in ("127.0.0.1", "::1"):
        raise CommandError("The actual connection is not the local performance database.")


def catalogue(org):
    services = []
    for number, (name, topics) in enumerate(CATALOGUE.items(), 1):
        team, _ = ServiceTeam.objects.get_or_create(
            organization=org, slug=f"team-{number}", name=name, is_active=True,
        )
        for topic, detail in topics:
            slug = topic.lower().replace(" ", "-")
            service, _ = Service.objects.get_or_create(
                organization=org, slug=slug, name=topic, default_team=team, is_active=True,
                defaults={"description": f"Support for {topic.lower()} enquiries."},
            )
            rule, _ = RoutingRule.objects.get_or_create(
                organization=org, name=f"Performance: {topic}", service=service,
                minimum_score=3, is_active=True,
            )
            RoutingKeyword.objects.get_or_create(
                rule=rule, phrase=normalize_text(topic), weight=4, is_active=True,
            )
            services.append((service, detail))
    return services


def requesters(org, count, password):
    User = get_user_model()
    names = [f"{org.slug}_{i:04d}" for i in range(1, count + 1)]
    users = User.objects.in_bulk(names, field_name="username")
    new = []
    for name in names:
        email = f"{name}@performance.invalid"
        if name in users:
            user = users[name]
            if user.email != email or user.is_staff or user.is_superuser or not user.is_active:
                raise CommandError(f"Account conflict for {name}. No changes committed.")
        else:
            user = User(username=name, email=email, first_name="Student", last_name=name[-4:])
            user.set_password(password)
            new.append(user)
            users[name] = user
    User.objects.bulk_create(new, batch_size=BATCH)
    if not users[names[0]].check_password(password):
        raise CommandError("Use the original LOAD_TEST_PASSWORD for the seeded accounts.")
    members = {m.user_id: m for m in org.memberships.filter(user__username__in=names)}
    missing = [OrganizationMembership(organization=org, user=u)
               for u in users.values() if u.pk not in members]
    for member in OrganizationMembership.objects.bulk_create(missing, batch_size=BATCH):
        members[member.user_id] = member
    if any(not m.is_active for m in members.values()):
        raise CommandError(f"Inactive performance membership in {org.slug}.")
    Role = OrganizationMembershipRole
    Role.objects.bulk_create(
        [Role(membership=m, role=Role.Role.REQUESTER) for m in members.values()],
        ignore_conflicts=True, batch_size=BATCH,
    )
    return [members[users[name].pk] for name in names], len(new)


def seed_batch(org, members, services, start):
    # Keep the same owners and UUIDs when growing from small to medium to large.
    rng = Random(f"{org.slug}:{start}")
    pool = members[:100] if start < 1000 else members[100:200] if start < 2000 else members
    owners = pool + rng.choices(pool, k=BATCH - len(pool))
    rng.shuffle(owners)
    paths = list(PATHS) * (BATCH // len(PATHS))
    rng.shuffle(paths)
    refs = [uuid5(NAMESPACE_URL, f"rightqueue/performance/{org.slug}/{start+i}")
            for i in range(BATCH)]
    existing = ServiceRequest.objects.in_bulk(refs, field_name="reference")
    rows = []
    for i, (ref, owner, path) in enumerate(zip(refs, owners, paths)):
        service, detail = rng.choice(services)
        location = rng.choice(("R10", "TQ", "the library", "the main building"))
        submitted = org.created_at - timedelta(minutes=rng.randint(1440, 180 * 1440))
        if ref in existing:
            if existing[ref].organization_id != org.pk or existing[ref].requester_id != owner.pk:
                raise CommandError(f"Unexpected request owner for {ref}.")
            continue
        if path[-1] == S.PENDING_TRIAGE:
            service, detail = None, "need guidance but do not know which department to contact"
        topic = service.name if service else "General enquiry"
        ticket = ServiceRequest(
            reference=ref, organization=org, requester=owner, service=service,
            assigned_team_id=service.default_team_id if service else None,
            title=f"{topic} at {location} #{start+i+1}",
            description=f"I {detail}. I am based at {location}.",
            current_status=path[-1],
        )
        rows.append((ticket, path, submitted))
    if not rows:
        return 0, 0

    ServiceRequest.objects.bulk_create([ticket for ticket, _, _ in rows])
    events, dates = [], []
    for ticket, path, submitted in rows:
        ticket.submitted_at = submitted
        for step, status in enumerate(path):
            events.append(RequestStatusHistory(
                request=ticket, from_status=path[step-1] if step else None, to_status=status,
                changed_by_id=ticket.requester_id if not step else None,
                reason=f"Synthetic performance history: {status.label}",
            ))
            dates.append(submitted + timedelta(minutes=(0, 1, 60, 480)[step]))
        ticket.updated_at = dates[-1]
    RequestStatusHistory.objects.bulk_create(events, batch_size=BATCH)
    # Django sets auto_now fields during insert. Backdate only this batch's new rows.
    for event, date in zip(events, dates):
        event.created_at = date
    ServiceRequest.objects.bulk_update(
        [ticket for ticket, _, _ in rows], ["submitted_at", "updated_at"], batch_size=BATCH,
    )
    RequestStatusHistory.objects.bulk_update(events, ["created_at"], batch_size=BATCH)
    return len(rows), len(events)


class Command(BaseCommand):
    help = "Add synthetic RightQueue data to local rightqueue_performance only."

    def add_arguments(self, parser):
        parser.add_argument("--size", choices=PROFILES, default="small")
        parser.add_argument("--dry-run", action="store_true", help="Check target and show profile without writing.")

    def handle(self, *args, **options):
        check_database()
        size = options["size"]
        n, users, tickets = PROFILES[size]
        slugs = [f"perf-{i:02d}" for i in range(1, n+1)]
        if any(slug in settings.ROUTING_ML_CONFIG for slug in slugs):
            raise CommandError("Performance organizations require keyword routing.")
        self.stdout.write(
            f"{size} target: {n} organizations, {n*users} users, {n*5} teams, "
            f"{n*10} services, {n*tickets} requests, {n*tickets*3} history entries."
        )
        if options["dry_run"]:
            self.stdout.write("Dry run: profile totals only. No changes made.")
            return
        password = os.environ.get("LOAD_TEST_PASSWORD", "")
        if not password.strip():
            raise CommandError("Load performance/.env to set LOAD_TEST_PASSWORD.")

        with transaction.atomic():
            for slug in slugs:
                self.stdout.write(f"Preparing {slug}...")
                name = f"RightQueue Performance {slug}"
                org, _ = Organization.objects.get_or_create(slug=slug, defaults={"name": name})
                if org.name != name or not org.is_active:
                    raise CommandError(f"Organization conflict for {slug}.")
                members, added = requesters(org, users, password)
                services = catalogue(org)
                requests = histories = 0
                for start in range(0, tickets, BATCH):
                    created, events = seed_batch(org, members, services, start)
                    requests += created
                    histories += events
                self.stdout.write(f"{slug}: added {added} users, {requests} requests, {histories} events.")
        self.stdout.write(self.style.SUCCESS(
            "Committed. Locust example: ORGANIZATION_SLUG=perf-01 LOAD_TEST_USERNAME=perf-01_0001"
        ))
