from contextlib import closing
from dataclasses import dataclass

from bank.db import connect


@dataclass(frozen=True)
class Stage:
    name: str
    detail: str
    status: str


def _event_stage(name, event, detail):
    if not event:
        return Stage(name, detail, "pending")
    status = "blocked" if event["decision"] == "denied" else "done"
    return Stage(name, event.get("actor_id") or detail, status)


def _review_stages(analyzed, reviewed, running, analyst=None):
    return (
        Stage("Análisis SOC", analyst or "Asistente SOC",
              "active" if running else "done" if analyzed or reviewed else "pending"),
        Stage("Validación humana", "Veredicto guardado" if reviewed else "Revisión del analista",
              "done" if reviewed else "pending"),
    )


def decision_flow(trace, analyzed=False, reviewed=False, running=False, *, case_id=None):
    def last(*actions):
        return next((event for event in reversed(trace) if event["action"] in actions), None)

    if case_id == "S1-R1" or any(event.get("case_id") == "S1-R1" for event in trace):
        payment = last("transfer_committed")
        verified = last("mfa_verified", "mfa_denied")
        if payment:
            verified = next((event for event in reversed(trace) if event["action"] == "mfa_verified"), None)
        steps = (
            _event_stage("Solicitud", last("transfer_requested"), "Cliente"),
            _event_stage("Verificación MFA", verified, "Código TOTP"),
            _event_stage("Transferencia", payment, "Asiento de la orden"),
        )
    else:
        decision = last("movements_allowed", "movements_denied")
        steps = (
            Stage("Consulta", (decision or {}).get("object_id") or "Movimientos", "done" if decision else "pending"),
            _event_stage("Control de titularidad", decision, "Cuenta solicitada"),
        )
    return (*steps, *_review_stages(analyzed, reviewed, running))


def payroll_flow(user_id, batch_id, version, *, correlation_id=None, running=False):
    with closing(connect()) as db, db:
        db.execute("BEGIN")
        batch = db.execute(
            """
            SELECT b.prepared_by, b.version FROM payroll_batches b
            JOIN users u ON u.id = ?
            WHERE b.id = ? AND b.version >= ? AND (
                u.role = 'analista' OR (
                    u.company_id = b.company_id AND u.role IN ('preparador', 'aprobador', 'ejecutor')
                )
            )
            """,
            (user_id, batch_id, version),
        ).fetchone()
        if not batch:
            return ()

        events = [
            dict(row) for row in db.execute(
                """
                SELECT seq, action, decision, actor_id, correlation_id
                FROM audit_events WHERE object_id = ? AND version = ? AND case_id IN ('S2-R1', 'S2-R2')
                ORDER BY seq
                """,
                (batch_id, version),
            )
        ]
        analyzed = {event["correlation_id"]: event for event in events if event["action"] == "soc_analyzed"}
        operations = [event for event in events if event["action"] != "soc_analyzed"]
        if correlation_id:
            selected = [event for event in operations if event["correlation_id"] == correlation_id]
            if selected:
                operations = [event for event in operations if event["seq"] <= selected[-1]["seq"]]

        def last(*actions):
            return next((event for event in reversed(operations) if event["action"] in actions), None)

        payment = (
            last("payroll_committed", "payroll_denied") if correlation_id
            else last("payroll_committed") or last("payroll_denied")
        )
        signed = list({event["actor_id"]: event for event in operations if event["action"] == "approval_accepted"}.values())
        signed.extend([None] * max(0, 2 - len(signed)))
        inspected = correlation_id or (payment or {}).get("correlation_id")
        review = db.execute(
            "SELECT 1 FROM soc_reviews WHERE correlation_id = ? LIMIT 1", (inspected,),
        ).fetchone()
        analyst = analyzed.get(inspected, {}).get("actor_id")
        check = last("integrity_verified", "integrity_mismatch", "integrity_missing", "approval_hash_mismatch")
        if payment and check and check["correlation_id"] != payment["correlation_id"]:
            check = next((event for event in reversed(operations)
                          if event["correlation_id"] == payment["correlation_id"]
                          and event["action"].startswith(("integrity_", "approval_hash_"))), None)
        prepared = last("payroll_submitted")
        initial = Stage("Solicitud", batch["prepared_by"], "done" if prepared or signed[0] or payment else "pending")

        return (
            initial,
            _event_stage("Primera aprobación", signed[0], "Firma 1"),
            _event_stage("Segunda aprobación", signed[1], "Firma 2"),
            _event_stage("Integridad", check, "Huella SHA-256"),
            _event_stage("Ejecución", payment, "Pago simulado"),
            *_review_stages(bool(analyst), bool(review), running, analyst),
        )
