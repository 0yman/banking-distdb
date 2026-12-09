# Load and Stress Test Results

Member 5: load and stress testing. Tests run on 2026-12-09 against the banking transfer API, with a 3-node CockroachDB v23.1 cluster behind HAProxy.

## Summary

- **Data integrity held in every test.** After T1 to T5 the total balance was still 5,000,000 across the 500 seeded accounts, no balance was negative, the ledger summed to 0 and `verify.py` printed PASS.
- **Throughput stops growing at about 190 to 215 requests per second.** From 50 users upward, more users only add latency: p95 rises from 55 ms (10 users) to 680 ms (200 users). The limit is most likely the API tier (waitress with 16 threads and about 16 database connections), not the database.
- **Transfers fail under concurrency.** 0.39% of transfers failed at 10 users and 2.1% to 2.3% from 50 users upward, all as HTTP 500. Reads never failed. With hot accounts (T3), 81.2% of transfers failed. The API has no retry on serialization errors yet.
- **A repeated idempotency key returns 500.** Of 50 simultaneous requests with the same key, one returned 201 and 49 returned 500. The money moved exactly once.
- **The system survived a node kill with a short outage.** About 15 seconds after roach2 was killed, the API was serving again from the two remaining nodes, after a burst of 8 failed requests. After roach2 restarted, the API did not use it again.

## Test environment

- API: Flask app served by waitress with 16 threads on `localhost:8000`.
- Database: 3 CockroachDB nodes (v23.1.28) behind HAProxy. HAProxy showed about 16 concurrent SQL sessions (up to 17 or 18), so the API connection pool holds about 16 connections.
- Load generator: Locust 2.48.0. Locust, the API, the Docker cluster and HAProxy all ran on one Windows machine.
- Data: 500 accounts with 10,000 each (total 5,000,000), created by `seed.py`.
- Load mixes: `BankUser` sends transfers, balance reads and health checks in a ratio of 8 : 2 : 1 over random accounts out of 500. `HotUser` sends only transfers between 5 accounts.

## Results

| Run | Users | Spawn rate (per s) | Duration | Requests | Failures | Failure % | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Verify |
|-----|-------|--------------------|----------|----------|----------|-----------|-------|----------|----------|----------|--------|
| T1 | 10 | 10 | 1 min | 6,606 | 19 | 0.29% | 111.5 | 27 | 55 | 88 | PASS |
| T1 | 50 | 10 | 1 min | 12,877 | 211 | 1.64% | 216.2 | 160 | 270 | 380 | PASS |
| T1 | 100 | 10 | 1 min | 12,616 | 193 | 1.53% | 211.3 | 360 | 530 | 790 | PASS |
| T1 | 200 | 10 | 1 min | 11,087 | 178 | 1.61% | 185.9 | 400 | 680 | 850 | PASS |
| T2 | 200 | 50 | 2 min | 24,175 | 413 | 1.71% | 202.0 | 400 | 600 | 700 | PASS |
| T3 | 100 | 20 | 1 min | 4,000 | 3,248 | 81.20% | 67.2 | 1,300 | 2,100 | 3,000 | PASS |

All requests are counted together (transfers, balance reads and health checks). The four T1 runs were verified once, after the last run. Locust rounds the higher percentiles.

### Transfers only (`POST /transfers`)

| Run | Users | Transfers | Failures | Failure % | Req/s | p95 (ms) |
|-----|-------|-----------|----------|-----------|-------|----------|
| T1 | 10 | 4,820 | 19 | 0.39% | 81.3 | 59 |
| T1 | 50 | 9,341 | 211 | 2.26% | 156.8 | 290 |
| T1 | 100 | 9,052 | 193 | 2.13% | 151.6 | 550 |
| T1 | 200 | 8,070 | 178 | 2.21% | 135.3 | 690 |
| T2 | 200 | 17,476 | 413 | 2.36% | 146.1 | 620 |
| T3 | 100 | 4,000 | 3,248 | 81.20% | 67.2 | 2,100 |

Balance reads (`GET /accounts/[id]`) and `/health` had 0 failures in every run. Every failure was an HTTP 500 on `POST /transfers`.

## Test details

### T0: Are all nodes used?

300 requests to `/health` were served by node 1 (97, 32%), node 2 (95, 32%) and node 3 (108, 36%). HAProxy showed 7 sessions on each node and all three servers UP. This shows that connections are spread evenly over the nodes. Because the API pools its connections, it does not show how individual queries are spread.

![T0 node distribution](nodes-usage-proof.png)

![HAProxy stats, all three nodes UP with even sessions](check-all-nodes-usage.png)

### T1: Baseline load

Four runs of one minute at 10, 50, 100 and 200 users. Throughput rose from 112 req/s at 10 users to a plateau of 186 to 216 req/s, while p95 latency grew from 55 ms to 680 ms. The system is saturated from about 50 users: extra users wait in the queue. Transfers failed in 0.39% of requests at 10 users and in 2.1% to 2.3% at 50 to 200 users. `verify.py` printed PASS after the runs.

![T1 Locust output](baseline_load_with_some_failures.png)

![HAProxy stats during the baseline runs](baseline-load.png)

### T2: Many inserts at the same time

200 users for two minutes, ramping up at 50 users per second. Each transfer inserts one transfer row and two ledger rows. The run made 24,175 requests, 17,476 of them transfers. 413 transfers failed (2.36%), all with HTTP 500. Throughput (202 req/s) and p95 (600 ms) are in line with T1 at 200 users. After the run, `verify.sql` showed 47,924 completed transfers, `ledger_net` of 0.0000 and no negative balances, and `verify.py` printed PASS.

![T2 Locust run](testing_many_inserts.png)

![HAProxy stats during the many-inserts run](load_during_many_inserts.png)

![Completed transfers after T1 (30,781) and after T2 (47,924)](Difference_between_T1_and_T2.png)

### T3: Hot accounts (contention)

100 users sending transfers between the same 5 accounts for one minute. Of 4,000 transfers, 3,248 failed (81.2%) with HTTP 500, and the median latency was 1,300 ms. Only 752 transfers succeeded. Conflicting transactions are aborted by CockroachDB, and the API returns an error instead of retrying them. No money was lost: after the run `verify.sql` showed 48,686 completed transfers, `ledger_net` of 0.0000 and no negative balances.

![T3 Locust run](testing_hot_accounts.png)

![T3 failures: 3,248 HTTP 500 responses](expected_contention_behaviour.png)

![Verification after T3](contention_effect.png)

### T4: Idempotency

One transfer with the same `Idempotency-Key` was sent 50 times at the same instant. The result was one 201 and 49 HTTP 500 responses, with one distinct transfer id. The source balance went from 9,974 to 9,973 and the destination from 9,955 to 9,956, so the transfer was applied exactly once (`PASS: applied exactly once`). The UNIQUE constraint on the key protects the money, but the API answers the 49 duplicates with 500 instead of returning the original transfer. `verify.py` printed PASS before and after.

![T4 idempotency result](Idempotency.png)

![T4 with verification before and after](API_does_not_handle_duplicates_cleanly.png)

### T5: Kill a node while the app runs

`nodedown_probe.py` ran for 120 seconds with 8 workers. `roach2` was killed at about t=30 s and started again at about t=75 s.

- No transfer completed in the intervals ending at t=36 s and t=39 s. At t=42 s, 8 requests failed with HTTP 500 (one per worker). From t=45 s, transfers completed normally again through the two remaining nodes, so the disruption lasted about 15 seconds.
- Isolated single 500s appeared at t=27 s (before the kill), 55 s, 67 s and 106 s. This is in line with the background failure rate seen in T1.
- The `gateway=` column showed node 2 in 7 of the first 10 samples. In the 30 samples after t=30 s it never showed node 2, not even after the restart.
- HAProxy took `roach2` out of rotation (status MAINT) and brought it back as UP after the restart. Its session total stayed at 9 before and after the restart, so no new connections went to it.
- After the restart, `node status` showed all three nodes with `is_live = true`, and `verify.py` printed PASS: total balance 5,000,000, no negatives.

![T5 probe output during the node kill](kill_node_during_run.png)

![docker compose kill, start and node status](Kill__Start.png)

![HAProxy stats while roach2 was down](stats-node-after-killed.png)

![HAProxy stats after roach2 restarted](stats-node-after-restart.png)

## Bugs found

| # | Finding | Evidence | Owner | Suggested fix |
|---|---------|----------|-------|---------------|
| 1 | No retry on serialization errors (`40001`). Transfers return HTTP 500 under concurrency. | T1: 0.39% to 2.3% of transfers failed. T3: 81.2% failed. The retry code was not merged when the tests ran. | Member 4 | Retry the transfer transaction on SQLSTATE `40001` with a short backoff and a maximum number of attempts. |
| 2 | A repeated `Idempotency-Key` returns 500. | T4: 1 x 201 and 49 x 500 for the same key. | Member 4 | On a unique violation of the key, read the existing transfer and return it with the same response as the first request. |
| 3 | The API does not reconnect cleanly after a node dies, and does not use the node again after it returns. | T5: burst of 8 failed requests and about 6 seconds without completed requests; `gateway=2` never reappears after the kill; roach2 sessions stay at 9. | Member 4 | Check the connection pool settings in `db.py` (connection check, maximum connection lifetime) and retry once on a connection error. |

The CSV files cut off the 500 error body, so the cause of bugs 1 and 3 is inferred from the behaviour. Confirm it in the API log or on the DB Console Transactions page (Retries column).

## Notes and limitations

- **One machine.** Locust, the API, the cluster and HAProxy compete for the same CPU and memory. At 200 users the numbers mostly show the limit of the API tier and the machine, not of CockroachDB.
- **Node utilisation is proven for connections, not for queries.** HAProxy spreads sessions evenly (11, 9 and 11 sessions across the three nodes in the last snapshots). The HAProxy byte counters in the last two screenshots are dominated by roach2 (about 15.6 MB in, against about 3 KB on roach1 and 1 KB on roach3). A DB Console SQL dashboard with queries per node would show query load directly. It was not captured.
- **High maximum latencies.** Every run shows a maximum of about 2.1 to 2.9 seconds on every endpoint. These come from the first requests of each run (connection setup) and are not typical. Use p95 for comparisons.
- **Completed transfers versus Locust successes.** `verify.sql` counted 30,781, 47,924 and 48,686 completed transfers after T1, T2 and T3. Locust counted 30,682, 17,063 and 752 successful transfers in those tests. The differences (99, 80 and 10) can come from requests that were still in flight when Locust stopped. The ledger and balances reconcile in every check, so no money was lost or created.
- **The T5 probe is not comparable to the Locust runs.** The probe opens a new connection for every request and completed about 3 to 5 transfers per second.
