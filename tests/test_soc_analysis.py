import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bank.db import SCHEMA_PATH, connect
from soc.analysis import AnalysisError, analyze_case
from soc.retrieval import retrieve_sections
from soc.reviews import list_reviews, save_review


class SocAnalysisTest(unittest.TestCase):
    def setUp(self):
        self.trace = [
            {"event_id": "evt-request", "case_id": "S1-R1", "correlation_id": "corr-a",
             "action": "transfer_requested", "decision": "allowed", "object_id": "T-001",
             "reason_code": "mfa_required", "resulting_state": "pending"},
            {"event_id": "evt-deny", "case_id": "S1-R1", "correlation_id": "corr-a",
             "action": "mfa_denied", "decision": "denied", "object_id": "T-001",
             "reason_code": "missing", "resulting_state": "pending"},
        ]
        self.sections = retrieve_sections(self.trace)
        self.answer = {
            "resumen": "La confirmación se rechazó porque faltó el código.",
            "resultado": "rechazada", "evento": "E1", "guia": "G1",
            "incertidumbre": "", "siguiente_paso": "Revisar eventos de la misma correlación.",
        }

    def test_resolves_event_and_guide_citations(self):
        with patch("soc.analysis._generate", return_value=("qwen3:1.7b", self.answer)) as model:
            result = analyze_case(self.trace, self.sections)
        self.assertEqual(result.event_id, "evt-deny")
        self.assertEqual(result.guide_citation, "[G-MFA §verificación]")
        self.assertIn("faltó el código", result.verified_fact)
        self.assertEqual(model.call_args.args[0]["format"]["properties"]["evento"]["enum"], ["E1"])

    def test_rejects_unknown_or_irrelevant_citations(self):
        for key, value in (("evento", "E9"), ("evento", "E2"), ("guia", "G9")):
            with self.subTest(key=key, value=value):
                with patch("soc.analysis._generate", return_value=("qwen3:1.7b", {**self.answer, key: value})):
                    with self.assertRaisesRegex(AnalysisError, "citas"):
                        analyze_case(self.trace, self.sections)

    def test_rejects_unsupported_result_and_inline_citation(self):
        for key, value in (("resultado", "registrada"), ("resumen", "Texto [evt-inventado].")):
            with self.subTest(key=key):
                with patch("soc.analysis._generate", return_value=("qwen3:1.7b", {**self.answer, key: value})):
                    with self.assertRaises(AnalysisError):
                        analyze_case(self.trace, self.sections)

    def test_incomplete_trace_does_not_call_model(self):
        with patch("soc.analysis._generate") as model:
            with self.assertRaisesRegex(AnalysisError, "Evidencia insuficiente"):
                analyze_case(self.trace[:1], self.sections)
        model.assert_not_called()

    def test_timeout_becomes_readable_analysis_error(self):
        with patch("soc.analysis.urlopen", side_effect=TimeoutError):
            with self.assertRaisesRegex(AnalysisError, "Ollama"):
                analyze_case(self.trace, self.sections)

    def test_review_persists_and_checks_analyst_role(self):
        with patch("soc.analysis._generate", return_value=("qwen3:1.7b", self.answer)):
            analysis = analyze_case(self.trace, self.sections)
        with TemporaryDirectory() as directory:
            with patch("bank.db.DATABASE_PATH", Path(directory) / "reviews.sqlite3"):
                with closing(connect()) as db:
                    db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
                    db.execute(
                        """
                        INSERT INTO audit_events(event_id, ts_utc, run_id, correlation_id, case_id,
                            source, phase, rol, action, decision, reason_code, resulting_state)
                        VALUES ('evt-deny', '2026-11-30T13:00:00Z', 'demo-test', 'corr-a', 'S1-R1',
                            'lab_app', 'after', 'cliente', 'mfa_denied', 'denied', 'missing', 'pending')
                        """
                    )
                    db.executemany(
                        "INSERT INTO users(id, role, password_salt, password_hash) VALUES (?, ?, zeroblob(16), zeroblob(32))",
                        [("SOC-01", "analista"), ("P-01", "cliente")],
                    )
                with self.assertRaises(PermissionError):
                    save_review("P-01", analysis, "correcto", "")
                self.assertTrue(save_review("SOC-01", analysis, "correcto", "Cita comprobada."))
                self.assertFalse(save_review("SOC-01", analysis, "correcto", "Cita comprobada."))
                entries = list_reviews("corr-a")
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["event_id"], "evt-deny")
                self.assertEqual(entries[0]["guide_citation"], "[G-MFA §verificación]")
                self.assertEqual(entries[0]["note"], "Cita comprobada.")
                self.assertEqual(entries[0]["model"], "qwen3:1.7b")


if __name__ == "__main__":
    unittest.main(verbosity=2)
