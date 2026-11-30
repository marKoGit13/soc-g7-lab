import json
import os
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from bank.db import connect

AUDIT_PATH = Path("/data/audit/events.jsonl")

EVENT_FIELDS = (
    "event_id", "ts_utc", "run_id", "correlation_id", "case_id", "source", "phase",
    "actor_id", "rol", "action", "object_id", "decision", "reason_code", "resulting_state",
    "amount_cents", "balance_before_cents", "balance_after_cents", "rows_returned",
    "version", "distinct_approvals", "required_approvals", "approved_sha256", "observed_sha256",
)


def write_event(
    db, *, now, correlation_id, case_id, actor_id, rol, action, object_id,
    decision, reason_code, resulting_state, amount_cents=None,
    balance_before_cents=None, balance_after_cents=None, rows_returned=None,
    version=None, distinct_approvals=None, required_approvals=None,
    approved_sha256=None, observed_sha256=None,
):
    db.execute(
        """
        INSERT INTO audit_events (
            event_id, ts_utc, run_id, correlation_id, case_id, source, phase,
            actor_id, rol, action, object_id, decision, reason_code, resulting_state,
            amount_cents, balance_before_cents, balance_after_cents, rows_returned,
            version, distinct_approvals, required_approvals, approved_sha256, observed_sha256
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(correlation_id)
        WHERE action = 'transfer_requested' AND decision = 'allowed'
        DO NOTHING
        """,
        (
            f"evt-{uuid4().hex}",
            datetime.fromtimestamp(now, timezone.utc).isoformat().replace("+00:00", "Z"),
            os.environ.get("SOC_RUN_ID", "demo-ec2"),
            correlation_id, case_id, "lab_app", "after", actor_id, rol, action, object_id,
            decision, reason_code, resulting_state, amount_cents,
            balance_before_cents, balance_after_cents, rows_returned,
            version, distinct_approvals, required_approvals, approved_sha256, observed_sha256,
        ),
    )


def export_audit(destination=AUDIT_PATH):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with closing(connect()) as db, db:
        # Keep writers and parallel exports from replacing a newer snapshot with an older one.
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute(f"SELECT {', '.join(EVENT_FIELDS)} FROM audit_events ORDER BY seq")
        stream = NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=destination.parent, delete=False,
        )
        temporary_path = Path(stream.name)
        try:
            with stream:
                for row in cursor:
                    event = {key: value for key, value in dict(row).items() if value is not None}
                    stream.write(json.dumps(event, ensure_ascii=False) + "\n")
                    count += 1
                stream.flush()
                os.fsync(stream.fileno())
            temporary_path.replace(destination)
        finally:
            temporary_path.unlink(missing_ok=True)
    return count
