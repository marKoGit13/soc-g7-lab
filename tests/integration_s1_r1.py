import json
import unittest
from contextlib import closing
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyotp import TOTP, random_base32

from bank.audit import export_audit
from bank.db import connect
from bank.identity import authenticate
from bank.transfer_mfa import confirm_transfer, request_challenge
from soc.analysis import analyze_case
from soc.retrieval import read_events, retrieve_sections
from soc.reviews import list_reviews, save_review
from tools.seed import FIXTURE_PATH, seed

NOW = 1_800_000_000
PASSWORD = "credencial ficticia de integración"


class S1R1IntegrationTest(unittest.TestCase):
    def test_mfa_audit_retrieval_ollama_and_review(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("bank.db.DATABASE_PATH", directory / "integration.sqlite3"))
        self.enterContext(patch("bank.transfer_mfa.time", return_value=NOW))

        fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        passwords = {user_id: PASSWORD for user_id, _, _ in fixtures["users"]}
        with patch("sys.stdin", StringIO(json.dumps(passwords))):
            seed(fixtures)

        customer = authenticate("P-01", PASSWORD)
        analyst = authenticate("SOC-01", PASSWORD)
        self.assertEqual(customer, ("P-01", "cliente"))
        self.assertEqual(analyst, ("SOC-01", "analista"))
        secret = random_base32()
        with closing(connect()) as db:
            db.execute("INSERT INTO totp_credentials(user_id, secret) VALUES (?, ?)", (customer[0], secret))

        status, challenge = request_challenge(customer[0], "T-001")
        self.assertEqual(status, "ready")
        self.assertEqual(confirm_transfer(customer[0], challenge, ""), "missing")
        self.assert_transfer_state("pending", 35000, 0)

        audit_path = directory / "events.jsonl"
        self.assertEqual(export_audit(audit_path), 2)
        rejected_trace = read_events(audit_path)
        self.assertEqual([event["action"] for event in rejected_trace], ["transfer_requested", "mfa_denied"])
        rejected = analyze_case(rejected_trace, retrieve_sections(rejected_trace))
        self.assertEqual(rejected.result, "rechazada")
        self.assertEqual(rejected.event_id, rejected_trace[-1]["event_id"])
        self.assertEqual(rejected.guide_citation, "[G-MFA §verificación]")
        self.assertTrue(save_review(analyst[0], rejected, "correcto", "Veredicto de prueba del rechazo."))
        print(f"Rechazo: {rejected.verified_fact} [{rejected.event_id}] {rejected.guide_citation}", flush=True)

        code = TOTP(secret).at(datetime.fromtimestamp(NOW, timezone.utc))
        self.assertEqual(confirm_transfer(customer[0], challenge, code), "posted")
        self.assertEqual(confirm_transfer(customer[0], challenge, code), "unavailable")
        self.assert_transfer_state("posted", 30000, 2)

        self.assertEqual(export_audit(audit_path), 5)
        complete_trace = read_events(audit_path)
        self.assertEqual({event["correlation_id"] for event in complete_trace}, {rejected.correlation_id})
        self.assertEqual([event["action"] for event in complete_trace], [
            "transfer_requested", "mfa_denied", "mfa_verified", "transfer_committed", "mfa_denied",
        ])

        accepted = analyze_case(complete_trace, retrieve_sections(complete_trace))
        self.assertEqual(accepted.result, "registrada")
        self.assertEqual(accepted.event_id, complete_trace[3]["event_id"])
        self.assertEqual(accepted.guide_citation, "[G-MFA §confirmación de la transferencia]")
        self.assertTrue(save_review(analyst[0], accepted, "correcto", "Veredicto de prueba del asiento."))
        reviews = list_reviews(rejected.correlation_id)
        self.assertEqual({row["event_id"] for row in reviews}, {rejected.event_id, accepted.event_id})
        self.assertEqual(len(reviews), 2)

        print(f"Éxito: {accepted.verified_fact} [{accepted.event_id}] {accepted.guide_citation}", flush=True)
        print(f"Correlación: {rejected.correlation_id}. Modelo: {accepted.model}. Revisiones: {len(reviews)}.", flush=True)

    def assert_transfer_state(self, expected_status, expected_balance, expected_movements):
        with closing(connect()) as db:
            transfer = db.execute("SELECT status FROM transfers WHERE id = 'T-001'").fetchone()
            account = db.execute("SELECT balance_cents FROM accounts WHERE id = 'C-101'").fetchone()
            count = db.execute(
                "SELECT COUNT(*) FROM movements WHERE id IN ('T-001-debit', 'T-001-credit')"
            ).fetchone()[0]
        self.assertEqual(transfer["status"], expected_status)
        self.assertEqual(account["balance_cents"], expected_balance)
        self.assertEqual(count, expected_movements)


if __name__ == "__main__":
    unittest.main(verbosity=2)
