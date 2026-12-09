"""Post-test check through the API: total balance conserved and no negative balances.

Usage: python verify.py --seed seed.json
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import requests


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", default="seed.json")
    a = p.parse_args()
    s = json.load(open(a.seed))
    host = s["host"]

    def bal(aid):
        r = requests.get(f"{host}/accounts/{aid}", timeout=30)
        r.raise_for_status()
        return Decimal(r.json()["balance"])

    with ThreadPoolExecutor(16) as ex:
        balances = list(ex.map(bal, s["accounts"]))

    total, expected = sum(balances), Decimal(s["total"])
    negatives = sum(1 for b in balances if b < 0)
    print(f"accounts={len(balances)} total={total} expected={expected} negatives={negatives}")
    ok = total == expected and negatives == 0
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
