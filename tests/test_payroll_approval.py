import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import StringIO
from pathlib import Path
from sqlite3 import OperationalError
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bank.audit import export_audit
from bank.db import connect
from bank.payroll import list_batches, perform_action
from soc.analysis import analyze_case
from soc.retrieval import read_events, retrieve_sections
from tools.seed import FIXTURE_PATH, seed


class PayrollApprovalTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("bank.db.DATABASE_PATH", self.directory / "test.sqlite3"))
        fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        passwords = {user_id: "credencial ficticia de prueba" for user_id, _, _ in fixtures["users"]}
        with patch("sys.stdin", StringIO(json.dumps(passwords))):
            seed(fixtures)

    def run_action(self, user_id, action, version=1):
        return perform_action(user_id, "L-001", version, action)

    def ledger(self):
        with closing(connect()) as db:
            return [tuple(row) for row in db.execute(
                "SELECT batch_id, version, executed_by, amount_cents FROM payroll_ledger"
            )]

    def events(self):
        path = self.directory / "audit.jsonl"
        export_audit(path)
        return read_events(path)

    def submit_and_approve_twice(self):
        self.assertTrue(self.run_action("PRE-01", "submit").allowed)
        self.assertTrue(self.run_action("APR-01", "approve").allowed)
        self.assertTrue(self.run_action("APR-02", "approve").allowed)

    def test_denies_zero_and_one_approval_and_cites_g_apr(self):
        self.assertTrue(self.run_action("PRE-01", "submit").allowed)
        self.assertEqual(self.run_action("EXE-01", "execute").reason, "insufficient_approvals")
        self.assertTrue(self.run_action("APR-01", "approve").allowed)
        denied = self.run_action("EXE-01", "execute")
        self.assertEqual((denied.allowed, denied.approvals), (False, 1))
        self.assertEqual(self.ledger(), [])

        events = self.events()
        denied_events = [event for event in events if event["action"] == "payroll_denied"]
        self.assertEqual([event["distinct_approvals"] for event in denied_events], [0, 1])
        trace = denied_events[-1:]
        reply = {
            "resumen": "Se denegó el pago por aprobaciones insuficientes.",
            "resultado": "denegada", "evento": "E1", "guia": "G1", "incertidumbre": "",
            "siguiente_paso": "Verificar las aprobaciones de la versión.",
        }
        with patch("soc.analysis._generate", return_value=("qwen3:1.7b", reply)):
            analysis = analyze_case(trace, retrieve_sections(trace))
        self.assertEqual(analysis.event_id, trace[0]["event_id"])
        self.assertEqual(analysis.guide_citation, "[G-APR §doble aprobación]")
        self.assertIn("1 de 2", analysis.verified_fact)

    def test_duplicate_and_preparer_are_rejected(self):
        self.assertTrue(self.run_action("PRE-01", "submit").allowed)
        self.assertEqual(self.run_action("PRE-01", "approve").reason, "role_not_allowed")
        self.assertEqual(self.run_action("APR-01", "approve").approvals, 1)
        duplicate = self.run_action("APR-01", "approve")
        self.assertEqual((duplicate.allowed, duplicate.reason, duplicate.approvals),
                         (False, "duplicate_approval", 1))
        with closing(connect()) as db:
            db.execute("UPDATE users SET role = 'aprobador' WHERE id = 'PRE-01'")
        self.assertEqual(self.run_action("PRE-01", "approve").reason, "preparer_cannot_approve")
        self.assertEqual(self.ledger(), [])

    def test_two_current_approvers_and_executor_post_only_once(self):
        self.submit_and_approve_twice()
        self.assertEqual(self.run_action("APR-02", "execute").reason, "role_not_allowed")
        result = self.run_action("EXE-01", "execute")
        self.assertEqual((result.allowed, result.state, result.amount_cents), (True, "posted", 200000))
        self.assertEqual(self.run_action("EXE-01", "execute").reason, "already_posted")
        self.assertEqual(self.ledger(), [("L-001", 1, "EXE-01", 200000)])
        posted = [e for e in self.events() if e["action"] == "payroll_committed"]
        self.assertEqual(len(posted), 1)
        self.assertEqual((posted[0]["version"], posted[0]["distinct_approvals"]), (1, 2))

    def test_company_scope_and_version_are_enforced(self):
        with closing(connect()) as db:
            db.execute("INSERT INTO companies VALUES ('E-99', 'Empresa ficticia')")
            db.execute(
                "INSERT INTO users(id, role, company_id, password_salt, password_hash) "
                "VALUES ('APR-99', 'aprobador', 'E-99', zeroblob(16), zeroblob(32))"
            )
        self.assertEqual(list_batches("APR-99"), [])
        self.assertEqual(self.run_action("APR-99", "approve").reason, "payroll_unavailable")
        self.assertTrue(self.run_action("PRE-01", "submit").allowed)
        self.assertEqual(self.run_action("APR-01", "approve", version=2).reason, "version_changed")
        self.assertEqual(self.run_action("EXE-01", "execute").approvals, 0)

    def test_concurrent_approval_and_payment_do_not_duplicate(self):
        self.assertTrue(self.run_action("PRE-01", "submit").allowed)
        with ThreadPoolExecutor(max_workers=2) as workers:
            approval = [workers.submit(self.run_action, user_id, "approve") for user_id in ("APR-01", "APR-02")]
            self.assertEqual(sorted(f.result().approvals for f in approval), [1, 2])
            executions = [workers.submit(self.run_action, "EXE-01", "execute") for _ in range(2)]
            self.assertCountEqual([f.result().reason for f in executions], ["payroll_registered", "already_posted"])
        self.assertEqual(len(self.ledger()), 1)

    def test_audit_failure_rolls_back_ledger_and_status(self):
        self.submit_and_approve_twice()
        with patch("bank.payroll.write_event", side_effect=OperationalError("auditoría indisponible")):
            with self.assertRaises(OperationalError):
                self.run_action("EXE-01", "execute")
        self.assertEqual(self.ledger(), [])
        self.assertEqual(list_batches("EXE-01")[0]["status"], "approved")


if __name__ == "__main__":
    unittest.main(verbosity=2)
