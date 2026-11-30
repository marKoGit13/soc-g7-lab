from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from bank.audit import write_event
from bank.db import connect

REQUIRED_APPROVALS = 2
PAYROLL_ROLES = ("preparador", "aprobador", "ejecutor")


@dataclass(frozen=True)
class PayrollDecision:
    allowed: bool
    reason: str
    state: str
    approvals: int | None
    amount_cents: int | None = None


def _valid_approvals(db, batch):
    return db.execute(
        """
        SELECT COUNT(*)
        FROM payroll_approvals p
        JOIN users u ON u.id = p.approver_id
        WHERE p.batch_id = ? AND p.version = ? AND u.company_id = ?
            AND u.role = 'aprobador' AND u.id <> ?
        """,
        (batch["id"], batch["version"], batch["company_id"], batch["prepared_by"]),
    ).fetchone()[0]


def _items(db, batch_id):
    return db.execute(
        """
        SELECT beneficiary_id, amount_cents FROM payroll_items
        WHERE batch_id = ? ORDER BY beneficiary_id
        """,
        (batch_id,),
    ).fetchall()


def list_batches(user_id):
    with closing(connect()) as db, db:
        db.execute("BEGIN")
        rows = db.execute(
            """
            SELECT b.* FROM payroll_batches b
            JOIN users u ON u.id = ? AND u.company_id = b.company_id
            WHERE u.role IN ('preparador', 'aprobador', 'ejecutor')
            ORDER BY b.id
            """,
            (user_id,),
        ).fetchall()
        return [
            dict(batch) | {"approvals": _valid_approvals(db, batch), "items": _items(db, batch["id"])}
            for batch in rows
        ]


def _denied(batch, count, reason):
    return PayrollDecision(False, reason, batch["status"] if batch else "unavailable", count)


def _signed(db, batch, user_id):
    return db.execute(
        "SELECT 1 FROM payroll_approvals WHERE batch_id = ? AND version = ? AND approver_id = ?",
        (batch["id"], batch["version"], user_id),
    ).fetchone() is not None


def _submit(db, actor, batch, count, _ts_utc):
    if actor["id"] != batch["prepared_by"]:
        return _denied(batch, count, "preparer_required")
    if batch["status"] != "draft":
        return _denied(batch, count, "invalid_state")
    if not _items(db, batch["id"]):
        return _denied(batch, count, "empty_batch")
    db.execute("UPDATE payroll_batches SET status = 'pending_approval' WHERE id = ?", (batch["id"],))
    return PayrollDecision(True, "submitted_for_approval", "pending_approval", count)


def _approve(db, actor, batch, count, ts_utc):
    if actor["id"] == batch["prepared_by"]:
        return _denied(batch, count, "preparer_cannot_approve")
    if _signed(db, batch, actor["id"]):
        return _denied(batch, count, "duplicate_approval")
    if batch["status"] != "pending_approval":
        return _denied(batch, count, "invalid_state")

    db.execute(
        """
        INSERT INTO payroll_approvals (batch_id, version, approver_id, approved_at_utc)
        VALUES (?, ?, ?, ?)
        """,
        (batch["id"], batch["version"], actor["id"], ts_utc),
    )
    approvals = count + 1
    if approvals >= REQUIRED_APPROVALS:
        db.execute("UPDATE payroll_batches SET status = 'approved' WHERE id = ?", (batch["id"],))
        return PayrollDecision(True, "second_approval_registered", "approved", approvals)
    return PayrollDecision(True, "approval_registered", "pending_approval", approvals)


def _execute(db, actor, batch, count, ts_utc):
    if actor["id"] == batch["prepared_by"] or _signed(db, batch, actor["id"]):
        return _denied(batch, count, "executor_conflict")
    if batch["status"] == "posted" or db.execute(
        "SELECT 1 FROM payroll_ledger WHERE batch_id = ?", (batch["id"],)
    ).fetchone():
        return _denied(batch, count, "already_posted")
    if count < REQUIRED_APPROVALS:
        return _denied(batch, count, "insufficient_approvals")
    if batch["status"] != "approved":
        return _denied(batch, count, "invalid_state")

    amount = sum(item["amount_cents"] for item in _items(db, batch["id"]))
    if amount <= 0:
        return _denied(batch, count, "empty_batch")
    db.execute(
        """
        INSERT INTO payroll_ledger (batch_id, version, executed_by, amount_cents, posted_at_utc)
        VALUES (?, ?, ?, ?, ?)
        """,
        (batch["id"], batch["version"], actor["id"], amount, ts_utc),
    )
    db.execute("UPDATE payroll_batches SET status = 'posted' WHERE id = ?", (batch["id"],))
    return PayrollDecision(True, "payroll_registered", "posted", count, amount)


ACTIONS = {
    "submit": ("preparador", _submit, "payroll_submitted", "payroll_submission_denied"),
    "approve": ("aprobador", _approve, "approval_accepted", "approval_denied"),
    "execute": ("ejecutor", _execute, "payroll_committed", "payroll_denied"),
}


def perform_action(user_id, batch_id, version, action):
    role, operation, accepted_event, denied_event = ACTIONS[action]
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        now = datetime.now(timezone.utc)
        ts_utc = now.isoformat().replace("+00:00", "Z")
        actor = db.execute("SELECT id, role, company_id FROM users WHERE id = ?", (user_id,)).fetchone()
        batch = db.execute(
            "SELECT * FROM payroll_batches WHERE id = ? AND company_id = ?",
            (batch_id, actor["company_id"]),
        ).fetchone() if actor and actor["role"] in PAYROLL_ROLES else None
        count = _valid_approvals(db, batch) if batch else None

        if not batch:
            result = _denied(batch, count, "payroll_unavailable")
        elif actor["role"] != role:
            result = _denied(batch, count, "role_not_allowed")
        elif batch["version"] != version:
            result = _denied(batch, count, "version_changed")
        else:
            result = operation(db, actor, batch, count, ts_utc)

        write_event(
            db, now=int(now.timestamp()), correlation_id=f"corr-{uuid4().hex}", case_id="S2-R1",
            actor_id=actor["id"] if actor else None, rol=actor["role"] if actor else "unknown",
            action=accepted_event if result.allowed else denied_event,
            object_id=batch["id"] if batch else None,
            decision="allowed" if result.allowed else "denied",
            reason_code=result.reason, resulting_state=result.state,
            version=batch["version"] if batch else None, distinct_approvals=result.approvals,
            required_approvals=REQUIRED_APPROVALS, amount_cents=result.amount_cents,
        )
        return result
