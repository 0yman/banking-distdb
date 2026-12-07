"""Offline simulated lifecycle tests, NOT a real database or failover measurement."""
import argparse
import contextlib
import csv
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import failover_test as f


class FakeError(Exception):
    sqlstate = '08006'


class Cursor:
    def __init__(self, rows=(), names=()):
        self.rows = list(rows)
        self.description = [argparse.Namespace(name=n) for n in names]

    def fetchone(self):
        return self.rows[0]

    def fetchall(self):
        return self.rows

    def __iter__(self):
        return iter(self.rows)


class Connection:
    def __init__(self, cluster, node):
        self.cluster, self.node = cluster, node
        self.closed = self.broken = False

    def execute(self, sql, params=None):
        c = self.cluster
        with c.lock:
            if self.node not in c.live:
                self.closed = self.broken = True
                raise FakeError('simulated disconnect')
            if sql.startswith('SELECT crdb_internal.node_id(), version()'):
                return Cursor([(self.node, 'CockroachDB CCL v23.1.28')])
            if sql.startswith('SELECT crdb_internal.node_id()'):
                return Cursor([(self.node,)])
            if sql.startswith('SHOW RANGES') or 'FROM crdb_internal.ranges_no_leases' in sql:
                return Cursor([(1, [1, 2, 3])], ['range_id', 'voting_replicas'])
            if sql.startswith('INSERT INTO'):
                c.rows.setdefault(params[1], set()).add(params[0])
            if sql.startswith('SELECT id FROM'):
                rows = sorted(c.rows.get(params[0], set()))
                if c.lose_write:
                    rows = rows[1:]
                return Cursor([(r,) for r in rows])
            return Cursor([(1,)])

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class Cluster:
    Error = FakeError

    def __init__(self, lose_write=False, fail_kill=False):
        self.live = {1, 2, 3}
        self.lock = threading.Lock()
        self.index = 0
        self.rows = {}
        self.lose_write = lose_write
        self.fail_kill = fail_kill
        self.commands = []

    def connect(self, **kwargs):
        with self.lock:
            port = kwargs['port']
            live = sorted(self.live)
            if port == 26257:
                node = live[self.index % len(live)]
                self.index += 1
            else:
                node = port - 26257
            if node not in self.live:
                raise FakeError('simulated connection refused')
            return Connection(self, node)

    def stats(self):
        with self.lock:
            return {f'roach{n}': {'status': 'UP' if n in self.live else 'DOWN', 'sessions_total': 0} for n in (1, 2, 3)}

    def compose(self, *args):
        with self.lock:
            self.commands.append(args)
            victim = int(args[-1][-1])
            if args[0] == 'kill':
                self.live.remove(victim)
                if self.fail_kill:
                    raise RuntimeError('simulated CLI failure after stopping node')
            elif args[0] == 'start':
                self.live.add(victim)


class LifecycleTests(unittest.TestCase):
    def simulate(self, **kwargs):
        cluster = Cluster(**kwargs)
        # Accelerate only simulated workload pacing; the real runner is unchanged.
        original = f.Workload
        class FastWorkload(original):
            def __init__(self, *args):
                super().__init__(*args)
                original_wait = self.stop.wait
                self.stop.wait = lambda timeout: original_wait(min(timeout, 0.001))
        with tempfile.TemporaryDirectory() as tmp, patch.object(f, 'ROOT', Path(tmp)), \
                patch.object(f, 'stats', cluster.stats), patch.object(f, 'compose', cluster.compose), \
                patch.object(f, 'Workload', FastWorkload), contextlib.redirect_stdout(io.StringIO()):
            code = f.run(argparse.Namespace(victim='roach2'), cluster)
            path = next((Path(tmp)/'results').iterdir())
            report = json.loads((path/'report.json').read_text())
            with (path/'operations.csv').open() as source:
                rows = list(csv.DictReader(source))
        return code, report, rows, cluster

    def test_successful_lifecycle(self):
        code, report, rows, cluster = self.simulate()
        self.assertEqual(code, 0)
        self.assertEqual(report['status'], 'PASS')
        self.assertTrue(all(report['checks'].values()))
        self.assertEqual(cluster.live, {1, 2, 3})
        self.assertEqual(len(rows), sum(p['attempts'] for p in report['phases'].values()))

    def test_lost_write_fails(self):
        code, report, _, cluster = self.simulate(lose_write=True)
        self.assertEqual(code, 1)
        self.assertFalse(report['checks']['all_acknowledged_writes_persisted'])
        self.assertTrue(report['missing_acknowledged_ids'])
        self.assertEqual(cluster.live, {1, 2, 3})

    def test_cleanup_after_kill_command_error(self):
        code, report, _, cluster = self.simulate(fail_kill=True)
        self.assertEqual(code, 1)
        self.assertIn('simulated CLI failure', report['failure'])
        self.assertEqual(cluster.live, {1, 2, 3})
        self.assertIn(('start', 'roach2'), cluster.commands)

    def test_csv_parse_filters_non_backend_rows(self):
        raw = '# pxname,svname,status,stot,\ncockroachdb,roach1,UP,18,\ncockroachdb,roach2,DOWN,4,\nstats,FRONTEND,OPEN,25,\n'
        self.assertEqual(f.parse_stats(raw), {'roach1': {'status': 'UP', 'sessions_total': 18}, 'roach2': {'status': 'DOWN', 'sessions_total': 4}})


if __name__ == '__main__':
    unittest.main()
