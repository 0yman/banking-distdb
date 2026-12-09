"""Fire the SAME Idempotency-Key N times at once; exactly one transfer must be applied.

Run on an idle system (it uses the first two seeded accounts).
Usage: python idempotency_test.py --seed seed.json --concurrency 50
"""
import argparse
import json
import sys
import threading
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import requests


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", default="seed.json")
    p.add_argument("--concurrency", type=int, default=50)
    p.add_argument("--amount", default="1.00")
    a = p.parse_args()

    s = json.load(open(a.seed))
    host, src, dst = s["host"], s["accounts"][0], s["accounts"][1]
    amount = Decimal(a.amount)

    def bal(aid):
        return Decimal(requests.get(f"{host}/accounts/{aid}", timeout=30).json()["balance"])

    src0, dst0 = bal(src), bal(dst)
    key = str(uuid.uuid4())
    barrier = threading.Barrier(a.concurrency)

    def fire(_):
        barrier.wait()  # release all requests at the same instant
        try:
            r = requests.post(
                f"{host}/transfers",
                headers={"Idempotency-Key": key},
                json={"from_account": src, "to_account": dst, "amount": a.amount},
                timeout=60,
            )
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            return r.status_code, body.get("id")
        except Exception as e:  # noqa: BLE001
            return type(e).__name__, None

    with ThreadPoolExecutor(a.concurrency) as ex:
        results = list(ex.map(fire, range(a.concurrency)))

    print("status codes:", dict(Counter(code for code, _ in results)))
    print("distinct transfer ids returned:", {t for _, t in results if t})
    src1, dst1 = bal(src), bal(dst)
    print(f"source: {src0} -> {src1}   destination: {dst0} -> {dst1}")

    ok = (src0 - src1 == amount) and (dst1 - dst0 == amount)
    print("PASS: applied exactly once" if ok else "FAIL: applied 0 or multiple times")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
