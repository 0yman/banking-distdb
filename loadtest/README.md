# Load & stress tests (Member 5)

All commands are for Windows PowerShell. Three terminals:
- **T-cluster**: `cd <repo>\cluster` (docker compose commands)
- **T-api**:     `cd <repo>` + venv active (runs the API)
- **T-test**:    `cd <repo>\loadtest` + venv active (runs the tests)

## Setup
```powershell
# T-cluster
docker compose up -d
# T-api (repo root)
python -m app.cli init-db
waitress-serve --listen=0.0.0.0:8000 --threads=16 app.main:app
# T-test
pip install -r requirements.txt
mkdir results
python seed.py --host http://localhost:8000 --accounts 500 --balance 10000
```

## Tests (run from T-test)
| ID | Command |
|----|---------|
| T0 node usage | `python node_distribution.py --requests 300` |
| T1 baseline | `locust -f locustfile.py BankUser --host http://localhost:8000 --headless -u 10 -r 5 -t 1m --csv results/t1_u10` (repeat with `-u 50`, `100`, `200`) |
| T2 concurrent | `locust -f locustfile.py BankUser --host http://localhost:8000 --headless -u 200 -r 50 -t 2m --csv results/t2_concurrent` |
| T3 hot accounts | `locust -f locustfile.py HotUser --host http://localhost:8000 --headless -u 100 -r 20 -t 1m --csv results/t3_hot` |
| T4 idempotency | `python idempotency_test.py --concurrency 50` |
| T5 node down | T-test: `python nodedown_probe.py --duration 120`; T-cluster at ~30s: `docker compose kill -s SIGKILL roach2`; at ~75s: `docker compose start roach2` |

## Verify (after every test)
```powershell
# T-test
python verify.py
# T-cluster
Get-Content ..\loadtest\verify.sql | docker compose exec -T roach1 /cockroach/cockroach sql --insecure --host=haproxy:26257 -d bank
```
