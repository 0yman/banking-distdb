"""Locust load test for the banking API.

Run (web UI):   locust -f locustfile.py BankUser --host http://localhost:8000
Run (headless): locust -f locustfile.py BankUser --host http://localhost:8000 \
                  --headless -u 100 -r 10 -t 2m --csv results/t1_100users
Hot accounts:   locust -f locustfile.py HotUser  ...   (HOT_ACCOUNTS=5 by default)
"""
import json
import os
import random
import uuid
from collections import Counter

from locust import HttpUser, between, events, task

SEED = os.getenv("SEED_FILE", os.path.join(os.path.dirname(__file__), "seed.json"))
with open(SEED) as f:
    ACCOUNTS = json.load(f)["accounts"]
HOT = ACCOUNTS[: int(os.getenv("HOT_ACCOUNTS", "5"))]
AMOUNT = os.getenv("AMOUNT", "1.00")

GATEWAY_NODES = Counter()  # which CockroachDB node served each /health call


def do_transfer(client, pool, name):
    src, dst = random.sample(pool, 2)
    body = {
        "idempotency_key": str(uuid.uuid4()),
        "from_account": src,
        "to_account": dst,
        "amount": AMOUNT,
    }
    with client.post("/transfers", json=body, name=name, catch_response=True) as r:
        if r.status_code != 201:
            r.failure(f"{r.status_code}: {r.text[:120]}")


class BankUser(HttpUser):
    """Realistic mix spread over many accounts (low contention)."""
    wait_time = between(0.01, 0.1)

    @task(8)
    def transfer(self):
        do_transfer(self.client, ACCOUNTS, "POST /transfers")

    @task(2)
    def balance(self):
        self.client.get(f"/accounts/{random.choice(ACCOUNTS)}", name="GET /accounts/[id]")

    @task(1)
    def health(self):
        with self.client.get("/health", catch_response=True) as r:
            if r.status_code == 200:
                GATEWAY_NODES[r.json().get("gateway_node")] += 1
            else:
                r.failure(f"{r.status_code}")


class HotUser(HttpUser):
    """Every transfer hits the same few accounts -> forces 40001 serialization retries."""
    wait_time = between(0, 0.05)

    @task
    def transfer(self):
        do_transfer(self.client, HOT, "POST /transfers (hot)")


@events.test_stop.add_listener
def show_nodes(environment, **_):
    if GATEWAY_NODES:
        print("\n/health calls per CockroachDB gateway node:", dict(GATEWAY_NODES))
