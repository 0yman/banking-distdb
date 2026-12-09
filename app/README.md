# Member 3 — Core Backend / REST API (Banking Transfer System)

Flask REST API + psycopg 3 over the CockroachDB cluster from Member 2, using Member 1's schema (`db/schema.sql`).

## Run
```sh
# 1) start the cluster (Member 2):  docker compose up -d
pip install -r requirements.txt
export DATABASE_URL="postgresql://root@localhost:26257/bank?sslmode=disable"   # via HAProxy
python -m app.cli init-db     # creates DB `bank` + tables (idempotent)
python -m app.cli serve       # http://localhost:8000
```
Tests (no DB needed): `python -m unittest discover -s tests -v`

## Endpoints
| Method | Path | Purpose |
|---|---|---|
| GET | /health | DB check + which node served it (`gateway_node`) |
| POST | /customers | `{full_name,email}` |
| GET | /customers/{id}, /customers/{id}/accounts | |
| POST | /accounts | `{customer_id,currency?,initial_balance?}` |
| GET | /accounts/{id}, /accounts/{id}/history?limit= | balance, ledger |
| POST | /accounts/{id}/deposit | `{amount}` |
| POST | /transfers | header `Idempotency-Key: <uuid>`, `{from_account,to_account,amount}` |
| GET | /transfers/{id} | |

## Design notes
- One request = one transaction (`app/db.py: run_transaction`): debit guarded by `balance >= amount`, credit, `transfers` row, two `ledger_entries` (double entry, sums to 0).
- Money is `DECIMAL(19,4)`, handled as `Decimal`/string in JSON, never float.
- Connection pool through HAProxy (`check_connection` drops sessions that died with a killed node).
- Errors: 400 validation, 404 missing, 409 duplicate, 422 insufficient funds.

## Handoff to Member 4
`run_transaction` is the only seam: add retry on SQLSTATE `40001`, reconnect on `OperationalError`, and idempotent replay (the `Idempotency-Key` is already required and stored in the UNIQUE `transfers.idempotency_key`; today a replayed key hits the unique constraint and surfaces as a 500). Member 5 can load-test `POST /transfers` and read `gateway_node` from `/health`.

## Status
Unit tests pass against an in-memory stub. **Not yet run against a live CockroachDB** (no Docker daemon/psycopg in the authoring environment) — run `init-db` and a manual transfer before relying on it.
