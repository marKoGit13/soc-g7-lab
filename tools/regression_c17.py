import json
from contextlib import closing
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from pyotp import TOTP, random_base32

from bank.audit import export_audit
from bank.db import connect
from bank.movements import list_movements
from bank.payroll import perform_action
from bank.transfer_mfa import confirm_transfer, request_challenge
from soc.retrieval import read_events
from tools.seed import FIXTURE_PATH, seed

OUTPUT = Path("/data/regression/C17-auditoria.jsonl")
CASES = {
    "S1-R1": (
        ("mfa_denied", "missing", "T-001"),
        ("transfer_committed", "mfa_verified", "T-001"),
    ),
    "S1-R2": (
        ("movements_denied", "account_access_denied", "C-202"),
        ("movements_allowed", "account_owner_verified", "C-101"),
    ),
    "S2-R1": (
        ("payroll_denied", "insufficient_approvals", "L-001"),
        ("payroll_committed", "payroll_registered", "L-001"),
    ),
    "S2-R2": (
        ("integrity_mismatch", "integrity_mismatch", "L-002"),
        ("integrity_verified", "integrity_verified", "L-002"),
    ),
}


def require(condition, message):
    if not condition:
        raise SystemExit(f"C17: {message}")


def transfer_state():
    with closing(connect()) as db:
        status = db.execute("SELECT status FROM transfers WHERE id = 'T-001'").fetchone()[0]
        balance = db.execute("SELECT balance_cents FROM accounts WHERE id = 'C-101'").fetchone()[0]
        debits = db.execute("SELECT COUNT(*) FROM movements WHERE id = 'T-001-debit'").fetchone()[0]
    return status, balance, debits


def payroll_entries(batch_id):
    with closing(connect()) as db:
        return [row["amount_cents"] for row in db.execute(
            "SELECT amount_cents FROM payroll_ledger WHERE batch_id = ?", (batch_id,),
        )]


def verify_mfa():
    secret = random_base32()
    timestamp = datetime.now(timezone.utc)
    with closing(connect()) as db:
        db.execute("INSERT INTO totp_credentials(user_id, secret) VALUES (?, ?)", ("P-01", secret))

    require(transfer_state() == ("pending", 35000, 0), "estado inicial inesperado en T-001")
    with patch("bank.transfer_mfa.time", return_value=timestamp.timestamp()):
        status, challenge = request_challenge("P-01", "T-001")
        require(status == "ready", "no se creó el desafío MFA")
        require(confirm_transfer("P-01", challenge, "") == "missing", "el código vacío no se rechazó")
        require(transfer_state() == ("pending", 35000, 0), "el rechazo cambió el saldo o el asiento")
        code = TOTP(secret).at(timestamp)
        require(confirm_transfer("P-01", challenge, code) == "posted", "el MFA válido no registró T-001")
        require(confirm_transfer("P-01", challenge, code) == "unavailable", "se aceptó una repetición")
        require(transfer_state() == ("posted", 30000, 1), "T-001 no terminó con un débito y saldo S/ 300")


def verify_movements():
    own = list_movements("P-01", "C-101")
    require(own is not None and len(own) == 4, "C-101 debe devolver sus cuatro movimientos")
    require(list_movements("P-01", "C-202") is None, "la consulta de C-202 no se bloqueó")


def payroll(user, batch, operation):
    return perform_action(user, batch, 1, operation)


def begin_payroll(batch):
    require(payroll("PRE-01", batch, "submit").allowed, f"{batch} no se envió a aprobación")
    first = payroll("APR-01", batch, "approve")
    require(first.allowed and first.approvals == 1, f"falta primera aprobación de {batch}")


def second_approval(batch):
    second = payroll("APR-02", batch, "approve")
    require(second.allowed and second.approvals == 2, f"faltan dos firmas distintas para {batch}")


def verify_approvals():
    batch = "L-001"
    begin_payroll(batch)
    blocked = payroll("EXE-01", batch, "execute")
    require(
        not blocked.allowed and blocked.reason == "insufficient_approvals" and blocked.approvals == 1,
        "L-001 con una sola firma no se bloqueó",
    )
    require(payroll_entries(batch) == [], "L-001 con una firma creó un asiento")
    second_approval(batch)
    require(payroll("EXE-01", batch, "execute").allowed, "L-001 con dos firmas no se pagó")
    require(payroll_entries(batch) == [200000], "L-001 debe tener un solo asiento por S/ 2,000")


def verify_integrity():
    batch = "L-002"
    begin_payroll(batch)
    second_approval(batch)
    # Sustituye la salida del cálculo solo durante la prueba aislada.
    with patch("bank.payroll.content_sha256", return_value="f" * 64):
        blocked = payroll("EXE-01", batch, "execute")
    require(
        not blocked.allowed and blocked.reason == "integrity_mismatch"
        and blocked.approved_sha256 != blocked.observed_sha256,
        "la discrepancia simulada de L-002 no se bloqueó",
    )
    require(payroll_entries(batch) == [], "la discrepancia generó un asiento")
    paid = payroll("EXE-01", batch, "execute")
    require(
        paid.allowed and bool(paid.approved_sha256) and paid.approved_sha256 == paid.observed_sha256,
        "L-002 íntegra no superó la comparación",
    )
    require(payroll("EXE-01", batch, "execute").reason == "already_posted", "se aceptó otro pago de L-002")
    require(payroll_entries(batch) == [200000], "L-002 debe tener un solo asiento")


def evidence_event(events, case_id, expected, decision):
    action, reason, object_id = expected
    matches = [
        event for event in events
        if (event["case_id"], event["action"], event["reason_code"],
            event.get("object_id"), event["decision"]) == (case_id, action, reason, object_id, decision)
    ]
    require(len(matches) == 1, f"se esperaba un evento {action}/{reason} para {case_id}")
    return matches[0]


def main():
    now = datetime.now(timezone.utc)
    run_id = f"regression-{now:%Y%m%dT%H%M%SZ}-{uuid4().hex[:6]}"
    fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    passwords = {user_id: "credencial temporal de regresión" for user_id, _, _ in fixtures["users"]}

    with TemporaryDirectory(prefix="soc-c17-") as path:
        directory = Path(path)
        with patch("bank.db.DATABASE_PATH", directory / "regression.sqlite3"), patch.dict(
            "os.environ", {"SOC_RUN_ID": run_id},
        ):
            with patch("sys.stdin", StringIO(json.dumps(passwords))):
                seed(fixtures)
            verify_mfa()
            verify_movements()
            verify_approvals()
            verify_integrity()

            snapshot = directory / "audit.jsonl"
            export_audit(snapshot)
            events = read_events(snapshot)
            require(
                all(event["source"] == "lab_app" and event["phase"] == "after" and event["run_id"] == run_id
                    for event in events),
                "la evidencia no corresponde a esta ejecución",
            )
            ids = [event["event_id"] for event in events]
            require(len(ids) == len(set(ids)) and all(eid.startswith("evt-") for eid in ids), "IDs de auditoría inválidos")

            print(f"Run ID: {run_id}")
            for case_id, (negative, positive) in CASES.items():
                denied = evidence_event(events, case_id, negative, "denied")
                allowed = evidence_event(events, case_id, positive, "allowed")
                print(f"{case_id} | rechazo {denied['event_id']} ({denied['action']}) | "
                      f"permitido {allowed['event_id']} ({allowed['action']})")
            count = export_audit(OUTPUT)
            print(f"Evidencia JSONL: {count} eventos, origen lab_app, fase after.")
            print("OK C17: cuatro controles, ocho resultados verificados.")


if __name__ == "__main__":
    main()
