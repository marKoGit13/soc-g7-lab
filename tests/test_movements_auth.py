import json
import unittest
from contextlib import closing
from io import StringIO
from pathlib import Path
from sqlite3 import OperationalError
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bank.audit import export_audit
from bank.db import connect
from bank.movements import list_movements
from soc.analysis import analyze_case
from soc.retrieval import read_events, retrieve_sections
from tools.seed import FIXTURE_PATH, seed


class MovementsAuthTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("bank.db.DATABASE_PATH", self.directory / "test.sqlite3"))
        fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        passwords = {user_id: "credencial ficticia de prueba" for user_id, _, _ in fixtures["users"]}
        with patch("sys.stdin", StringIO(json.dumps(passwords))):
            seed(fixtures)

    def audit_events(self):
        destination = self.directory / "events.jsonl"
        export_audit(destination)
        return read_events(destination)

    def test_owner_only_gets_own_movements(self):
        own = list_movements("P-01", " c-101 ")
        self.assertEqual({row["id"] for row in own}, {"M-101-01", "M-101-02", "M-101-03"})
        event, = self.audit_events()
        self.assertEqual((event["action"], event["decision"], event["rows_returned"]),
                         ("movements_allowed", "allowed", 3))

    def test_other_and_nonexistent_accounts_are_denied(self):
        self.assertIsNone(list_movements("P-01", "C-202"))
        self.assertIsNone(list_movements("P-01", "C-999"))
        self.assertIsNone(list_movements("SOC-01", "C-101"))
        events = self.audit_events()
        self.assertEqual([event["object_id"] for event in events], ["C-202", "C-999", "C-101"])
        for event in events:
            self.assertEqual(event["action"], "movements_denied")
            self.assertEqual(event["reason_code"], "account_access_denied")
            self.assertEqual(event["rows_returned"], 0)
            self.assertTrue({"owner_id", "account_owner_id", "description", "balance_cents"}.isdisjoint(event))

    def test_empty_owned_account_is_allowed(self):
        with closing(connect()) as db:
            db.execute("DELETE FROM movements WHERE account_id = 'C-101'")
        self.assertEqual(list_movements("P-01", "C-101"), [])
        event, = self.audit_events()
        self.assertEqual((event["action"], event["rows_returned"]), ("movements_allowed", 0))

    def test_cannot_return_movements_if_audit_write_fails(self):
        with patch("bank.movements.write_event", side_effect=OperationalError("registro indisponible")):
            with self.assertRaises(OperationalError):
                list_movements("P-01", "C-101")
        self.assertEqual(self.audit_events(), [])

    def test_soc_cites_the_real_denial_and_g_acc(self):
        list_movements("P-01", "C-202")
        events = self.audit_events()
        response = {
            "resumen": "La aplicación denegó la consulta y devolvió cero movimientos.",
            "resultado": "denegada", "evento": "E1", "guia": "G1",
            "incertidumbre": "", "siguiente_paso": "Revisar si hay denegaciones repetidas.",
        }
        with patch("soc.analysis._generate", return_value=("qwen3:1.7b", response)):
            result = analyze_case(events, retrieve_sections(events))
        self.assertEqual(result.event_id, events[0]["event_id"])
        self.assertEqual(result.guide_citation, "[G-ACC §titularidad]")
        self.assertIn("Movimientos devueltos: 0.", result.verified_fact)


if __name__ == "__main__":
    unittest.main(verbosity=2)
