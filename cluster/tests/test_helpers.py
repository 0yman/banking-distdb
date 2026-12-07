"""Unit tests for the evidence evaluator; no Docker or DB required."""
import unittest
from failover_test import evidence_checks, phase_summary, ready_nodes, victim_down, wait_for


def record(phase, gateway, ok=True):
    return {"phase": phase, "gateway": gateway, "ok": ok}


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.events = ([record("before", n) for n in (1, 2, 3) * 4]
                       + [record("transition_down", None, False)]
                       + [record("down", n) for n in (2, 3) * 6]
                       + [record("recovered", n) for n in (1, 2, 3) * 4])

    def test_complete_evidence(self):
        checks = evidence_checks(self.events, [1, 2, 3], 1, {"a"}, {"a"}, True)
        self.assertTrue(all(checks.values()))

    def test_lost_acknowledged_write(self):
        checks = evidence_checks(self.events, [1, 2, 3], 1, {"a", "b"}, {"a"}, True)
        self.assertFalse(checks["all_acknowledged_writes_persisted"])

    def test_unacknowledged_commit_is_not_lost_acknowledged_write(self):
        checks = evidence_checks(self.events, [1, 2, 3], 1, {"a"}, {"a", "b"}, True)
        self.assertTrue(checks["all_acknowledged_writes_persisted"])

    def test_gateway_not_actually_failed(self):
        checks = evidence_checks(self.events + [record("down", 1)], [1, 2, 3], 1, set(), set(), True)
        self.assertFalse(checks["only_surviving_gateways_while_down"])

    def test_too_few_outage_writes(self):
        events = [e for e in self.events if e["phase"] != "down"] + [record("down", 2), record("down", 3)]
        checks = evidence_checks(events, [1, 2, 3], 1, set(), set(), True)
        self.assertFalse(checks["writes_while_node_down"])

    def test_existing_session_survived(self):
        checks = evidence_checks(self.events, [1, 2, 3], 1, set(), set(), False)
        self.assertFalse(checks["old_session_to_failed_node_disconnected"])

    def test_counts_failures(self):
        totals = phase_summary(self.events)
        self.assertEqual(totals["transition_down"]["errors"], 1)
        self.assertEqual(totals["down"]["successes"], 12)
        self.assertEqual(totals["down"]["gateway_counts"], {"2": 6, "3": 6})

    def test_proxy_readiness(self):
        stats = {"roach1": {"status": "DOWN"}, "roach2": {"status": "UP"}, "roach3": {"status": "UP"}}
        self.assertEqual(ready_nodes(stats), {"roach2", "roach3"})
        self.assertTrue(victim_down(stats, "roach1"))
        stats["roach1"]["status"] = "MAINT"
        self.assertTrue(victim_down(stats, "roach1"))
        stats["roach2"]["status"] = "DOWN"
        self.assertFalse(victim_down(stats, "roach1"))

    def test_wait_timeout(self):
        with self.assertRaises(RuntimeError):
            wait_for("not ready", lambda: False, timeout=0)


if __name__ == "__main__":
    unittest.main()
