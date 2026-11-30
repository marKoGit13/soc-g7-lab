import json
import re
from dataclasses import dataclass
from urllib.request import Request, urlopen
from uuid import uuid4

MODEL = "qwen3:1.7b"
OLLAMA_URL = "http://ollama:11434/api/generate"
_STEP_PREFIX = re.compile(r'^\s*\{\s*"paso"\s*:\s*"([^"\\]*)')


class AnalysisError(RuntimeError):
    pass


@dataclass(frozen=True)
class Analysis:
    id: str
    correlation_id: str
    model: str
    verified_fact: str
    result: str
    summary: str
    event_id: str
    guide_citation: str
    uncertainty: str
    next_step: str
    generated: bool
    diagnostic: str = ""


def _generate(payload, on_chunk=None):
    request = Request(
        OLLAMA_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    text = ""
    try:
        with urlopen(request, timeout=60) as stream:
            for line in stream:
                if not line.strip():
                    continue
                frame = json.loads(line)
                if not isinstance(frame, dict) or frame.get("error"):
                    raise AnalysisError("Ollama devolvió un error durante la generación.")
                chunk = frame.get("response", "")
                if not isinstance(chunk, str):
                    raise AnalysisError("Ollama devolvió un fragmento inválido.")
                text += chunk
                if len(text) > 4096:
                    raise AnalysisError("La respuesta de Ollama superó el tamaño permitido.")
                if chunk and on_chunk:
                    on_chunk(text)
                if frame.get("done") is True:
                    try:
                        return json.loads(text)
                    except ValueError as error:
                        message = (
                            "Ollama agotó el límite de generación."
                            if frame.get("done_reason") == "length"
                            else "Ollama devolvió JSON inválido."
                        )
                        raise AnalysisError(message) from error
    except (OSError, ValueError) as error:
        raise AnalysisError("No se pudo leer la respuesta de Ollama.") from error
    raise AnalysisError("Ollama cerró el flujo sin completar la respuesta.")


def _primary_event(events):
    outcomes = (
        ("S2-R2", "integrity_mismatch", "denied", None),
        ("S2-R2", "approval_hash_mismatch", "denied", None),
        ("S2-R2", "integrity_missing", "denied", None),
        ("S2-R2", "integrity_verified", "allowed", "posted"),
        ("S1-R1", "transfer_committed", "allowed", "posted"),
        ("S1-R1", "mfa_denied", "denied", None),
        ("S1-R2", "movements_allowed", "allowed", "returned"),
        ("S1-R2", "movements_denied", "denied", "blocked"),
        ("S2-R1", "payroll_committed", "allowed", "posted"),
        ("S2-R1", "payroll_denied", "denied", None),
        ("S2-R1", "approval_denied", "denied", None),
        ("S2-R1", "approval_accepted", "allowed", None),
    )
    for case_id, action, decision, state in outcomes:
        for event in reversed(events):
            if (
                event.get("case_id") == case_id
                and event.get("action") == action
                and event.get("decision") == decision
                and (state is None or event.get("resulting_state") == state)
            ):
                return event
    raise AnalysisError("Evidencia insuficiente para determinar el resultado del incidente.")


def _verified_fact(event):
    action = event["action"]
    if action in ("movements_allowed", "movements_denied"):
        result, statement = (
            ("permitida", "Se permitió la consulta de movimientos")
            if action == "movements_allowed" else
            ("denegada", "Se denegó la consulta de movimientos")
        )
        account = event.get("object_id")
        target = f" de la cuenta {account}" if account else ""
        rows = event.get("rows_returned")
        count = f" Movimientos devueltos: {rows}." if type(rows) is int and rows >= 0 else ""
        return result, f"{statement}{target}.{count}"

    if event.get("case_id") == "S2-R2":
        batch = event.get("object_id") or "indicado"
        version = event.get("version")
        scope = f"lote {batch}" + (f" v{version}" if type(version) is int else "")
        if action == "integrity_verified":
            return "verificada", f"La huella recalculada del {scope} coincide con la huella aprobada."
        reasons = {
            "integrity_mismatch": "las huellas aprobada y recalculada difieren",
            "approval_hash_mismatch": "una aprobación está vinculada a otra huella",
            "integrity_missing": "falta evidencia de integridad vinculada a las firmas",
        }
        return "bloqueada", f"Se bloqueó la operación del {scope} porque {reasons[action]}."

    if event.get("case_id") == "S2-R1":
        outcomes = {
            "payroll_committed": ("pagada", "Se registró el pago simulado"),
            "payroll_denied": ("denegada", "Se denegó la ejecución"),
            "approval_accepted": ("aprobación registrada", "Se registró una aprobación"),
            "approval_denied": ("aprobación denegada", "Se denegó la aprobación"),
        }
        result, statement = outcomes[action]
        batch = event.get("object_id")
        version = event.get("version")
        target = f" del lote {batch}" if batch else ""
        if type(version) is int and version > 0:
            target += f" v{version}"
        reasons = {
            "insufficient_approvals": "por aprobaciones insuficientes",
            "duplicate_approval": "porque esa persona ya aprobó la versión",
            "preparer_cannot_approve": "por conflicto con el rol preparador",
            "executor_conflict": "por conflicto de roles",
            "role_not_allowed": "porque el rol no permite la acción",
            "already_posted": "porque el lote ya tiene un pago registrado",
            "version_changed": "porque cambió la versión",
        }
        detail = reasons.get(event.get("reason_code"), "")
        count, required = event.get("distinct_approvals"), event.get("required_approvals")
        approvals = f" Aprobaciones válidas: {count} de {required}." if (
            type(count) is int and type(required) is int
        ) else ""
        cents = event.get("amount_cents")
        if action == "payroll_committed" and type(cents) is int and cents > 0:
            units, decimals = divmod(cents, 100)
            detail = f"por S/ {units}.{decimals:02d}"
        qualified = f" {detail}" if detail else ""
        return result, f"{statement}{target}{qualified}.{approvals}"

    order = event.get("object_id")
    order_text = f"de la orden {order}" if order else "de la transferencia"
    if event["action"] == "transfer_committed":
        cents = event.get("amount_cents")
        units, decimals = divmod(cents, 100) if type(cents) is int and cents > 0 else (None, None)
        amount = f" por S/ {units}.{decimals:02d}" if units is not None else ""
        return "registrada", f"Se registró la transferencia {order_text}{amount}."

    reasons = {
        "missing": "faltó el código del autenticador",
        "invalid": "el código era incorrecto",
        "expired": "venció el desafío",
        "locked": "se agotaron los intentos",
        "reused": "el código ya se había usado",
        "challenge_consumed": "la verificación ya estaba consumida",
        "not_enrolled": "faltaba configurar el autenticador",
        "insufficient": "el saldo era insuficiente",
    }
    reason = reasons.get(event.get("reason_code"))
    detail = f" porque {reason}" if reason else ""
    return "rechazada", f"Se rechazó la confirmación {order_text}{detail}."


RECOMMENDATIONS = {
    "mfa_denied": ("Revisar el motivo del rechazo MFA.", "Comprobar el estado y saldo de la orden."),
    "transfer_committed": ("Contrastar el importe con el asiento.", "Comprobar el débito de la orden."),
    "movements_denied": ("Comprobar el actor y la cuenta solicitada.", "Revisar el motivo de denegación."),
    "movements_allowed": ("Contrastar la titularidad y el conteo.", "Comprobar el actor y la cuenta solicitada."),
    "payroll_denied": ("Revisar el motivo del bloqueo de pago.", "Contrastar las firmas de la versión."),
    "payroll_committed": ("Contrastar el asiento y el importe.", "Verificar las firmas de la versión."),
    "approval_accepted": ("Comprobar cuántas firmas faltan.", "Revisar quién firmó esta versión."),
    "approval_denied": ("Revisar el motivo del rechazo.", "Verificar el rol y la versión del lote."),
    "integrity_verified": ("Buscar el asiento de la correlación.", "Contrastar las huellas de la versión."),
    "integrity_mismatch": ("Comparar ambas huellas de la versión.", "Revisar las firmas de la versión."),
    "approval_hash_mismatch": ("Revisar la huella ligada a cada firma.", "Contrastar la versión del lote."),
    "integrity_missing": ("Buscar la huella y las firmas de la versión.", "Revisar la evidencia de integridad."),
}


def analyze_case(events, sections, *, on_progress=None):
    events = tuple(events)
    if not events or len({event.get("correlation_id") for event in events}) != 1:
        raise AnalysisError("Selecciona una correlación con evidencia de un incidente.")
    primary = _primary_event(events)
    if not primary.get("event_id") or not primary.get("correlation_id"):
        raise AnalysisError("La evidencia no contiene identificadores verificables.")

    result, fact = _verified_fact(primary)
    keys = {primary["action"], primary.get("reason_code")}
    guide = next((section for section in sections if keys & section.keys
                  and (not section.case_ids or primary["case_id"] in section.case_ids)), None)
    if guide is None:
        raise AnalysisError("Evidencia insuficiente: falta una sección de guía para el evento decisivo.")

    steps = RECOMMENDATIONS[primary["action"]]
    schema = {
        "type": "object",
        "properties": {"paso": {"type": "string", "enum": list(steps)}},
        "required": ["paso"],
        "additionalProperties": False,
    }
    context = json.dumps({
        "hecho": fact,
        "motivo": primary.get("reason_code"),
        "guía": guide.text[:375],
        "opciones": steps,
    }, ensure_ascii=False)
    prompt = (
        "Selecciona el siguiente paso de revisión más pertinente para el hecho y la guía. "
        "Devuelve solo un objeto JSON con la clave paso. Copia una opción literal, sin agregar texto.\n"
        f"{context}"
    )

    def preview(text):
        match = _STEP_PREFIX.match(text)
        if match and any(step.startswith(match[1]) for step in steps):
            on_progress(match[1])

    payload = {
        "model": MODEL, "prompt": prompt, "stream": True, "think": False, "format": schema,
        "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 128},
    }
    diagnostic = ""
    try:
        response = _generate(payload, preview) if on_progress else _generate(payload)
        if not isinstance(response, dict) or set(response) != {"paso"} or response["paso"] not in steps:
            raise AnalysisError("Ollama no devolvió una recomendación permitida.")
        step = response["paso"]
    except AnalysisError as error:
        diagnostic = str(error)
        step = steps[0]

    return Analysis(
        id=f"analysis-{uuid4().hex}", correlation_id=primary["correlation_id"], model=MODEL,
        verified_fact=fact, result=result, summary=fact, event_id=primary["event_id"],
        guide_citation=guide.citation, uncertainty="", next_step=step,
        generated=not diagnostic, diagnostic=diagnostic,
    )
