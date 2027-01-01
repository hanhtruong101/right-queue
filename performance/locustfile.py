"""Single-process Locust workload for the seed_performance profiles."""

import logging
import os
import random
from collections import deque

from locust import HttpUser, between, events, tag, task
from locust.exception import StopTest, StopUser
from locust.runners import LocalRunner

if os.getenv("PERF_SCENARIO") in ("stress", "spike", "capacity"):
    from capacity_shape import CapacityShape as CapacityShape


# Organization count and accounts per organization from seed_performance.
PROFILES = {"small": (1, 100), "medium": (5, 200), "large": (10, 500)}
accounts = deque()


@events.test_start.add_listener
def prepare_accounts(environment, **kwargs):
    profile = os.getenv("PERF_PROFILE", "small").strip().lower()
    runner = environment.runner
    if not isinstance(runner, LocalRunner):
        environment.process_exit_code = 1
        raise StopTest("Use a single Locust process to avoid duplicate accounts across workers.")
    if profile not in PROFILES or not os.getenv("LOAD_TEST_PASSWORD", "").strip():
        environment.process_exit_code = 1
        raise StopTest("Set LOAD_TEST_PASSWORD and choose PERF_PROFILE small, medium or large.")

    organizations, users = PROFILES[profile]
    accounts.clear()
    # Interleave organizations even when running only a few concurrent users.
    for user in range(1, users + 1):
        for org in range(1, organizations + 1):
            slug = f"perf-{org:02d}"
            accounts.append((slug, f"{slug}_{user:04d}"))
    if runner.target_user_count > len(accounts):
        environment.process_exit_code = 1
        raise StopTest(f"{profile} supports at most {len(accounts)} distinct concurrent accounts.")
    logging.info("Profile %s: %d accounts across %d organizations", profile, len(accounts), organizations)


class RightQueueRequester(HttpUser):
    wait_time = between(1, 3)
    account = None
    request_options = {"timeout": 10} if os.getenv("PERF_SCENARIO") == "capacity" else {}

    def on_start(self):
        if not accounts:
            # Also guard against increasing the target mid-run in the web UI.
            self.environment.process_exit_code = 1
            raise StopUser("No free seeded accounts. Reduce concurrency or use a larger profile.")
        self.account = accounts.popleft()
        self.organization_slug, username = self.account
        self.base_path = f"/api/organizations/{self.organization_slug}"
        token = self._get_csrf_token()
        with self.client.post(
            "/api/auth/login/",
            json={"username": username, "password": os.environ["LOAD_TEST_PASSWORD"]},
            headers={"X-CSRFToken": token},
            name="POST /api/auth/login/",
            catch_response=True, **self.request_options,
        ) as response:
            user = self._read_json(response, dict)
            if user is None:
                raise StopUser("Login failed. Check the seed profile and password.")
            memberships = user.get("memberships")
            if user.get("username") != username or not isinstance(memberships, list) or not any(
                isinstance(m, dict) and m.get("organization_slug") == self.organization_slug
                and "REQUESTER" in (m.get("roles") or [])
                for m in memberships
            ):
                response.failure("Unexpected user or missing requester membership.")
                raise StopUser("Invalid synthetic account.")

        # Django rotates the CSRF token during login.
        self.csrf_token = self._get_csrf_token()
        # Guarantee endpoint coverage even in a short smoke run.
        if os.getenv("PERF_SMOKE") == "1":
            self.list_services()
            self.submit_request()
            self.list_my_requests()

    def on_stop(self):
        if self.account is not None:
            accounts.append(self.account)
            self.account = None

    @staticmethod
    def _read_json(response, expected_type, status=200):
        if response.status_code != status:
            response.failure(f"Expected HTTP {status}, received {response.status_code}.")
            return None
        try:
            data = response.json()
        except ValueError:
            response.failure("Response is not valid JSON.")
            return None
        if not isinstance(data, expected_type):
            response.failure(f"Expected a JSON {expected_type.__name__}.")
            return None
        return data

    def _get_csrf_token(self):
        with self.client.get(
            "/api/auth/csrf/", name="GET /api/auth/csrf/", catch_response=True, **self.request_options,
        ) as response:
            data = self._read_json(response, dict)
            if data is None:
                raise StopUser("CSRF retrieval failed.")
            if not data.get("csrf_token"):
                response.failure("Missing CSRF token.")
                raise StopUser("Missing CSRF token.")
            return data["csrf_token"]

    def _list(self, resource):
        with self.client.get(
            f"{self.base_path}/{resource}/",
            name=f"GET /api/organizations/:slug/{resource}/",
            catch_response=True, **self.request_options,
        ) as response:
            self._read_json(response, list)

    @task(5)
    def list_my_requests(self):
        self._list("requests")

    @task(3)
    def list_services(self):
        self._list("services")

    @tag("routing")
    @task(2)
    def submit_request(self):
        title, description = random.choice([
            (
                "Wi-Fi connection problem",
                "My laptop cannot connect to the campus Wi-Fi at R10.",
            ),
            (
                "Enrolment documents at TQ",
                "I use the TQ desk and need help with enrolment paperwork.",
            ),
            (
                "Study administration at R10",
                "I use the R10 desk and have a question about tuition fees.",
            ),
            (
                "Help planning my studies",
                "I struggle with procrastination and need personal support.",
            ),
            (
                "Not sure who to ask",
                "I need help but cannot explain the problem yet.",
            ),
        ])

        with self.client.post(
            f"{self.base_path}/requests/",
            json={"title": title, "description": description},
            headers={"X-CSRFToken": self.csrf_token},
            name="POST /requests/ — submission and routing",
            catch_response=True, **self.request_options,
        ) as response:
            data = self._read_json(response, dict, status=201)
            if data is None:
                return
            if not data.get("reference") or data.get("title") != title:
                response.failure("Missing ticket reference or incorrect title.")
                return

            status = data.get("current_status")
            service = data.get("service")
            team = data.get("assigned_team")

            if status == "QUEUED":
                if service is None or team is None:
                    response.failure("Queued request has no service or team")
            elif status == "PENDING_TRIAGE":
                if service is not None or team is not None:
                    response.failure("Triage request has an assigned destination")
            else:
                response.failure(f"Unexpected routing status: {status}")