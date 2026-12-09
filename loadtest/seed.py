"""Create customers + accounts through the REST API and save their ids to seed.json.

Usage:  python seed.py --host http://localhost:8000 --accounts 500 --balance 10000
"""
import argparse
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import requests


def make_one(host, i, run, balance):
    c = requests.post(
        f"{host}/customers",
        json={"full_name": f"LoadTest {i}", "email": f"lt-{run}-{i}@example.com"},
        timeout=30,
    )
    c.raise_for_status()
    a = requests.post(
        f"{host}/accounts",
        json={"customer_id": c.json()["id"], "currency": "USD", "initial_balance": balance},
        timeout=30,
    )
    a.raise_for_status()
    return a.json()["id"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="http://localhost:8000")
    p.add_argument("--accounts", type=int, default=500)
    p.add_argument("--balance", default="10000")
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--out", default="seed.json")
    a = p.parse_args()

    run = uuid.uuid4().hex[:8]
    with ThreadPoolExecutor(a.workers) as ex:
        ids = list(ex.map(lambda i: make_one(a.host, i, run, a.balance), range(a.accounts)))

    total = Decimal(a.balance) * len(ids)
    with open(a.out, "w") as f:
        json.dump({"host": a.host, "balance_each": a.balance, "total": str(total), "accounts": ids}, f)
    print(f"created {len(ids)} accounts, expected total balance = {total} -> {a.out}")


if __name__ == "__main__":
    main()
