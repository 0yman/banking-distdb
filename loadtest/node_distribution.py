"""Hit /health many times and count which CockroachDB node served each request.

Usage: python node_distribution.py --host http://localhost:8000 --requests 300
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import requests


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="http://localhost:8000")
    p.add_argument("--requests", type=int, default=300)
    a = p.parse_args()

    def one(_):
        try:
            return requests.get(f"{a.host}/health", timeout=10).json().get("gateway_node")
        except Exception:  # noqa: BLE001
            return "error"

    with ThreadPoolExecutor(20) as ex:
        counts = Counter(ex.map(one, range(a.requests)))
    for node, n in sorted(counts.items(), key=lambda x: str(x[0])):
        print(f"node {node}: {n} ({n / a.requests:.0%})")


if __name__ == "__main__":
    main()
