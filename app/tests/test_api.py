"""API tests with a stubbed DB layer (no CockroachDB needed)."""
import sys, types, uuid, unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# psycopg may be absent on the author's machine; stub before importing app.
for name in ("psycopg", "psycopg.rows", "psycopg_pool"):
    if name not in sys.modules:
        try:
            __import__(name)
        except ImportError:
            m = types.ModuleType(name)
            m.dict_row = None
            m.ConnectionPool = type("ConnectionPool", (), {"check_connection": None})
            sys.modules[name] = m
sys.modules.setdefault("psycopg.rows", sys.modules["psycopg"])

from app import db, main, services  # noqa: E402


class FakeCur:
    """Minimal in-memory emulation of the few statements the services run."""
    def __init__(self, st): self.st, self.rows = st, []
    def execute(self, sql, p=()):
        s, st = " ".join(sql.split()), self.st
        if s.startswith("SELECT id, idempotency_key") and "WHERE idempotency_key" in s:
            self.rows = []  # no earlier transfer with this key
        elif s.startswith("SELECT id, currency FROM accounts"):
            self.rows = [{"id": k, "currency": v["currency"]} for k, v in st["acc"].items() if k in p]
        elif s.startswith("UPDATE accounts SET balance = balance - "):
            a = st["acc"][p[1]]
            ok = a["balance"] >= p[2]
            if ok: a["balance"] -= p[0]
            self.rows = [{"id": p[1]}] if ok else []
        elif s.startswith("UPDATE accounts SET balance = balance + "):
            st["acc"][p[1]]["balance"] += p[0]; self.rows = []
        elif s.startswith("INSERT INTO transfers"):
            t = dict(id=str(uuid.uuid4()), idempotency_key=p[0], from_account=p[1], to_account=p[2], amount=p[3], status="COMPLETED", created_at="now")
            st["tr"].append(t); self.rows = [t]
        elif s.startswith("INSERT INTO ledger_entries"):
            st["led"] += [(p[1], p[2]), (p[4], p[5])]; self.rows = []
        else: raise AssertionError(s)
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class T(unittest.TestCase):
    def setUp(self):
        a, b, c = (str(uuid.uuid4()) for _ in range(3))
        self.st = {"acc": {a: dict(currency="USD", balance=Decimal(100)), b: dict(currency="USD", balance=Decimal(0)), c: dict(currency="EUR", balance=Decimal(5))}, "tr": [], "led": []}
        self.a, self.b, self.c = a, b, c
        db.run_transaction = lambda fn: fn(FakeCur(self.st))
        self.client = main.app.test_client()

    def post(self, body, key=None):
        return self.client.post("/transfers", json=body, headers={"Idempotency-Key": key or str(uuid.uuid4())})

    def test_transfer_ok(self):
        r = self.post(dict(from_account=self.a, to_account=self.b, amount="40.5"))
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json["amount"], "40.5")
        self.assertEqual(self.st["acc"][self.a]["balance"], Decimal("59.5"))
        self.assertEqual(self.st["acc"][self.b]["balance"], Decimal("40.5"))
        self.assertEqual(sum(x[1] for x in self.st["led"]), 0)  # double entry balances

    def test_insufficient(self):
        r = self.post(dict(from_account=self.a, to_account=self.b, amount="100.01"))
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.st["acc"][self.a]["balance"], Decimal(100))

    def test_validation(self):
        for body in (dict(from_account=self.a, to_account=self.a, amount=1),
                     dict(from_account=self.a, to_account=self.b, amount=-1),
                     dict(from_account=self.a, to_account=self.b, amount="abc"),
                     dict(from_account=self.a, to_account=self.b, amount="NaN"),
                     dict(from_account="x", to_account=self.b, amount=1),
                     dict(from_account=self.a, to_account=self.c, amount=1)):
            self.assertEqual(self.post(body).status_code, 400, body)
        self.assertEqual(self.client.post("/transfers", json=dict(from_account=self.a, to_account=self.b, amount=1)).status_code, 400)

    def test_missing_account(self):
        r = self.post(dict(from_account=self.a, to_account=str(uuid.uuid4()), amount=1))
        self.assertEqual(r.status_code, 404)

    def test_unknown_route(self):
        self.assertEqual(self.client.get("/nope").status_code, 404)


if __name__ == "__main__":
    unittest.main()
