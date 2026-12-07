"""Member 2 integration test. Run on the Docker host, not inside a container.
Uses an isolated probe schema; never kills more than one node. No fake results.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import subprocess
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
NODES = {"roach1": 26258, "roach2": 26259, "roach3": 26260}
PHASES = ("before", "transition_down", "down", "transition_up", "recovered")
STATS_URL = "http://127.0.0.1:8404/stats;csv"
TABLE = "ha_lab.probe"


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def compose(*args, timeout=120):
    command = ["docker", "compose", *args]
    print("$", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True, timeout=timeout)


def connect(driver, port=26257):
    conn = driver.connect(host="127.0.0.1", port=port, user="root",
                          dbname="defaultdb", sslmode="disable",
                          connect_timeout=5, autocommit=True,
                          application_name="member2-ha-probe")
    try:
        conn.execute("SET statement_timeout = '8s'")
        return conn
    except BaseException:
        conn.close()
        raise


def stats():
    with urlopen(STATS_URL, timeout=5) as response:
        raw = response.read().decode("utf-8")
    return parse_stats(raw)


def parse_stats(raw):
    rows = csv.DictReader(io.StringIO(raw.lstrip("# ")))
    return {row["svname"]: {"status": row["status"],
                            "sessions_total": int(row["stot"] or 0)}
            for row in rows if row["pxname"] == "cockroachdb" and row["svname"] in NODES}


def ready_nodes(snapshot):
    return {name for name, data in snapshot.items() if data["status"] == "UP"}


def victim_down(snapshot, victim):
    return (ready_nodes(snapshot) == set(NODES) - {victim}
            and snapshot.get(victim, {}).get("status", "").startswith(("DOWN", "MAINT")))


def wait_for(label, fn, timeout=90, transient=()):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            value = fn()
            if value:
                print(f"READY: {label}", flush=True)
                return value
        except transient as exc:
            last = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {label}; last error: {last}")


def phase_summary(events):
    result = {}
    for phase in PHASES:
        selected = [e for e in events if e["phase"] == phase]
        good = [e for e in selected if e["ok"]]
        result[phase] = {"attempts": len(selected), "successes": len(good),
                         "errors": len(selected) - len(good),
                         "gateway_counts": dict(Counter(str(e["gateway"]) for e in good))}
    return result


def evidence_checks(events, all_ids, victim_id, expected_rows, actual_rows, broken):
    totals = phase_summary(events)
    expected_nodes = {str(x) for x in all_ids}
    survivors = expected_nodes - {str(victim_id)}
    return {
        "all_three_gateways_before": (totals["before"]["successes"] >= 12
                                      and set(totals["before"]["gateway_counts"]) == expected_nodes),
        "writes_while_node_down": totals["down"]["successes"] >= 12,
        "only_surviving_gateways_while_down": set(totals["down"]["gateway_counts"]) == survivors,
        "all_three_gateways_after_recovery": (totals["recovered"]["successes"] >= 12
                                               and set(totals["recovered"]["gateway_counts"]) == expected_nodes),
        "old_session_to_failed_node_disconnected": broken,
        "all_acknowledged_writes_persisted": expected_rows <= actual_rows,
    }


class Workload:
    def __init__(self, driver, run_id):
        self.driver = driver
        self.run_id = run_id
        self.events = []
        self.phase = "before"
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.start_time = time.monotonic()

    def set_phase(self, name):
        with self.lock:
            self.phase = name
        print(f"\nPHASE: {name}", flush=True)

    def snapshot(self):
        with self.lock:
            return list(self.events)

    def run(self):
        while not self.stop.is_set():
            with self.lock:
                phase = self.phase
            request = uuid.uuid4()
            event = {"timestamp": utc_now(), "phase": phase, "request_id": str(request),
                     "gateway": None, "ok": False, "error": ""}
            started = time.monotonic()
            try:
                # A fresh TCP connection for each probe demonstrates round-robin.
                # Failed/ambiguous writes are recorded, not silently retried.
                with connect(self.driver) as conn:
                    node = conn.execute("SELECT crdb_internal.node_id()").fetchone()[0]
                    event["gateway"] = node
                    conn.execute(f"INSERT INTO {TABLE} (id, run_id, phase, gateway) VALUES (%s, %s, %s, %s)",
                                 (request, self.run_id, phase, node))
                    event["ok"] = True
            except Exception as exc:
                event["error"] = f"{type(exc).__name__}: {exc}"
            event["latency_ms"] = round((time.monotonic() - started) * 1000, 2)
            event["finished_s"] = round(time.monotonic() - self.start_time, 3)
            with self.lock:
                self.events.append(event)
            print(f'{phase:16} node={event["gateway"]} '
                  f'{"OK" if event["ok"] else "ERROR"} {event["latency_ms"]:.0f} ms '
                  f'{event["error"]}', flush=True)
            self.stop.wait(0.25)

    def phase_reached(self, phase, target_ids, count=12):
        good = [e for e in self.snapshot() if e["ok"] and e["phase"] == phase]
        return len(good) >= count and {e["gateway"] for e in good} == set(target_ids)


def run(args, driver):
    run_id = uuid.uuid4()
    out = ROOT / "results" / str(run_id)
    out.mkdir(parents=True)
    report = {"run_id": str(run_id), "started_utc": utc_now(), "victim": args.victim,
              "status": "FAIL", "snapshots": {}, "checks": {}}
    worker = None
    held = None
    killed = False
    try:
        wait_for("three HAProxy backends UP", lambda: ready_nodes(stats()) == set(NODES),
                 timeout=180, transient=(OSError, ValueError, KeyError))
        ids = {}
        for name, port in NODES.items():
            with connect(driver, port) as conn:
                node_id, version = conn.execute("SELECT crdb_internal.node_id(), version()").fetchone()
                if "v23.1.28" not in version:
                    raise RuntimeError(f"Unexpected version on {name}: {version}")
                ids[name] = node_id
        if len(set(ids.values())) != 3:
            raise RuntimeError(f"Expected three distinct node IDs: {ids}")
        report["node_ids"] = ids
        report["version"] = version
        print("Node mapping:", ids, flush=True)
        with connect(driver) as conn:
            conn.execute("CREATE SCHEMA IF NOT EXISTS ha_lab")
            conn.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (id UUID PRIMARY KEY, run_id UUID NOT NULL, phase STRING NOT NULL, gateway INT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())")
            conn.execute(f"ALTER TABLE {TABLE} CONFIGURE ZONE USING num_replicas = 3")

        def replicas_ready():
            with connect(driver) as conn:
                cur = conn.execute(f"SHOW RANGES FROM TABLE {TABLE}")
                columns = [c.name for c in cur.description]
                rows = [dict(zip(columns, row)) for row in cur.fetchall()]
            if rows and all(len(set(row["voting_replicas"] or [])) == 3 for row in rows):
                return [{"range_id": row["range_id"], "voting_replicas": row["voting_replicas"]} for row in rows]
            return None

        report["probe_ranges_before"] = wait_for("three voting replicas per probe range", replicas_ready,
                                                 timeout=120, transient=(driver.Error,))
        # The probe table alone is not enough: a newly bootstrapped cluster may
        # still be replicating meta, liveness and other system ranges.
        def cluster_replicas_ready():
            with connect(driver) as conn:
                rows = conn.execute("SELECT range_id, voting_replicas FROM crdb_internal.ranges_no_leases").fetchall()
            pending = [range_id for range_id, voters in rows if set(voters or []) != set(ids.values())]
            if not rows or pending:
                print(f"Replication pending: {len(pending)}/{len(rows)} ranges; IDs: {pending[:12]}", flush=True)
                return None
            return {"range_count": len(rows), "voting_nodes": sorted(ids.values())}

        report["cluster_replication_before"] = wait_for(
            "all cluster ranges replicated across three nodes", cluster_replicas_ready,
            timeout=300, transient=(driver.Error,))
        victim_id = ids[args.victim]
        # Hold an existing session to the victim, via the proxy (not direct SQL).
        for _ in range(15):
            candidate = connect(driver)
            try:
                if candidate.execute("SELECT crdb_internal.node_id()").fetchone()[0] == victim_id:
                    held = candidate
                    break
            finally:
                if held is not candidate:
                    candidate.close()
        if held is None:
            raise RuntimeError("Could not establish a proxied session to the victim")
        report["held_session_gateway"] = victim_id
        worker = Workload(driver, run_id)
        worker.thread.start()
        wait_for("baseline writes through all gateways", lambda: worker.phase_reached("before", ids.values()), timeout=60)
        report["snapshots"]["before"] = stats()
        worker.set_phase("transition_down")
        report["kill_requested_utc"] = utc_now()
        killed = True  # ensure recovery is attempted even if the CLI fails mid-command
        compose("kill", "-s", "SIGKILL", args.victim)
        remaining = set(NODES) - {args.victim}
        wait_for("victim DOWN/MAINT and both survivors UP", lambda: victim_down(stats(), args.victim),
                 timeout=120, transient=(OSError, ValueError, KeyError))
        report["down_confirmed_utc"] = utc_now()
        report["snapshots"]["down_start"] = stats()
        worker.set_phase("down")
        try:
            held.execute("SELECT 1")
            broken = False
        except driver.Error as exc:
            # A statement timeout alone is not proof that a connection died.
            broken = bool(held.closed or held.broken
                          or (exc.sqlstate or "").startswith("08"))
            report["old_session_error"] = str(exc)
        finally:
            held.close()
            held = None
        print(f"Old session disconnected: {broken}", flush=True)
        surviving_ids = {ids[n] for n in remaining}
        wait_for("at least 12 writes while victim is down, using both survivors",
                 lambda: worker.phase_reached("down", surviving_ids), timeout=90)
        report["snapshots"]["down_end"] = stats()
        if not victim_down(report["snapshots"]["down_end"], args.victim):
            raise RuntimeError("Unexpected backend health during outage")
        worker.set_phase("transition_up")
        report["restart_requested_utc"] = utc_now()
        compose("start", args.victim)
        killed = False
        wait_for("all backends UP again", lambda: ready_nodes(stats()) == set(NODES),
                 timeout=120, transient=(OSError, ValueError, KeyError))
        report["recovery_confirmed_utc"] = utc_now()
        worker.set_phase("recovered")
        wait_for("writes through all three gateways after recovery",
                 lambda: worker.phase_reached("recovered", ids.values()), timeout=90)
        worker.stop.set()
        worker.thread.join(25)
        if worker.thread.is_alive():
            raise RuntimeError("Probe worker did not stop; verification incomplete")
        events = worker.snapshot()
        report["snapshots"]["recovered"] = stats()
        expected = {e["request_id"] for e in events if e["ok"]}
        with connect(driver) as conn:
            actual = {str(row[0]) for row in conn.execute(f"SELECT id FROM {TABLE} WHERE run_id = %s", (run_id,))}
        report["acknowledged_writes"] = len(expected)
        report["persisted_rows"] = len(actual)
        report["missing_acknowledged_ids"] = sorted(expected - actual)
        report["committed_but_not_acknowledged_ids"] = sorted(actual - expected)
        report["checks"] = evidence_checks(events, ids.values(), victim_id, expected, actual, broken)
        report["checks"]["all_backends_up_after_recovery"] = ready_nodes(report["snapshots"]["recovered"]) == set(NODES)
        report["status"] = "PASS" if all(report["checks"].values()) else "FAIL"
    except Exception as exc:
        report["failure"] = f"{type(exc).__name__}: {exc}"
        print(report["failure"], flush=True)
    finally:
        if worker:
            worker.stop.set()
            if worker.thread.is_alive():
                worker.thread.join(20)
        if held:
            held.close()
        if killed:
            try:
                compose("start", args.victim)
                report["cleanup"] = "Victim restart command succeeded; check readiness manually."
            except Exception as exc:
                report["cleanup"] = f"Restart failed; run docker compose start {args.victim}: {exc}"
        events = worker.snapshot() if worker else []
        report["phases"] = phase_summary(events)
        successes = [e["finished_s"] for e in events if e["ok"]]
        report["max_gap_between_successful_writes_s"] = round(max((b - a for a, b in zip(successes, successes[1:])), default=0), 3) if len(successes) >= 2 else None
        report["finished_utc"] = utc_now()
        fields = ["timestamp", "phase", "request_id", "gateway", "ok", "error", "latency_ms", "finished_s"]
        with (out / "operations.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(events)
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2), flush=True)
        print(f"Evidence saved in {out}", flush=True)
    return 0 if report["status"] == "PASS" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--victim", choices=NODES, default="roach1")
    args = parser.parse_args()
    try:
        import psycopg
    except ImportError:
        parser.exit(2, "Install requirements first: python -m pip install -r requirements.txt\n")
    return run(args, psycopg)


if __name__ == "__main__":
    raise SystemExit(main())
