import json
import sys
import unittest
from contextlib import closing
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyotp import TOTP, random_base32

from bank.db import connect
from bank.identity import authenticate
from bank.transfer_mfa import confirm_transfer, request_challenge
from tools.seed import FIXTURE_PATH, seed

NOW = 1_800_000_000
PASSWORD = "credencial ficticia de prueba"


class TransferMfaTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("bank.db.DATABASE_PATH", Path(temporary) / "test.sqlite3"))
        self.clock = self.enterContext(patch("bank.transfer_mfa.time", return_value=NOW))
        fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        passwords = {user_id: PASSWORD for user_id, _, _ in fixtures["users"]}
        with patch.object(sys, "stdin", StringIO(json.dumps(passwords))):
            seed(fixtures)
        self.secret = random_base32()
        with closing(connect()) as db:
            db.execute("INSERT INTO totp_credentials(user_id, secret) VALUES (?, ?)", ("P-01", self.secret))
        status, self.challenge = request_challenge("P-01", "T-001")
        self.assertEqual(status, "ready")
        totp = TOTP(self.secret)
        self.code = totp.at(datetime.fromtimestamp(NOW, timezone.utc))
        accepted = {
            totp.at(datetime.fromtimestamp(NOW + offset, timezone.utc))
            for offset in (-30, 0, 30)
        }
        self.invalid_code = next(f"{n:06d}" for n in range(10) if f"{n:06d}" not in accepted)

    def balances_and_movements(self):
        with closing(connect()) as db:
            balances = [row[0] for row in db.execute("SELECT balance_cents FROM accounts ORDER BY id")]
            movements = db.execute("SELECT COUNT(*) FROM movements").fetchone()[0]
            return balances, movements

    def test_login_and_ownership(self):
        self.assertEqual(authenticate("P-01", PASSWORD), ("P-01", "cliente"))
        self.assertIsNone(authenticate("P-01", "incorrecta"))
        self.assertEqual(request_challenge("P-02", "T-001"), ("unavailable", None))
        self.assertEqual(confirm_transfer("P-02", self.challenge, self.code), "unavailable")
        self.assertEqual(self.balances_and_movements(), ([35000, 40000], 6))

    def test_missing_invalid_and_attempt_limit(self):
        self.assertEqual(confirm_transfer("P-01", self.challenge, ""), "missing")
        for _ in range(4):
            self.assertEqual(confirm_transfer("P-01", self.challenge, self.invalid_code), "invalid")
        self.assertEqual(request_challenge("P-01", "T-001"), ("ready", self.challenge))
        self.assertEqual(confirm_transfer("P-01", self.challenge, self.code), "locked")
        self.assertEqual(self.balances_and_movements(), ([35000, 40000], 6))

    def test_expiry(self):
        self.clock.return_value = NOW + 120
        self.assertEqual(confirm_transfer("P-01", self.challenge, self.code), "expired")
        self.assertEqual(self.balances_and_movements(), ([35000, 40000], 6))

    def test_valid_transfer_and_replay(self):
        self.assertEqual(confirm_transfer("P-01", self.challenge, self.code), "posted")
        self.assertEqual(confirm_transfer("P-01", self.challenge, self.code), "unavailable")
        with closing(connect()) as db:
            self.assertEqual(db.execute("SELECT status FROM transfers WHERE id = 'T-001'").fetchone()[0], "posted")
            db.execute("INSERT INTO transfers VALUES ('T-TEST', 'C-101', 'C-202', 5000, 'pending')")
        status, other_challenge = request_challenge("P-01", "T-TEST")
        self.assertEqual(status, "ready")
        self.assertEqual(confirm_transfer("P-01", other_challenge, self.code), "reused")
        self.assertEqual(self.balances_and_movements(), ([30000, 45000], 8))


if __name__ == "__main__":
    unittest.main(verbosity=2)
