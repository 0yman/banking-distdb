"""Quick end-to-end demo against the running API (stdlib only)."""
import json
import urllib.error
import urllib.request
import uuid

H = "http://localhost:8000"


def call(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(H + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


tag = uuid.uuid4().hex[:6]
print("health          :", call("GET", "/health"))
_, c1 = call("POST", "/customers", {"full_name": "Alice", "email": f"alice{tag}@demo.com"})
_, c2 = call("POST", "/customers", {"full_name": "Bob", "email": f"bob{tag}@demo.com"})
_, a1 = call("POST", "/accounts", {"customer_id": c1["id"], "initial_balance": 1000})
_, a2 = call("POST", "/accounts", {"customer_id": c2["id"], "initial_balance": 500})
print("Alice / Bob     : 1000 / 500")
key = str(uuid.uuid4())
body = {"from_account": a1["id"], "to_account": a2["id"], "amount": "100"}
s1, _ = call("POST", "/transfers", body, {"Idempotency-Key": key})
s2, _ = call("POST", "/transfers", body, {"Idempotency-Key": key})
print(f"transfer 100    : first={s1} (created), same key again={s2} (replayed, no double charge)")
s3, r3 = call("POST", "/transfers", {**body, "amount": "99999"}, {"Idempotency-Key": str(uuid.uuid4())})
print(f"too much        : {s3} {r3.get('error')}")
_, b1 = call("GET", "/accounts/" + a1["id"])
_, b2 = call("GET", "/accounts/" + a2["id"])
print("balances now    : Alice", b1["balance"], "| Bob", b2["balance"], "(expected 900 / 600)")
