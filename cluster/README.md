# Cluster & High Availability Setup — Member 2
Distributed Database Systems | Fall 2026

## Scope
A standalone infrastructure layer for any of the four application topics in the course handout. The actual application schema, API, business transaction retries/idempotency, and high-concurrency load testing are separate team responsibilities. The probe schema used here does not depend on any teammate's code.

## Quick acceptance test (recommended)

Start Docker Desktop (Linux containers mode) or Docker Engine. From this folder, run:

```sh
python -m pip install -r requirements.txt
python verify.py
```

This runs offline tests, checks Docker and Compose, starts the three-node cluster, validates HAProxy with its native parser, and runs the live fault-injection workload. A zero exit status and `ACCEPTANCE PASSED` mean the live test completed successfully. Keep the generated `results/<run-id>/report.json` and `operations.csv` for the report. The cluster remains running for the team after the test. If a prerequisite fails, the runner returns nonzero instead of claiming success. **Run only on the dedicated lab cluster: the test forcibly kills and restarts one database container.**

For a different victim use `python verify.py --victim roach2`. If the team uses GitHub Actions, the included `.github/workflows/member2-ha.yml` (at repository root) can run the same live test on an isolated Linux runner. It uploads real logs and test artifacts even when a check fails. Run it from the Actions tab after committing the workflow to the default branch, or open a pull request touching the listed infrastructure files. The workflow assumes these files are placed at the repository root; if the team keeps `member2-final/` as a subdirectory, adjust workflow working directories and paths before enabling it. Do not run it on a shared/self-hosted cluster.

## Architecture

```text
Host application / test client (psycopg 3)
                  |
          localhost:26257
                  |
        HAProxy (TCP round-robin)
       /          |           \
    roach1      roach2       roach3
     26257       26257        26257
       \          |           /
        Shared Docker bridge network
        Raft replication, separate stores
```

- CockroachDB `v23.1.28` and HAProxy `3.4`, matching the supplied course template. Three database nodes are started with `cockroach start` (not three separate single-node clusters). Each advertises its own service name and has its own persistent volume.
- Each ordinary range uses three voting replicas by default. The probe table explicitly requests three replicas; the test waits for the range metadata to confirm this before injecting a fault. A majority of two replicas can continue to commit writes after the loss of one replica. Losing two replicas of a three-replica range prevents a majority.
- HAProxy distributes **new TCP connections**, not individual SQL statements, round-robin. It uses `GET /health?ready=1` on each node's HTTP port 8080, requiring HTTP 200. Checks every 2s, two failures to mark DOWN and two successes to mark UP (actual detection time can vary). Existing sessions to a failed server cannot be migrated; the client must reconnect and safely handle any uncertain transaction outcome.
- Nodes deliberately have no automatic container restart policy so a killed node stays down during the demonstration. The test explicitly starts it again. HAProxy restarts unless stopped.
- This is a local teaching deployment, not a production HA architecture: all nodes share one host, one proxy and no TLS/authentication. Published ports are restricted to loopback. Do not expose it to the internet. The course requires an older DB release; do not use it for new production deployments.

## Prerequisites

- Docker Desktop on Windows/macOS (Linux containers mode), or Docker Engine plus the Compose v2 plugin on Linux. Start Docker before running the commands. Allow internet access for the initial image pulls.
- Python 3.10+ for the standalone integration test. Docker alone is sufficient for starting the cluster. Recommended lab resources: 4 CPU cores and at least 6 GB RAM allocated to Docker, plus several GB free disk space. These are estimates, not measured requirements.
- Run all commands from this directory (the folder containing `docker-compose.yml`). On Windows, use PowerShell or CMD. Replace `python` with `py` or `python3` if required.
- If any of the published ports are in use, stop the conflicting service. The test expects these exact ports.

## 1. Start and verify the cluster

```sh
docker compose config
docker compose up -d
docker compose ps -a
docker compose logs init
```

The `init` service should exit with code 0 after initialization; it is not a fourth database node. HAProxy starts after successful initialization. Running `docker compose up -d` again should retain the existing cluster (the init script handles the already-initialized response). Wait for all three servers to show UP at the stats URL below. If startup fails, inspect `docker compose logs roach1 roach2 roach3 init haproxy`.

Validate the actual HAProxy configuration with its native parser:

```sh
docker compose exec haproxy haproxy -c -f /usr/local/etc/haproxy/haproxy.cfg
docker compose exec roach1 /cockroach/cockroach node status --insecure --host=roach1:26257
docker compose exec roach2 /cockroach/cockroach sql --insecure --host=haproxy:26257 --execute="SELECT crdb_internal.node_id(), version();"
```

Expected (not measured here): three distinct live node IDs, one v23.1.28 cluster, and three UP HAProxy backends. The last command queries through the proxy rather than the direct node port.

| Service | Address on host |
|---|---|
| HAProxy SQL (application endpoint) | localhost:26257 |
| HAProxy stats | http://localhost:8404/stats |
| roach1 DB Console | http://localhost:8080 |
| roach2 DB Console | http://localhost:8081 |
| roach3 DB Console | http://localhost:8082 |
| Direct SQL debugging only | localhost:26258, localhost:26259, localhost:26260 |

## 2. Automated node-down integration test

Run while all nodes are healthy. **This deliberately kills one database container with SIGKILL**. Use only on the dedicated lab cluster; do not run against someone else's active system. Do not stop another node during this test. By default the victim is `roach1`.

```sh
python -m pip install -r requirements.txt
python tests/failover_test.py
```

Optional: run the same test against another node after the first run has recovered.

```sh
python tests/failover_test.py --victim roach2
```

The test:

1. Confirms three UP backends, three distinct SQL gateway IDs and the required DB version. Creates a separate `defaultdb.ha_lab.probe` table and checks that all its ranges have three voting replicas. No business schema is required.
2. Opens a session through HAProxy to the selected victim and retains it. Starts a continuous client workload that uses fresh connections through the same proxy, records gateway IDs and performs actual SQL INSERTs with unique request IDs. Waits for at least 12 successful baseline writes and all three gateways.
3. Kills the victim while the workload continues. Waits for HAProxy to report the victim DOWN and both survivors UP, then verifies that the previously held session breaks.
4. Confirms at least 12 successful writes across both surviving gateways while the victim remains DOWN. Every attempt, including errors during transitions, is logged; failures are not hidden with retries.
5. Restarts the victim, waits for all three backends UP and confirms at least 12 more successful writes across all three gateways.
6. Queries the table for the run ID and checks that every acknowledged insert still exists. Reports unacknowledged-but-committed rows separately if any. A failed or uncertain operation is not claimed to have rolled back. This is an infrastructure demonstration, not the business transaction retry/idempotency implementation.

Results are written to `results/<run-id>/report.json` and `operations.csv`. The JSON contains actual phase counts, node mappings, health snapshots, replication evidence, row verification, an approximate maximum gap between successful writes, timestamps and PASS/FAIL. The gap includes normal probe spacing and is not an exact measure of downtime. A nonzero exit code signals a failed or incomplete test. If the test fails after killing a node, it attempts to restart it in cleanup; check `docker compose ps` and the stats page. No results are prepopulated.

## 3. Manual demonstration (alternative)

Use a second terminal to run SQL through the proxy while toggling the victim. For an actual stress-test result, prefer the automated test above (it verifies writes while the victim is down and saves evidence).

Terminal A:

```sh
docker compose exec roach2 /cockroach/cockroach sql --insecure --host=haproxy:26257
```

Inside the SQL prompt, use `SELECT crdb_internal.node_id();` to see the gateway. A session may disconnect if its gateway is killed; reconnect using the same command. Exit with `\q`.

Terminal B:

```sh
docker compose kill -s SIGKILL roach1
docker compose ps -a
```

Refresh the stats page: roach1 should show DOWN, while roach2/roach3 remain UP. A fresh SQL connection through HAProxy should work. Then restore the node:

```sh
docker compose start roach1
```

Refresh the stats page until all three are UP again. The stats page's session totals and the test gateway counts show connection distribution, not necessarily equal KV replica load or equal query CPU utilization. Member 5 should measure these under the actual application workload.

## 4. Backend handoff

Use this DSN for an application running directly on the host:

```text
postgresql://root@localhost:26257/defaultdb?sslmode=disable
```

For a backend container on the same Compose network, use:

```text
postgresql://root@haproxy:26257/defaultdb?sslmode=disable
```

Example Python connection (illustrative, not the actual application):

```python
import os
import psycopg

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://root@localhost:26257/defaultdb?sslmode=disable",
)

with psycopg.connect(DATABASE_URL, connect_timeout=5) as conn:
    print(conn.execute("SELECT crdb_internal.node_id()").fetchone())
```

Member 1 can add the chosen schema/database without modifying the cluster configuration. Member 3 should connect through HAProxy, not a fixed database node. Member 4 should replace dead connections and handle transaction retry / uncertain commit outcomes with the correct business idempotency policy. Member 5 can use the same proxy and ports for application-level concurrent insertion tests. Member 6 can merge these infrastructure files into the team's repository (review conflicts with the template compose file first).

## 5. Evidence to capture for the report

Capture actual screenshots on the machine running Docker:

- `docker compose ps -a` and node status showing three nodes.
- HAProxy stats page with all three backends UP.
- Stats page during the outage showing one DOWN and two UP; terminal test log showing successful writes during the same period.
- Stats page after recovery and the generated `report.json` / `operations.csv`.

Suggested report section: `docs/member2-report-notes.md` contains design rationale and a results checklist, not invented measured results.

## 6. Stop and restart

```sh
docker compose down
docker compose up -d
```

Named volumes preserve the data across normal `down` / `up`. Only if you intentionally want to delete **all** data in this Compose project, including other teammates' application data, run `docker compose down -v`.

## 7. Verification status of this package

See `docs/verification-status.txt` for the actual local checks. All 13 offline tests passed, including simulated end-to-end test orchestration, loss detection, cleanup after a failed kill command and stats parsing. Python syntax, shell syntax and YAML/wiring checks passed. The simulation uses an in-memory test double; it is not a CockroachDB instance.

Live acceptance was blocked: Docker, HAProxy and CockroachDB executables are unavailable in the authoring environment, and the database download failed DNS resolution. No actual cluster startup, native HAProxy validation or real node failure was measured. Run `python verify.py` with prerequisites installed, or the included CI workflow, before marking the infrastructure as live-tested.

```sh
python -m unittest discover -s tests -p "test_*.py" -v
```

## References

- Course handout: Distributed Database Systems, Fall 2026, pages 1–3.
- Course template: https://github.com/LinlyBoi/dist-db-template
- CockroachDB v23.1 production checklist: https://www.cockroachlabs.com/docs/v23.1/recommended-production-settings
- CockroachDB v23.1 SHOW RANGES: https://www.cockroachlabs.com/docs/v23.1/show-ranges
- HAProxy configuration: https://docs.haproxy.org/3.4/configuration.html
- Psycopg 3: https://www.psycopg.org/psycopg3/docs/
- Raft consensus: https://raft.github.io/
