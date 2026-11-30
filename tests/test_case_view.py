import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from bank.db import SCHEMA_PATH, connect, database_scope
from bank.movements import list_movements
from bank.payroll import perform_action
from soc.case_view import empty_steps, guide_text, payroll_data, personal_events, personal_progress, suggested_actor


class CaseViewTests(unittest.TestCase):
    def test_empty_progress_and_guide_for_each_case(self):
        for case_id, guide in (("S1-R1", "G-MFA"), ("S1-R2", "G-ACC"),
                               ("S2-R1", "G-APR"), ("S2-R2", "G-INT")):
            with self.subTest(case=case_id):
                self.assertTrue(all(stage.status == "pending" for stage in empty_steps(case_id)))
                code, markdown = guide_text(case_id)
                self.assertEqual(code, guide)
                self.assertIn(guide, markdown)

    def test_personal_data_is_scoped_to_actor_and_latest_attempt(self):
        with TemporaryDirectory() as temp, database_scope(Path(temp) / "case.sqlite"):
            with closing(connect()) as db:
                db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
                db.executemany(
                    "INSERT INTO users VALUES (?, 'cliente', NULL, zeroblob(16), zeroblob(32))",
                    [("P-01",), ("P-02",)],
                )
                db.executemany("INSERT INTO accounts VALUES (?, ?, 0)",
                               [("C-101", "P-01"), ("C-202", "P-02")])
            self.assertIsNone(list_movements("P-01", "C-202"))
            self.assertEqual(list_movements("P-02", "C-202"), [])
            events = personal_events("P-01", "S1-R2")
            self.assertEqual(len(events), 1)
            self.assertEqual(personal_progress(events, "S1-R2")[1].status, "blocked")
            self.assertEqual(suggested_actor("S1-R2", events)[0], "P-01")
            self.assertEqual(list_movements("P-01", "C-101"), [])
            events = personal_events("P-01", "S1-R2")
            self.assertEqual(len(events), 2)
            self.assertEqual(personal_progress(events, "S1-R2")[1].status, "done")
            self.assertEqual(suggested_actor("S1-R2", events)[0], "SOC-01")

    def test_payroll_actor_order_and_version_scope(self):
        with TemporaryDirectory() as temp, database_scope(Path(temp) / "case.sqlite"):
            with closing(connect()) as db:
                db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
                db.executemany("INSERT INTO companies VALUES (?, ?)", [("E1", "Uno"), ("E2", "Dos")])
                db.executemany("INSERT INTO users VALUES (?, ?, ?, zeroblob(16), zeroblob(32))", [
                    ("PRE-01", "preparador", "E1"), ("APR-01", "aprobador", "E1"),
                    ("APR-02", "aprobador", "E1"), ("EXE-01", "ejecutor", "E1"),
                    ("OUT", "ejecutor", "E2"),
                ])
                db.executemany("INSERT INTO payroll_batches VALUES (?, 'E1', 'PRE-01', 1, 'draft')",
                               [("L-001",), ("L-002",)])
                db.executemany("INSERT INTO payroll_items VALUES (?, 'BEN-01', 10000)",
                               [("L-001",), ("L-002",)])
            self.assertEqual(payroll_data("OUT", "ejecutor", "S2-R1"), (None, []))

            def next_for(case):
                batch, events = payroll_data("PRE-01", "preparador", case)
                return suggested_actor(case, events, batch)[0]

            self.assertEqual(next_for("S2-R1"), "PRE-01")
            self.assertTrue(perform_action("PRE-01", "L-001", 1, "submit").allowed)
            self.assertEqual(next_for("S2-R1"), "APR-01")
            self.assertTrue(perform_action("APR-01", "L-001", 1, "approve").allowed)
            self.assertEqual(next_for("S2-R1"), "EXE-01")
            self.assertFalse(perform_action("EXE-01", "L-001", 1, "execute").allowed)
            self.assertEqual(next_for("S2-R1"), "APR-02")
            self.assertTrue(perform_action("APR-02", "L-001", 1, "approve").allowed)
            self.assertEqual(next_for("S2-R1"), "EXE-01")
            self.assertTrue(perform_action("EXE-01", "L-001", 1, "execute").allowed)
            self.assertEqual(next_for("S2-R1"), "SOC-01")

            for user, action in (("PRE-01", "submit"), ("APR-01", "approve"), ("APR-02", "approve")):
                self.assertTrue(perform_action(user, "L-002", 1, action).allowed)
            self.assertEqual(next_for("S2-R2"), "PRE-01")
            self.assertTrue(perform_action("PRE-01", "L-002", 1, "revise",
                                           beneficiary_id="BEN-01", amount_cents=11000).allowed)
            batch, events = payroll_data("PRE-01", "preparador", "S2-R2")
            self.assertEqual(batch["version"], 2)
            self.assertEqual(batch["approvals"], 0)
            self.assertTrue(all(event["object_id"] == "L-002" and event["version"] == 2 for event in events))


if __name__ == "__main__":
    unittest.main(verbosity=2)
