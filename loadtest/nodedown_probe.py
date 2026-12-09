"""Constant write traffic with a per-second timeline. Stop/start a node while it runs.

Usage: python nodedown_probe.py --seed seed.json --duration 120 --workers 8
Output: one line per second -> ok/fail counts + the gateway node serving /health.
"""
import argparse
import json
import random
import threading
import time
import uuid

import requests


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", default="seed.json")
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--workers", type=int, default=8)
    a = p.parse_args()

    s = json.load(open(a.seed))
    host, accounts = s["host"], s["accounts"]
    lock = threading.Lock()
    stats = {"ok": 0, "fail": 0, "errs": {}}
    stop = time.time() + a.duration

    def worker():
        while time.time() < stop:
            src, dst = random.sample(accounts, 2)
            try:
                r = requests.post(
                    f"{host}/transfers",
                    json={"idempotency_key": str(uuid.uuid4()), "from_account": src,
                          "to_account": dst, "amount": "1.00"},
                    timeout=15,
                )
                key = "ok" if r.status_code == 201 else "fail"
                err = None if key == "ok" else str(r.status_code)
            except Exception as e:  # noqa: BLE001
                key, err = "fail", type(e).__name__
            with lock:
                stats[key] += 1
                if err:
                    stats["errs"][err] = stats["errs"].get(err, 0) + 1

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(a.workers)]
    [t.start() for t in threads]

    start = time.time()
    while time.time() < stop:
        time.sleep(1)
        try:
            node = requests.get(f"{host}/health", timeout=5).json().get("gateway_node")
        except Exception:  # noqa: BLE001
            node = "DOWN"
        with lock:
            line = f"t={int(time.time() - start):>3}s ok={stats['ok']:>4} fail={stats['fail']:>3} gateway={node}"
            if stats["errs"]:
                line += f" errors={stats['errs']}"
            stats.update(ok=0, fail=0, errs={})
        print(line, flush=True)


if __name__ == "__main__":
    main()
