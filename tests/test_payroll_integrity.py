import json
import unittest
from contextlib import closing
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bank.audit import export_audit
from bank.db import connect
from bank.payroll import perform_action
from bank.payroll_integrity import content_sha256
from soc.analysis import analyze_case
from soc.retrieval import read_events, retrieve_sections
from tools.seed import FIXTURE_PATH, seed


class PayrollIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("bank.db.DATABASE_PATH", self.directory / "test.sqlite3"))
        fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        passwords = {user_id: "credencial ficticia de prueba" for user_id, _, _ in fixtures["users"]}
        with patch("sys.stdin", StringIO(json.dumps(passwords))):
            seed(fixtures)

    def run_action(self, user_id, action, version=1, **parameters):
        return perform_action(user_id, "L-002", version, action, **parameters)

    def approve_current_version(self, version=1):
        self.assertTrue(self.run_action("PRE-01", "submit", version).allowed)
        self.assertTrue(self.run_action("APR-01", "approve", version).allowed)
        self.assertTrue(self.run_action("APR-02", "approve", version).allowed)

    def events(self):
        snapshot = self.directory / "events.jsonl"
        export_audit(snapshot)
        return read_events(snapshot)

    def ledger(self):
        with closing(connect()) as db:
            return [tuple(row) for row in db.execute(
                "SELECT batch_id, version, amount_cents FROM payroll_ledger"
            )]

    def test_hash_is_order_independent_and_binds_version_amount_and_destination(self):
        batch = {"id": "L-002", "company_id": "E-01", "version": 1}
        items = [{"beneficiary_id": "BEN-01", "amount_cents": 75000},
                 {"beneficiary_id": "BEN-02", "amount_cents": 65000}]
        digest = content_sha256(batch, items)
        self.assertEqual(content_sha256(batch, reversed(items)), digest)
        self.assertNotEqual(content_sha256({**batch, "version": 2}, items), digest)
        self.assertNotEqual(content_sha256(batch, [items[0], {**items[1], "amount_cents": 66000}]), digest)
        self.assertNotEqual(content_sha256(batch, [items[0], {**items[1], "beneficiary_id": "BEN-03"}]), digest)

    def test_simulated_digest_mismatch_blocks_ledger_and_cites_g_int(self):
        self.approve_current_version()
        observed_test_digest = "f" * 64
        with patch("bank.payroll.content_sha256", return_value=observed_test_digest):
            result = self.run_action("EXE-01", "execute")
        self.assertEqual((result.allowed, result.reason, result.state), (False, "integrity_mismatch", "approved"))
        self.assertEqual(self.ledger(), [])

        events = self.events()
        mismatch = next(event for event in events if event["action"] == "integrity_mismatch")
        trace = [event for event in events if event["correlation_id"] == mismatch["correlation_id"]]
        self.assertEqual([event["action"] for event in trace], ["integrity_mismatch", "payroll_denied"])
        self.assertEqual(mismatch["observed_sha256"], observed_test_digest)
        self.assertNotEqual(mismatch["approved_sha256"], mismatch["observed_sha256"])

        reply = {
            "resumen": "Se bloqueó la ejecución por diferencia de huellas.",
            "resultado": "bloqueada", "evento": "E1", "guia": "G1", "incertidumbre": "",
            "siguiente_paso": "Revisar las firmas y la versión.",
        }
        sections = retrieve_sections(trace)
        guide_alias = next(f"G{index}" for index, section in enumerate(sections, 1)
                           if section.guide_id == "G-INT")
        with patch("soc.analysis._generate", return_value=("qwen3:1.7b", {**reply, "guia": guide_alias})):
            analysis = analyze_case(trace, sections)
        self.assertEqual(analysis.guide_citation, "[G-INT §verificación]")
        self.assertEqual(analysis.event_id, mismatch["event_id"])
        print(f"Discrepancia simulada bloqueada. Aprobada {mismatch['approved_sha256']}. "
              f"Recalculada {mismatch['observed_sha256']}. Asientos: 0. {analysis.guide_citation}", flush=True)

    def test_revision_preserves_old_rows_and_requires_fresh_signatures(self):
        self.approve_current_version()
        revised = self.run_action("PRE-01", "revise", beneficiary_id="BEN-01", amount_cents="80000")
        self.assertEqual((revised.version, revised.state, revised.approvals), (2, "draft", 0))
        self.assertEqual(self.run_action("EXE-01", "execute").reason, "version_changed")
        self.assertEqual(self.run_action("EXE-01", "execute", 2).reason, "insufficient_approvals")
        self.approve_current_version(2)
        paid = self.run_action("EXE-01", "execute", 2)
        self.assertEqual((paid.allowed, paid.amount_cents), (True, 205000))
        self.assertEqual(paid.approved_sha256, paid.observed_sha256)
        self.assertEqual(self.run_action("EXE-01", "execute", 2).reason, "already_posted")
        self.assertEqual(self.ledger(), [("L-002", 2, 205000)])

        with closing(connect()) as db:
            snapshots = [tuple(row) for row in db.execute(
                "SELECT version, amount_cents FROM payroll_version_items WHERE batch_id='L-002' "
                "AND beneficiary_id='BEN-01' ORDER BY version"
            )]
            signature_groups = [tuple(row) for row in db.execute(
                "SELECT version, COUNT(*), COUNT(DISTINCT content_sha256) FROM payroll_approvals "
                "WHERE batch_id='L-002' GROUP BY version ORDER BY version"
            )]
        self.assertEqual(snapshots, [(1, 75000), (2, 80000)])
        self.assertEqual(signature_groups, [(1, 2, 1), (2, 2, 1)])

        events = self.events()
        verified = next(event for event in events if event["action"] == "integrity_verified")
        posted = next(event for event in events if event["action"] == "payroll_committed")
        self.assertEqual(verified["correlation_id"], posted["correlation_id"])
        self.assertEqual((verified["version"], posted["version"]), (2, 2))
        print(f"Versión 2 íntegra. SHA-256 {verified['approved_sha256']}. Asientos: 1.", flush=True)

    def test_no_second_signature_if_hash_differs_from_first(self):
        self.assertTrue(self.run_action("PRE-01", "submit").allowed)
        self.assertTrue(self.run_action("APR-01", "approve").allowed)
        with patch("bank.payroll.content_sha256", return_value="e" * 64):
            result = self.run_action("APR-02", "approve")
        self.assertEqual((result.reason, result.approvals, result.state), ("integrity_mismatch", 1, "pending_approval"))
        self.assertEqual(self.ledger(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
