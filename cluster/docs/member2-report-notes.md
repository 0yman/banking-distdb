# Cluster Deployment and Connection Failover (Member 2)

## Implementation

The database infrastructure uses three CockroachDB v23.1.28 nodes running on a private Docker bridge network. The nodes are initialized as one cluster, and each stores its data in a dedicated named volume. Three nodes allow a majority of two voting replicas for three-replica ranges. HAProxy 3.4 acts as a single SQL endpoint on port 26257 and distributes new TCP connections using round-robin scheduling. Readiness checks query each node's HTTP endpoint on port 8080. An unhealthy node is removed from the active connection pool and is eligible again after passing the configured checks. A failed connection is not transparently migrated; the application must reconnect and apply safe transaction recovery.

The deployment follows the course template's image version and service naming. It uses loopback-published ports and insecure mode for an isolated classroom demonstration, not production. The host and single proxy remain points of failure.

## Test method

A standalone Python probe sends INSERT statements to a separate `ha_lab.probe` table before, during and after a forced database node shutdown. Each operation has a unique ID, and the script records its SQL gateway, completion status and latency. Before injecting a failure, the script verifies that the table's ranges have three voting replicas. During the outage it verifies that both surviving gateways accept writes through the unchanged HAProxy endpoint. After recovery it checks that the failed node serves new connections and that all acknowledged inserts remain stored. The script logs errors instead of masking them. Application-level retries and high-concurrency stress tests are outside this component's scope.

## Results (to populate from the actual run)

Runtime status: **Live acceptance not executed in the authoring environment.** All 13 offline tests passed (including simulated lifecycle checks), but Docker and the database binaries were unavailable. Run `python verify.py` or the included GitHub Actions workflow to obtain actual measurements. Do not present expected or simulated behavior as measured cluster results.

| Metric | Actual observation / report.json field |
|---|---|
| CockroachDB version | `version` |
| Three distinct node IDs | `node_ids` |
| Voting replicas before failure | `probe_ranges_before` |
| HAProxy before failure | `snapshots.before` |
| Healthy-phase successful inserts per gateway | `phases.before.gateway_counts` |
| Failed node | `victim` |
| During-outage health | `snapshots.down_start`, `snapshots.down_end` |
| During-outage successful writes | `phases.down.successes` |
| During-outage gateway distribution | `phases.down.gateway_counts` |
| Transition and outage errors | `phases.transition_down.errors`, `phases.down.errors` |
| Existing connection disconnected | `checks.old_session_to_failed_node_disconnected` |
| Maximum observed interval between successful writes | `max_gap_between_successful_writes_s` |
| Recovery health and distribution | `snapshots.recovered`, `phases.recovered.gateway_counts` |
| Missing acknowledged IDs | `missing_acknowledged_ids` |
| Unacknowledged but committed IDs | `committed_but_not_acknowledged_ids` |
| Overall result | `status` |

Attach real HAProxy screenshots, Docker node status, and the generated JSON/CSV evidence. Report any transient errors and distinguish connection failover from transaction retry or a guarantee of uninterrupted individual requests.
