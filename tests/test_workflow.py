import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bank.db import SCHEMA_PATH, connect
from bank.payroll import perform_action
from soc.analysis import RECOMMENDATIONS, analyze_case
from soc.retrieval import retrieve_sections
from soc.reviews import mark_analyzed, save_review
from soc.workflow import payroll_flow


class WorkflowTest(unittest.TestCase):
    def test_real_events_fill_the_graph_by_role_and_version(self):
        with TemporaryDirectory() as directory, patch("bank.db.DATABASE_PATH", Path(directory) / "workflow.sqlite"):
            with closing(connect()) as db:
                db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
                db.executemany("INSERT INTO companies VALUES (?, ?)", [("E1", "Uno"), ("E2", "Dos")])
                db.executemany(
                    "INSERT INTO users VALUES (?, ?, ?, zeroblob(16), zeroblob(32))",
                    [("PRE", "preparador", "E1"), ("APR1", "aprobador", "E1"), ("APR2", "aprobador", "E1"),
                     ("EXE", "ejecutor", "E1"), ("OTHER", "ejecutor", "E2"), ("SOC", "analista", None)],
                )
                db.execute("INSERT INTO payroll_batches VALUES ('L-1', 'E1', 'PRE', 1, 'draft')")
                db.execute("INSERT INTO payroll_items VALUES ('L-1', 'BEN-01', 10000)")

            def states(user="PRE", version=1, correlation=None):
                return [stage.status for stage in payroll_flow(user, "L-1", version, correlation_id=correlation)]

            self.assertEqual(states("OTHER"), [])
            self.assertEqual(states(), ["pending"] * 7)
            self.assertTrue(perform_action("PRE", "L-1", 1, "submit").allowed)
            self.assertTrue(perform_action("APR1", "L-1", 1, "approve").allowed)
            self.assertFalse(perform_action("EXE", "L-1", 1, "execute").allowed)
            self.assertEqual(states(), ["done", "done", "pending", "pending", "blocked", "pending", "pending"])
            with closing(connect()) as db:
                denied = db.execute("SELECT correlation_id FROM audit_events WHERE action = 'payroll_denied'").fetchone()[0]
            self.assertTrue(perform_action("PRE", "L-1", 1, "revise", beneficiary_id="BEN-01", amount_cents=12000).allowed)
            self.assertEqual(states(version=2), ["pending"] * 7)

            self.assertTrue(perform_action("PRE", "L-1", 2, "submit").allowed)
            self.assertTrue(perform_action("APR2", "L-1", 2, "approve").allowed)
            self.assertTrue(perform_action("APR1", "L-1", 2, "approve").allowed)
            self.assertTrue(perform_action("EXE", "L-1", 2, "execute").allowed)
            self.assertEqual(states(version=2), ["done"] * 5 + ["pending", "pending"])
            self.assertEqual([node.detail for node in payroll_flow("PRE", "L-1", 2)[1:3]], ["APR2", "APR1"])
            self.assertEqual(states("SOC", 1, denied)[4], "blocked")

            with closing(connect()) as db:
                events = [
                    dict(row) for row in db.execute(
                        "SELECT * FROM audit_events WHERE version = 2 AND action IN ('payroll_committed','integrity_verified') ORDER BY seq"
                    )
                ]
            with patch("soc.analysis._generate", return_value={"paso": RECOMMENDATIONS["integrity_verified"][0]}):
                analysis = analyze_case(events, retrieve_sections(events))
            with self.assertRaises(PermissionError):
                mark_analyzed("PRE", analysis)
            mark_analyzed("SOC", analysis)
            mark_analyzed("SOC", analysis)
            self.assertEqual(states(version=2), ["done"] * 6 + ["pending"])
            self.assertTrue(save_review("SOC", analysis, "correcto", "Revisado."))
            self.assertEqual(states(version=2), ["done"] * 7)
            with closing(connect()) as db:
                count = db.execute("SELECT count(*) FROM audit_events WHERE action = 'soc_analyzed'").fetchone()[0]
            self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
