from contextlib import closing
from pathlib import Path

from bank.db import connect
from bank.payroll import PAYROLL_ROLES, list_batches
from soc.catalogue import CASES, CASES_GUIDES
from soc.workflow import Stage, decision_flow

PAYROLL_NODES = (
    ("Solicitud", "PRE-01"),
    ("Primera aprobación", "APR-01"),
    ("Segunda aprobación", "APR-02"),
    ("Integridad", "Huella SHA-256"),
    ("Ejecución", "EXE-01"),
    ("Análisis SOC", "Ollama"),
    ("Validación humana", "SOC-01"),
)


def empty_steps(case_id):
    if case_id.startswith("S2"):
        return tuple(Stage(label, detail, "pending") for label, detail in PAYROLL_NODES)
    return decision_flow((), case_id=case_id)


def guide_text(case_id):
    directory = Path(__file__).resolve().parents[1] / "guides"
    guide = CASES_GUIDES[case_id]
    return guide, (directory / f"{guide}.md").read_text(encoding="utf-8")


def personal_events(user_id, case_id):
    with closing(connect()) as db:
        return [
            dict(row) for row in db.execute(
                """
                SELECT * FROM (
                    SELECT * FROM audit_events
                    WHERE case_id = ? AND actor_id = ? ORDER BY seq DESC LIMIT 60
                ) ORDER BY seq
                """,
                (case_id, user_id),
            )
        ]


def personal_progress(events, case_id):
    if not events:
        return empty_steps(case_id)
    correlation = events[-1]["correlation_id"]
    trace = [event for event in events if event["correlation_id"] == correlation]
    with closing(connect()) as db:
        analyzed = db.execute(
            "SELECT 1 FROM audit_events WHERE correlation_id = ? AND action = 'soc_analyzed' LIMIT 1",
            (correlation,),
        ).fetchone()
        reviewed = db.execute(
            "SELECT 1 FROM soc_reviews WHERE correlation_id = ? LIMIT 1", (correlation,),
        ).fetchone()
    return decision_flow(trace, bool(analyzed), bool(reviewed), case_id=case_id)


def payroll_data(user_id, role, case_id):
    if role not in PAYROLL_ROLES:
        return None, []
    target = CASES[case_id].object_id
    batch = next((row for row in list_batches(user_id) if row["id"] == target), None)
    if batch is None:
        return None, []
    with closing(connect()) as db:
        events = [
            dict(row) for row in db.execute(
                """
                SELECT * FROM (
                    SELECT * FROM audit_events
                    WHERE object_id = ? AND version = ? AND case_id IN ('S2-R1', 'S2-R2')
                    ORDER BY seq DESC LIMIT 60
                ) ORDER BY seq
                """,
                (target, batch["version"]),
            )
        ]
    return batch, events


def suggested_actor(case_id, events, batch=None):
    actions = {event["action"] for event in events}
    if case_id == "S1-R1":
        return ("SOC-01", "Analiza el intento y registra el veredicto.") if "transfer_committed" in actions else (
            "P-01", "Solicita el código. Muestra el rechazo y luego confirma con un código válido.")
    if case_id == "S1-R2":
        return ("SOC-01", "Compara la consulta denegada y la permitida.") if {
            "movements_allowed", "movements_denied",
        } <= actions else ("P-01", "Compara la consulta a C-202 con la consulta a C-101.")
    if batch is None or batch["status"] == "draft":
        return "PRE-01", "Envía a aprobación la versión vigente."
    if batch["status"] == "posted":
        return "SOC-01", "Cita el evento de pago o de integridad y guarda el veredicto."
    if batch["approvals"] == 0:
        return "APR-01", "Registra la primera firma."
    if batch["approvals"] == 1:
        if case_id == "S2-R1" and "payroll_denied" not in actions:
            return "EXE-01", "Intenta ejecutar con una firma para comprobar el bloqueo."
        signed = {event["actor_id"] for event in events if event["action"] == "approval_accepted"}
        return ("APR-01" if "APR-02" in signed else "APR-02"), "Registra la segunda firma."
    if case_id == "S2-R2" and batch["version"] == 1:
        return "PRE-01", "Crea una nueva versión y verifica que vuelve a cero firmas."
    return "EXE-01", "Ejecuta el pago de la versión aprobada."
