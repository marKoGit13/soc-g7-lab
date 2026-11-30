from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from time import time
from uuid import uuid4

from pyotp import TOTP

from bank.audit import write_event
from bank.db import connect

TOTP_SECONDS = 30
CHALLENGE_SECONDS = 120
MAX_ATTEMPTS = 5


def _audit(
    db, user_id, now, action, decision, reason_code, state, *,
    challenge_id=None, order_id=None, amount_cents=None,
    balance_before_cents=None, balance_after_cents=None,
):
    actor = db.execute("SELECT id, role FROM users WHERE id = ?", (user_id,)).fetchone()
    # Correlate on a separate identifier, keeping the challenge token private.
    trace_id = sha256(challenge_id.encode()).hexdigest()[:24] if challenge_id else uuid4().hex
    write_event(
        db, now=now, correlation_id=f"corr-{trace_id}", case_id="S1-R1",
        actor_id=actor["id"] if actor else None, rol=actor["role"] if actor else "unknown",
        action=action, object_id=order_id, decision=decision, reason_code=reason_code,
        resulting_state=state, amount_cents=amount_cents,
        balance_before_cents=balance_before_cents, balance_after_cents=balance_after_cents,
    )


def _record_request(db, user_id, challenge_id, order_id, amount_cents, expires_at):
    _audit(
        db, user_id, expires_at - CHALLENGE_SECONDS, "transfer_requested", "allowed",
        "mfa_required", "pending", challenge_id=challenge_id, order_id=order_id,
        amount_cents=amount_cents,
    )


def _deny(db, user_id, now, status, challenge=None, *, reason=None, state="pending"):
    _audit(
        db, user_id, now, "mfa_denied", "denied", reason or status,
        state if challenge else "unavailable", challenge_id=challenge["id"] if challenge else None,
        order_id=challenge["transfer_id"] if challenge else None,
        amount_cents=challenge["amount_cents"] if challenge else None,
    )
    return status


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
            _audit(
                db, user_id, now, "transfer_requested", "denied", "transfer_unavailable",
                transfer["status"] if transfer else "unavailable",
                order_id=transfer["id"] if transfer else None,
            )
            return "unavailable", None
        if not db.execute("SELECT 1 FROM totp_credentials WHERE user_id = ?", (user_id,)).fetchone():
            _audit(
                db, user_id, now, "transfer_requested", "denied", "not_enrolled", "pending",
                order_id=transfer["id"], amount_cents=transfer["amount_cents"],
            )
            return "not_enrolled", None

        active = db.execute(
            """
            SELECT id, expires_at FROM mfa_challenges
            WHERE user_id = ? AND transfer_id = ? AND expires_at > ? AND consumed = 0
            ORDER BY expires_at DESC LIMIT 1
            """,
            (user_id, transfer_id, now),
        ).fetchone()
        if active:
            challenge_id, expires_at = active["id"], active["expires_at"]
        else:
            challenge_id, expires_at = token_urlsafe(24), now + CHALLENGE_SECONDS
            db.execute(
                """
                INSERT INTO mfa_challenges
                    (id, user_id, transfer_id, source_id, destination_id, amount_cents, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (challenge_id, user_id, transfer_id, transfer["source_id"],
                 transfer["destination_id"], transfer["amount_cents"], expires_at),
            )
        _record_request(db, user_id, challenge_id, transfer_id, transfer["amount_cents"], expires_at)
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
        if not challenge:
            return _deny(db, user_id, now, "unavailable", reason="challenge_unavailable")
        _record_request(
            db, user_id, challenge_id, challenge["transfer_id"],
            challenge["amount_cents"], challenge["expires_at"],
        )
        if challenge["consumed"]:
            return _deny(db, user_id, now, "unavailable", challenge, reason="challenge_consumed", state="posted")
        if now >= challenge["expires_at"]:
            return _deny(db, user_id, now, "expired", challenge)
        if challenge["attempts"] >= MAX_ATTEMPTS:
            return _deny(db, user_id, now, "locked", challenge)

        transfer = _owned_transfer(db, user_id, challenge["transfer_id"])
        bound_fields = ("source_id", "destination_id", "amount_cents")
        if (not transfer or transfer["status"] != "pending"
                or any(challenge[name] != transfer[name] for name in bound_fields)):
            return _deny(
                db, user_id, now, "unavailable", challenge, reason="transfer_unavailable",
                state=transfer["status"] if transfer else "unavailable",
            )

        credential = db.execute(
            "SELECT secret, last_used_step FROM totp_credentials WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if not credential:
            return _deny(db, user_id, now, "not_enrolled", challenge)

        code = code.strip()
        step = _matching_step(credential["secret"], code, now)
        if step is None or step <= credential["last_used_step"]:
            db.execute("UPDATE mfa_challenges SET attempts = attempts + 1 WHERE id = ?", (challenge_id,))
            status = "missing" if not code else ("invalid" if step is None else "reused")
            return _deny(db, user_id, now, status, challenge)

        amount = transfer["amount_cents"]
        if transfer["balance_cents"] < amount:
            return _deny(db, user_id, now, "insufficient", challenge)

        order = transfer["id"]
        source = transfer["source_id"]
        destination = transfer["destination_id"]
        balance = transfer["balance_cents"]
        _audit(
            db, user_id, now, "mfa_verified", "allowed", "valid_totp", "verified",
            challenge_id=challenge_id, order_id=order, amount_cents=amount,
        )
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
        _audit(
            db, user_id, now, "transfer_committed", "allowed", "mfa_verified", "posted",
            challenge_id=challenge_id, order_id=order, amount_cents=amount,
            balance_before_cents=balance, balance_after_cents=balance - amount,
        )
        return "posted"
