from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hmac import compare_digest
from uuid import uuid4

from bank.audit import write_event
from bank.db import connect
from bank.payroll_integrity import content_sha256

REQUIRED_APPROVALS = 2
MAX_SQLITE_CENTS = 2**63 - 1
PAYROLL_ROLES = ("preparador", "aprobador", "ejecutor")


@dataclass(frozen=True)
class PayrollDecision:
    allowed: bool
    reason: str
    state: str
    approvals: int | None
    amount_cents: int | None = None
    approved_sha256: str | None = None
    observed_sha256: str | None = None
    version: int | None = None


def _valid_approval_hashes(db, batch):
    rows = db.execute(
        """
        SELECT p.content_sha256
        FROM payroll_approvals p
        JOIN users u ON u.id = p.approver_id
        WHERE p.batch_id = ? AND p.version = ? AND u.company_id = ?
            AND u.role = 'aprobador' AND u.id <> ?
        """,
        (batch["id"], batch["version"], batch["company_id"], batch["prepared_by"]),
    ).fetchall()
    return [row["content_sha256"] for row in rows]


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
            dict(batch) | {"approvals": len(_valid_approval_hashes(db, batch)), "items": _items(db, batch["id"])}
            for batch in rows
        ]


def _denied(batch, count, reason):
    return PayrollDecision(False, reason, batch["status"] if batch else "unavailable", count)


def _signed(db, batch, user_id):
    return db.execute(
        "SELECT 1 FROM payroll_approvals WHERE batch_id = ? AND version = ? AND approver_id = ?",
        (batch["id"], batch["version"], user_id),
    ).fetchone() is not None


def _save_version(db, batch, items):
    db.executemany(
        """
        INSERT INTO payroll_version_items (batch_id, version, beneficiary_id, amount_cents)
        VALUES (?, ?, ?, ?) ON CONFLICT(batch_id, version, beneficiary_id) DO NOTHING
        """,
        ((batch["id"], batch["version"], item["beneficiary_id"], item["amount_cents"]) for item in items),
    )


def _revise(db, actor, batch, hashes, _ts_utc, *, beneficiary_id=None, amount_cents=None):
    count = len(hashes)
    if actor["id"] != batch["prepared_by"]:
        return _denied(batch, count, "preparer_required")
    if batch["status"] == "posted":
        return _denied(batch, count, "already_posted")
    if isinstance(amount_cents, str) and amount_cents.isascii() and amount_cents.isdecimal() and len(amount_cents) <= 19:
        amount_cents = int(amount_cents)
    if type(amount_cents) is not int or not 1 <= amount_cents <= MAX_SQLITE_CENTS:
        return _denied(batch, count, "invalid_amount")
    items = _items(db, batch["id"])
    current = next((item for item in items if item["beneficiary_id"] == beneficiary_id), None)
    if current is None:
        return _denied(batch, count, "beneficiary_unavailable")
    if sum(item["amount_cents"] for item in items) - current["amount_cents"] + amount_cents > MAX_SQLITE_CENTS:
        return _denied(batch, count, "invalid_amount")

    _save_version(db, batch, items)
    db.execute(
        "UPDATE payroll_items SET amount_cents = ? WHERE batch_id = ? AND beneficiary_id = ?",
        (amount_cents, batch["id"], beneficiary_id),
    )
    new_version = batch["version"] + 1
    db.execute("UPDATE payroll_batches SET version = ?, status = 'draft' WHERE id = ?", (new_version, batch["id"]))
    return PayrollDecision(True, "new_version_created", "draft", 0, version=new_version)


def _integrity_denial(batch, count, reason, approved, observed):
    return replace(_denied(batch, count, reason), approved_sha256=approved, observed_sha256=observed)


def _submit(db, actor, batch, hashes, _ts_utc):
    count = len(hashes)
    if actor["id"] != batch["prepared_by"]:
        return _denied(batch, count, "preparer_required")
    if batch["status"] != "draft":
        return _denied(batch, count, "invalid_state")
    items = _items(db, batch["id"])
    if not items:
        return _denied(batch, count, "empty_batch")
    _save_version(db, batch, items)
    db.execute("UPDATE payroll_batches SET status = 'pending_approval' WHERE id = ?", (batch["id"],))
    return PayrollDecision(True, "submitted_for_approval", "pending_approval", count)


def _approve(db, actor, batch, hashes, ts_utc):
    count = len(hashes)
    if actor["id"] == batch["prepared_by"]:
        return _denied(batch, count, "preparer_cannot_approve")
    if _signed(db, batch, actor["id"]):
        return _denied(batch, count, "duplicate_approval")
    if batch["status"] != "pending_approval":
        return _denied(batch, count, "invalid_state")

    items = _items(db, batch["id"])
    if not items:
        return _denied(batch, count, "empty_batch")
    observed = content_sha256(batch, items)
    if any(digest is None for digest in hashes):
        return _integrity_denial(batch, count, "integrity_missing", None, observed)
    for digest in hashes:
        if not compare_digest(digest, observed):
            return _integrity_denial(batch, count, "integrity_mismatch", digest, observed)

    db.execute(
        """
        INSERT INTO payroll_approvals (batch_id, version, approver_id, approved_at_utc, content_sha256)
        VALUES (?, ?, ?, ?, ?)
        """,
        (batch["id"], batch["version"], actor["id"], ts_utc, observed),
    )
    approvals = count + 1
    if approvals >= REQUIRED_APPROVALS:
        db.execute(
            "INSERT INTO payroll_seals (batch_id, version, approved_sha256) VALUES (?, ?, ?)",
            (batch["id"], batch["version"], observed),
        )
        db.execute("UPDATE payroll_batches SET status = 'approved' WHERE id = ?", (batch["id"],))
        return PayrollDecision(True, "second_approval_registered", "approved", approvals,
                               approved_sha256=observed, observed_sha256=observed)
    return PayrollDecision(True, "approval_registered", "pending_approval", approvals)


def _execute(db, actor, batch, hashes, ts_utc):
    count = len(hashes)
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

    items = _items(db, batch["id"])
    observed = content_sha256(batch, items)
    seal = db.execute(
        "SELECT approved_sha256 FROM payroll_seals WHERE batch_id = ? AND version = ?",
        (batch["id"], batch["version"]),
    ).fetchone()
    approved = seal["approved_sha256"] if seal else None
    if not approved or any(digest is None for digest in hashes):
        return _integrity_denial(batch, count, "integrity_missing", approved, observed)
    if not compare_digest(approved, observed):
        return _integrity_denial(batch, count, "integrity_mismatch", approved, observed)
    if any(not compare_digest(approved, digest) for digest in hashes):
        return _integrity_denial(batch, count, "approval_hash_mismatch", approved, observed)

    amount = sum(item["amount_cents"] for item in items)
    if not 1 <= amount <= MAX_SQLITE_CENTS:
        return _denied(batch, count, "invalid_amount")
    db.execute(
        """
        INSERT INTO payroll_ledger (batch_id, version, executed_by, amount_cents, posted_at_utc)
        VALUES (?, ?, ?, ?, ?)
        """,
        (batch["id"], batch["version"], actor["id"], amount, ts_utc),
    )
    db.execute("UPDATE payroll_batches SET status = 'posted' WHERE id = ?", (batch["id"],))
    return PayrollDecision(True, "payroll_registered", "posted", count, amount, approved, observed)


INTEGRITY_DENIALS = {"integrity_missing", "integrity_mismatch", "approval_hash_mismatch"}

ACTIONS = {
    "revise": ("preparador", _revise, "payroll_version_created", "payroll_revision_denied"),
    "submit": ("preparador", _submit, "payroll_submitted", "payroll_submission_denied"),
    "approve": ("aprobador", _approve, "approval_accepted", "approval_denied"),
    "execute": ("ejecutor", _execute, "payroll_committed", "payroll_denied"),
}


def perform_action(user_id, batch_id, version, action, **parameters):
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
        hashes = _valid_approval_hashes(db, batch) if batch else []
        count = len(hashes) if batch else None

        if not batch:
            result = _denied(batch, count, "payroll_unavailable")
        elif actor["role"] != role:
            result = _denied(batch, count, "role_not_allowed")
        elif batch["version"] != version:
            result = _denied(batch, count, "version_changed")
        else:
            result = operation(db, actor, batch, hashes, ts_utc, **parameters)

        audit_fields = dict(
            now=int(now.timestamp()), correlation_id=f"corr-{uuid4().hex}",
            actor_id=actor["id"] if actor else None, rol=actor["role"] if actor else "unknown",
            object_id=batch["id"] if batch else None,
            decision="allowed" if result.allowed else "denied",
            resulting_state=result.state,
            version=result.version if result.version is not None else (batch["version"] if batch else None),
            distinct_approvals=result.approvals, required_approvals=REQUIRED_APPROVALS,
            amount_cents=result.amount_cents, approved_sha256=result.approved_sha256,
            observed_sha256=result.observed_sha256,
        )
        if result.reason in INTEGRITY_DENIALS or (action == "execute" and result.allowed):
            integrity_event = "integrity_verified" if result.allowed else result.reason
            write_event(db, case_id="S2-R2", action=integrity_event, reason_code=integrity_event, **audit_fields)
        write_event(
            db, case_id="S2-R1", action=accepted_event if result.allowed else denied_event,
            reason_code=result.reason, **audit_fields,
        )
        return result
