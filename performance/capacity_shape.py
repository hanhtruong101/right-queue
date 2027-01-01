"""Bounded local Locust experiments. Only loaded by the stress, capacity and spike runner."""
import csv
import logging
import math
import os
import time
from collections import defaultdict, deque
from pathlib import Path

from requests.exceptions import Timeout

from locust import LoadTestShape, events


class CapacityShape(LoadTestShape):
    def __init__(self):
        super().__init__()
        spike = os.environ["PERF_SCENARIO"] == "spike"
        levels = [100] if spike else [25, 50, 75, 100]
        if not spike and os.environ["PERF_PROFILE"] != "small":
            levels.extend([150, 200, 300, 400, 500])
        self.stages = [("baseline", 10, 2)]
        self.stages.extend(("spike" if spike else "stress", n, 90 if spike else 5) for n in levels)
        self.stages.append(("recovery", 10, 100))
        self.capacity = os.environ["PERF_SCENARIO"] == "capacity"
        if self.capacity:
            if os.environ["PERF_PROFILE"] != "medium":
                raise ValueError("Capacity requires the medium dataset.")
            self.stages = [("baseline", 10, 2)]
            self.stages.extend(("capacity", n, 5) for n in (25, 50, 100, 150, 200, 300, 400, 500))
            self.stages.append(("recovery", 10, 100))
        self.output = os.environ["PERF_STAGE_FILE"]
        self.stage = None
        self.failed = False
        events.request.add_listener(self.record)

    def record(self, name, response_time, exception, response=None, **kwargs):
        if not self.stage:
            return
        if self.capacity:
            now = self.get_run_time()
            if getattr(response, "status_code", 0):
                self.last_response = now
            if isinstance(getattr(response, "error", None), Timeout) or isinstance(exception, Timeout):
                self.timeouts.append(now)
        if getattr(response, "status_code", None) == 500:
            self.server_errors += 1
        if "/auth/" in name:
            self.auth_failures += int(exception is not None)
            return
        if self.capacity:
            self.window.append((now, exception is not None))
        if self.start is None:
            return
        self.times[name].append(response_time)
        self.failures += int(exception is not None)

    def advance(self, now):
        self.stage, self.target, self.rate = self.stages.pop(0)
        self.recovery_wall = time.time()
        self.entered = self.last_response = now
        self.window = deque()
        self.timeouts = deque()
        self.breach_since = None
        self.ready = self.start = None
        self.times = defaultdict(list)
        self.failures = self.auth_failures = self.server_errors = 0
        logging.info("Starting %s: %s users", self.stage, self.target)
        return self.target, self.rate

    def finish(self, now, reason):
        elapsed = now - self.start if self.start is not None else 0
        count = sum(map(len, self.times.values()))
        pct = 100 * self.failures / count if count else None
        p95 = {key: sorted(values)[math.ceil(len(values) * .95) - 1]
               for key, values in self.times.items()}
        stop_increasing = bool(reason)
        if not reason:
            if len(p95) < 3:
                reason = "incomplete endpoint samples"
                stop_increasing = True
            elif self.server_errors:
                reason = "HTTP 500 observed"
            elif pct >= 1:
                reason = "failure rate >= 1%"
            elif max(p95.values()) >= 500:
                reason = "endpoint p95 >= 500 ms"
        row = {
            "phase": self.stage, "target_users": self.target,
            "actual_users": self.get_current_user_count(),
            "end_unix": int(time.time()), "measurement_seconds": round(elapsed, 2),
            "requests": count, "failures": self.failures,
            "failure_percent": round(pct, 3) if count else "",
            "business_rps": round(count / elapsed, 2) if elapsed else "",
            "successful_rps": round((count - self.failures) / elapsed, 2) if elapsed else "",
            "auth_failures": self.auth_failures, "http_500": self.server_errors,
            "result": reason or "within targets",
        }
        for label, fragment in (("history", ":slug/requests/"), ("services", ":slug/services/"),
                                ("submit", "POST /requests/")):
            key = next((name for name in p95 if fragment in name), None)
            row[label + "_count"] = len(self.times.get(key, []))
            row[label + "_p95_ms"] = round(p95[key], 2) if key else ""
        with open(self.output, "a", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=row)
            if stream.tell() == 0:
                writer.writeheader()
            writer.writerow(row)
        logging.info("Stage results: %s", row)
        if reason:
            self.failed = True
            if stop_increasing or not self.capacity:
                self.stages = [s for s in self.stages if s[0] == "recovery"]
        if self.stages:
            return self.advance(now)
        if self.failed:
            self.runner.environment.process_exit_code = 1
        self.stage = None
        return None

    def safety_limit(self, now):
        # Include ramp-up traffic in safety decisions, but not in timed endpoint metrics.
        flag = Path(self.output).with_name("memory-pressure.txt")
        if flag.exists() and (self.stage != "recovery" or flag.stat().st_mtime >= self.recovery_wall):
            return "container memory >= 90%"
        if now - self.last_response >= 15:
            return "no HTTP responses for 15s"
        while self.timeouts and self.timeouts[0] < now - 15:
            self.timeouts.popleft()
        if len(self.timeouts) >= 5:
            return "five timeouts in 15s"
        while self.window and self.window[0][0] < now - 15:
            self.window.popleft()
        failures = sum(failed for _, failed in self.window)
        if len(self.window) >= 20 and failures >= .10 * len(self.window):
            if self.breach_since is None:
                self.breach_since = now
            if now - self.breach_since >= 10:
                return "sustained failure rate >= 10%"
        else:
            self.breach_since = None
        return None

    def tick(self):
        now = self.get_run_time()
        if self.stage is None:
            return self.advance(now)
        if self.capacity:
            reason = self.safety_limit(now)
            if reason:
                return self.finish(now, reason)
        if self.auth_failures or (self.server_errors and not self.capacity):
            return self.finish(now, "authentication failure or HTTP 500")
        if self.get_current_user_count() != self.target:
            if self.start is not None or now - self.entered >= 60:
                return self.finish(now, "target concurrency unavailable")
            self.ready = None
        elif self.ready is None:
            self.ready = now
        elif self.start is None and now - self.ready >= 10:
            self.start = now
        elif self.start is not None:
            if now - self.start >= 15 and not self.times:
                return self.finish(now, "no business responses")
            if not self.capacity and self.failures >= 5 and self.failures >= .05 * sum(map(len, self.times.values())):
                return self.finish(now, "high failure rate")
            duration = 120 if self.capacity and self.stage == "recovery" else 60
            if now - self.start >= duration:
                return self.finish(now, "")
        return self.target, self.rate
