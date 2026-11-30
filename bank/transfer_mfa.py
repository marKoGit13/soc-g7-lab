from contextlib import closing
from datetime import datetime, timezone
from hmac import compare_digest
from secrets import token_urlsafe
from time import time

from pyotp import TOTP

from bank.db import connect

TOTP_SECONDS = 30
CHALLENGE_SECONDS = 120
MAX_ATTEMPTS = 5


def _owned_transfer(db, user_id, transfer_id):
    return db.execute(
        """
        SELECT t.*, a.balance_cents
        FROM transfers t
        JOIN accounts a ON a.id = t.source_id
        JOIN users u ON u.id = a.owner_id
        WHERE t.id = ? AND u.id = ? AND u.role = 'cliente'
        """,
        (transfer_id, user_id),
    ).fetchone()


def transfer_for_client(user_id, transfer_id):
    with closing(connect()) as db:
        return _owned_transfer(db, user_id, transfer_id)


def request_challenge(user_id, transfer_id):
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        now = int(time())
        transfer = _owned_transfer(db, user_id, transfer_id)
        if transfer is None or transfer["status"] != "pending":
            return "unavailable", None
        if not db.execute("SELECT 1 FROM totp_credentials WHERE user_id = ?", (user_id,)).fetchone():
            return "not_enrolled", None

        active = db.execute(
            """
            SELECT id FROM mfa_challenges
            WHERE user_id = ? AND transfer_id = ? AND expires_at > ? AND consumed = 0
            ORDER BY expires_at DESC LIMIT 1
            """,
            (user_id, transfer_id, now),
        ).fetchone()
        if active:
            return "ready", active["id"]

        challenge_id = token_urlsafe(24)
        db.execute(
            """
            INSERT INTO mfa_challenges
                (id, user_id, transfer_id, source_id, destination_id, amount_cents, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (challenge_id, user_id, transfer_id, transfer["source_id"],
             transfer["destination_id"], transfer["amount_cents"], now + CHALLENGE_SECONDS),
        )
        return "ready", challenge_id


def _matching_step(secret, code, now):
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None
    totp = TOTP(secret, interval=TOTP_SECONDS)
    step = now // TOTP_SECONDS
    for candidate in (step, step - 1, step + 1):
        instant = datetime.fromtimestamp(candidate * TOTP_SECONDS, timezone.utc)
        if compare_digest(str(totp.at(instant)), code):
            return candidate
    return None


def confirm_transfer(user_id, challenge_id, code):
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        now = int(time())
        challenge = db.execute(
            "SELECT * FROM mfa_challenges WHERE id = ? AND user_id = ?",
            (challenge_id, user_id),
        ).fetchone()
        if not challenge or challenge["consumed"]:
            return "unavailable"
        if now >= challenge["expires_at"]:
            return "expired"
        if challenge["attempts"] >= MAX_ATTEMPTS:
            return "locked"

        transfer = _owned_transfer(db, user_id, challenge["transfer_id"])
        bound_fields = ("source_id", "destination_id", "amount_cents")
        if (not transfer or transfer["status"] != "pending"
                or any(challenge[name] != transfer[name] for name in bound_fields)):
            return "unavailable"

        credential = db.execute(
            "SELECT secret, last_used_step FROM totp_credentials WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if not credential:
            return "not_enrolled"

        code = code.strip()
        step = _matching_step(credential["secret"], code, now)
        if step is None or step <= credential["last_used_step"]:
            db.execute("UPDATE mfa_challenges SET attempts = attempts + 1 WHERE id = ?", (challenge_id,))
            if not code:
                return "missing"
            return "invalid" if step is None else "reused"

        amount = transfer["amount_cents"]
        if transfer["balance_cents"] < amount:
            return "insufficient"

        order = transfer["id"]
        source = transfer["source_id"]
        destination = transfer["destination_id"]
        ts_utc = datetime.fromtimestamp(now, timezone.utc).isoformat().replace("+00:00", "Z")
        db.execute("UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ?", (amount, source))
        db.execute("UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?", (amount, destination))
        db.executemany(
            "INSERT INTO movements(id, account_id, ts_utc, description, amount_cents) VALUES (?, ?, ?, ?, ?)",
            [
                (f"{order}-debit", source, ts_utc, f"Transferencia emitida {order}", -amount),
                (f"{order}-credit", destination, ts_utc, f"Transferencia recibida {order}", amount),
            ],
        )
        db.execute("UPDATE transfers SET status = 'posted' WHERE id = ?", (order,))
        db.execute("UPDATE mfa_challenges SET consumed = 1 WHERE id = ?", (challenge_id,))
        db.execute("UPDATE totp_credentials SET last_used_step = ? WHERE user_id = ?", (step, user_id))
        return "posted"
