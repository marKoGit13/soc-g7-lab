import unittest
from dataclasses import replace
from unittest.mock import patch

from soc.analysis import AnalysisError, RECOMMENDATIONS, analyze_case
from soc.retrieval import retrieve_sections

CASES = (
    ("S1-R1", "mfa_denied", "denied", "missing", "pending", "T-001",
     "rechazada", "[G-MFA §verificación]"),
    ("S1-R1", "transfer_committed", "allowed", "mfa_verified", "posted", "T-001",
     "registrada", "[G-MFA §confirmación de la transferencia]"),
    ("S1-R2", "movements_denied", "denied", "account_access_denied", "blocked", "C-202",
     "denegada", "[G-ACC §titularidad]"),
    ("S1-R2", "movements_allowed", "allowed", "account_owner_verified", "returned", "C-101",
     "permitida", "[G-ACC §titularidad]"),
    ("S2-R1", "payroll_denied", "denied", "insufficient_approvals", "pending_approval", "L-001",
     "denegada", "[G-APR §doble aprobación]"),
    ("S2-R1", "payroll_committed", "allowed", "payroll_registered", "posted", "L-001",
     "pagada", "[G-APR §doble aprobación]"),
    ("S2-R2", "integrity_mismatch", "denied", "integrity_mismatch", "approved", "L-002",
     "bloqueada", "[G-INT §verificación]"),
    ("S2-R2", "integrity_verified", "allowed", "integrity_verified", "posted", "L-002",
     "verificada", "[G-INT §verificación]"),
)


def make_event(case, number):
    case_id, action, decision, reason, state, object_id, _, _ = case
    return {
        "event_id": f"evt-c14-{number}", "correlation_id": f"corr-c14-{number}", "case_id": case_id,
        "action": action, "decision": decision, "reason_code": reason,
        "resulting_state": state, "object_id": object_id, "source": "lab_app", "phase": "after",
    }


def model_reply(action):
    return {"paso": RECOMMENDATIONS[action][1]}


class GuideMatrixTest(unittest.TestCase):
    def test_all_four_guides_with_positive_and_negative_cases(self):
        for number, case in enumerate(CASES, 1):
            with self.subTest(case=case[0], action=case[1]):
                event = make_event(case, number)
                sections = retrieve_sections([event])
                self.assertEqual([section.citation for section in sections], [case[7]])
                with patch("soc.analysis._generate", return_value=model_reply(case[1])):
                    analysis = analyze_case([event], sections)
                self.assertEqual((analysis.result, analysis.event_id, analysis.guide_citation),
                                 (case[6], event["event_id"], case[7]))
                self.assertTrue(analysis.generated)
                print(f"{case[0]} {case[1]} -> [{analysis.event_id}] {analysis.guide_citation}", flush=True)

    def test_invalid_model_format_keeps_the_eight_verified_answers(self):
        for number, case in enumerate(CASES, 1):
            event = make_event(case, number)
            with self.subTest(case=case[0], action=case[1]):
                with patch("soc.analysis._generate", side_effect=AnalysisError("JSON incompleto.")):
                    analysis = analyze_case([event], retrieve_sections([event]))
                self.assertFalse(analysis.generated)
                self.assertEqual((analysis.result, analysis.event_id, analysis.guide_citation),
                                 (case[6], event["event_id"], case[7]))

    def test_guide_scope_with_overlapping_terms(self):
        payroll_case, integrity_case = CASES[4], CASES[6]
        integrity = make_event(integrity_case, 1)
        payroll = {**make_event(payroll_case, 2), "correlation_id": integrity["correlation_id"]}
        trace = [integrity, payroll]
        retrieved = retrieve_sections(trace)
        unrelated = next(section for section in retrieved if section.guide_id == "G-APR")
        relevant = next(section for section in retrieved if section.guide_id == "G-INT")
        overlapping_guide = replace(unrelated, keys=unrelated.keys | {"integrity_mismatch"})
        sections = [overlapping_guide, relevant]
        with patch("soc.analysis._generate", return_value=model_reply(integrity_case[1])):
            analysis = analyze_case(trace, sections)
        self.assertEqual((analysis.event_id, analysis.guide_citation),
                         (integrity["event_id"], "[G-INT §verificación]"))

    def test_trace_without_decision_does_not_call_ollama(self):
        for number, case in enumerate(CASES[::2], 1):
            event = {**make_event(case, number), "action": "case_opened", "reason_code": "awaiting_evidence"}
            with self.subTest(case=case[0]), patch("soc.analysis._generate") as model:
                with self.assertRaisesRegex(AnalysisError, "Evidencia insuficiente"):
                    analyze_case([event], retrieve_sections([event]))
                model.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
