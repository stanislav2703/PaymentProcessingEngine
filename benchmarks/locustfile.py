import json
import os
from itertools import count
from uuid import uuid4

from locust import HttpUser, between, events, task

KEYS = count()
PAIRS = json.loads(os.environ["PPE_BENCH_PAIRS"])
HEADERS = json.loads(os.environ["PPE_BENCH_HEADERS"])


@events.quitting.add_listener
def save_final_statistics(environment, **kwargs):
    path = os.environ.get("PPE_BENCH_FINAL")
    if not path:
        return
    total = environment.stats.total
    result = {
        "requests": total.num_requests,
        "requests_per_second": total.total_rps,
        "p50_ms": total.get_response_time_percentile(0.5) or 0,
        "p95_ms": total.get_response_time_percentile(0.95) or 0,
        "p99_ms": total.get_response_time_percentile(0.99) or 0,
        "infrastructure_failures": total.num_failures,
        "business_rejections": sum(
            item.num_requests
            for item in environment.stats.entries.values()
            if item.name.endswith(" [business rejection]")
        ),
    }
    with open(path, "w", encoding="utf-8") as file:
        json.dump(result, file, indent=2)


class Operator(HttpUser):
    wait_time = between(0.005, 0.02)

    def on_start(self):
        self.source, self.target = PAIRS[next(KEYS) % len(PAIRS)]

    def operation(self, path, body=None, name=None):
        with self.client.post(
            "/api/v1" + path,
            name=name or path,
            json=body,
            headers={**HEADERS, "Idempotency-Key": uuid4().hex},
            catch_response=True,
        ) as response:
            if response.status_code in {409, 422}:
                response.request_meta["name"] += " [business rejection]"
                response.success()
                return None
            if not response.ok:
                return None
            return response.json()

    def movement(self, source, target):
        return {"source_account_id": source, "destination_account_id": target, "amount": "1"}

    @task(3)
    def transfer(self):
        if self.operation("/transfers", self.movement(self.source, self.target)):
            self.operation("/transfers", self.movement(self.target, self.source))

    @task(1)
    def payment(self):
        authorized = self.operation("/payments", self.movement(self.source, self.target))
        if authorized is None:
            return
        payment = "/payments/" + authorized["payment_id"]
        if self.operation(payment + "/capture", name="/payments/:id/capture"):
            self.operation(payment + "/refunds", {"amount": "1"}, "/payments/:id/refunds")
