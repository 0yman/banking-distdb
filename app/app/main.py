"""REST API for the banking transfer system (Flask + psycopg 3)."""
import uuid
from decimal import Decimal, InvalidOperation

from flask import Flask, jsonify, request

from . import db, services
from .services import BankError

from flask.json.provider import DefaultJSONProvider


class _Provider(DefaultJSONProvider):
    @staticmethod
    def default(o):
        if isinstance(o, Decimal):
            return str(o)  # exact money, never float
        return DefaultJSONProvider.default(o)


app = Flask(__name__)
app.json = _Provider(app)


def _uuid(value, name):
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise BankError(f"{name} must be a valid UUID")


def _amount(value, allow_zero=False):
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BankError("amount must be a number")
    if not d.is_finite() or d < 0 or (d == 0 and not allow_zero):
        raise BankError("amount must be positive")
    if d != d.quantize(Decimal("0.0001")) or d >= Decimal("1e15"):
        raise BankError("amount supports up to 4 decimal places and 15 integer digits")
    return d


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BankError("JSON object body required")
    return data


def _tx(fn):
    return db.run_transaction(fn)


@app.errorhandler(BankError)
def bank_error(e):
    return jsonify(error=e.message), e.status


@app.errorhandler(404)
def not_found(_):
    return jsonify(error="route not found"), 404


@app.get("/health")
def health():
    row = _tx(lambda c: (c.execute("SELECT crdb_internal.node_id() AS node"), c.fetchone())[1])
    return jsonify(status="ok", gateway_node=row["node"])


@app.post("/customers")
def create_customer():
    d = _body()
    name, email = str(d.get("full_name", "")).strip(), str(d.get("email", "")).strip().lower()
    if not name or "@" not in email:
        raise BankError("full_name and a valid email are required")
    return jsonify(_tx(lambda c: services.create_customer(c, name, email))), 201


@app.get("/customers/<cid>")
def get_customer(cid):
    cid = _uuid(cid, "customer id")
    return jsonify(_tx(lambda c: services.get_customer(c, cid)))


@app.post("/accounts")
def create_account():
    d = _body()
    cid = _uuid(d.get("customer_id"), "customer_id")
    currency = str(d.get("currency", "USD")).upper()
    if len(currency) != 3 or not currency.isalpha():
        raise BankError("currency must be a 3-letter code")
    initial = _amount(d.get("initial_balance", 0), allow_zero=True)
    return jsonify(_tx(lambda c: services.create_account(c, cid, currency, initial))), 201


@app.get("/accounts/<aid>")
def get_account(aid):
    aid = _uuid(aid, "account id")
    return jsonify(_tx(lambda c: services.get_account(c, aid)))


@app.get("/customers/<cid>/accounts")
def customer_accounts(cid):
    cid = _uuid(cid, "customer id")
    return jsonify(_tx(lambda c: services.list_customer_accounts(c, cid)))


@app.post("/accounts/<aid>/deposit")
def deposit(aid):
    aid = _uuid(aid, "account id")
    amount = _amount(_body().get("amount"))
    return jsonify(_tx(lambda c: services.deposit(c, aid, amount)))


@app.post("/transfers")
def transfer():
    d = _body()
    # The client supplies the key so a retried request is recognisable.
    key = _uuid(request.headers.get("Idempotency-Key") or d.get("idempotency_key"), "Idempotency-Key")
    src, dst = _uuid(d.get("from_account"), "from_account"), _uuid(d.get("to_account"), "to_account")
    amount = _amount(d.get("amount"))
    t = _tx(lambda c: services.transfer(c, key, src, dst, amount))
    replayed = t.pop("replayed", False)
    return jsonify(t), (200 if replayed else 201)


@app.get("/transfers/<tid>")
def get_transfer(tid):
    tid = _uuid(tid, "transfer id")
    return jsonify(_tx(lambda c: services.get_transfer(c, tid)))


@app.get("/accounts/<aid>/history")
def history(aid):
    aid = _uuid(aid, "account id")
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 500))
    except ValueError:
        raise BankError("limit must be an integer")
    return jsonify(_tx(lambda c: services.account_history(c, aid, limit)))
