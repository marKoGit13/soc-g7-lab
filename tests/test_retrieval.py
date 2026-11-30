import unittest

from soc.retrieval import retrieve_sections


class RetrievalTest(unittest.TestCase):
    def test_denied_mfa_recovers_verification(self):
        events = [
            {"case_id": "S1-R1", "action": "transfer_requested", "reason_code": "mfa_required"},
            {"case_id": "S1-R1", "action": "mfa_denied", "reason_code": "missing"},
        ]
        sections = retrieve_sections(events)
        self.assertEqual([section.citation for section in sections], ["[G-MFA §verificación]"])

    def test_committed_transfer_recovers_confirmation(self):
        events = [
            {"case_id": "S1-R1", "action": "mfa_verified", "reason_code": "valid_totp"},
            {"case_id": "S1-R1", "action": "transfer_committed", "reason_code": "mfa_verified"},
        ]
        sections = retrieve_sections(events)
        self.assertEqual([section.citation for section in sections], ["[G-MFA §confirmación de la transferencia]"])

    def test_spanish_text_and_case_filter(self):
        self.assertEqual(retrieve_sections([], "codigo incorrecto")[0].citation, "[G-MFA §verificación]")
        unrelated = [{"case_id": "S2-R1", "action": "mfa_denied", "reason_code": "missing"}]
        self.assertEqual(retrieve_sections(unrelated), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
