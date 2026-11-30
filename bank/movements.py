import re
from contextlib import closing
from time import time
from uuid import uuid4

from bank.audit import write_event
from bank.db import connect

ACCOUNT_ID = re.compile(r"C-[0-9]{1,12}")


def list_movements(user_id, requested_account):
    account_id = requested_account.strip().upper()
    valid_id = ACCOUNT_ID.fullmatch(account_id) is not None
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        actor = db.execute("SELECT id, role FROM users WHERE id = ?", (user_id,)).fetchone()
        rows = []
        if valid_id and actor and actor["role"] == "cliente":
            rows = db.execute(
                """
                SELECT m.id, m.ts_utc, m.description, m.amount_cents
                FROM accounts a
                LEFT JOIN movements m ON m.account_id = a.id
                WHERE a.id = ? AND a.owner_id = ?
                ORDER BY m.ts_utc DESC, m.id DESC
                """,
                (account_id, actor["id"]),
            ).fetchall()

        allowed = bool(rows)
        movements = [dict(row) for row in rows if row["id"] is not None]
        write_event(
            db, now=int(time()), correlation_id=f"corr-{uuid4().hex}", case_id="S1-R2",
            actor_id=actor["id"] if actor else None, rol=actor["role"] if actor else "unknown",
            action="movements_allowed" if allowed else "movements_denied",
            object_id=account_id if valid_id else None,
            decision="allowed" if allowed else "denied",
            reason_code="account_owner_verified" if allowed else "account_access_denied",
            resulting_state="returned" if allowed else "blocked",
            rows_returned=len(movements),
        )
        return movements if allowed else None
