import json
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bank.db import connect, current_database_path, database_scope
from bank.demo import prepare_demo
from bank.identity import authenticate, password_digest
from bank.payroll import perform_action
from soc.catalogue import CASES, SERVICES, baseline_events
from tools.seed import FIXTURE_PATH, seed


class DemonstrationTest(unittest.TestCase):
    def test_every_case_has_a_complete_read_only_baseline(self):
        fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.assertEqual({service: sum(key.startswith(service) for key in CASES) for service in SERVICES},
                         {"S1": 2, "S2": 2})
        for case_id, case in CASES.items():
            with self.subTest(case=case_id):
                events = baseline_events(case)
                self.assertEqual(len(events), len(case.stages))
                self.assertTrue(all(event["case_id"] == case_id and event["phase"] == "before" for event in events))
                self.assertEqual(events[-1]["object_id"], case.object_id)
        self.assertEqual([batch[0] for batch in fixtures["payroll_batches"]], ["L-001", "L-002"])

    def test_new_demo_keeps_credentials_but_isolates_operations(self):
        fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        salt = bytes(16)
        digest = password_digest("contraseña de prueba", salt)
        credentials = {user: (salt, digest) for user, _, _ in fixtures["users"]}
        with TemporaryDirectory() as directory, patch("bank.db.DATABASE_PATH", Path(directory) / "base.sqlite3"):
            with redirect_stdout(StringIO()):
                seed(fixtures, credentials=credentials)
            with closing(connect()) as db:
                db.execute("INSERT INTO totp_credentials(user_id, secret, last_used_step) VALUES ('P-01', 'DEMO', 100)")
            self.assertTrue(perform_action("PRE-01", "L-001", 1, "submit").allowed)
            source = current_database_path()
            with redirect_stdout(StringIO()):
                demo = prepare_demo()
            self.addCleanup(demo.cleanup)
            with database_scope(Path(demo.name) / "soc.sqlite3"):
                with closing(connect()) as db:
                    self.assertEqual(db.execute("SELECT status FROM payroll_batches WHERE id = 'L-001'").fetchone()[0],
                                     "draft")
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0], 0)
                    self.assertEqual(tuple(db.execute("SELECT secret, last_used_step FROM totp_credentials").fetchone()),
                                     ("DEMO", -1))
                self.assertIsNone(authenticate("APR-01", "incorrecta"))
                self.assertEqual(authenticate("APR-01", "contraseña de prueba"), ("APR-01", "aprobador"))
                self.assertTrue(perform_action("PRE-01", "L-002", 1, "submit").allowed)
            self.assertEqual(current_database_path(), source)
            with closing(connect()) as db:
                self.assertEqual(db.execute("SELECT status FROM payroll_batches WHERE id = 'L-002'").fetchone()[0],
                                 "draft")
                self.assertEqual(db.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
