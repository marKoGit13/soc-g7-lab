import json
import re
from dataclasses import dataclass
from urllib.request import Request, urlopen
from uuid import uuid4

MODEL = "qwen3:1.7b"
OLLAMA_URL = "http://ollama:11434/api/generate"
RESPONSE_FIELDS = {"resumen", "resultado", "evento", "guia", "incertidumbre", "siguiente_paso"}
INLINE_REFERENCE = re.compile(
    r"\[(?:evt-|EV6-|G-)|\b(?:evt-[a-z0-9-]+|EV6-[0-9-]+|G-[a-z0-9-]+\s+§)",
    flags=re.IGNORECASE,
)
INLINE_ALIAS = re.compile(r"\[([EG]\d+)\]|\b([EG]\d+)\b", flags=re.IGNORECASE)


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


def _generate(payload):
    request = Request(
        OLLAMA_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=60) as stream:
            response = json.load(stream)
    except (OSError, ValueError) as error:
        raise AnalysisError("Ollama no respondió con una salida utilizable.") from error
    if not isinstance(response, dict) or response.get("done") is not True:
        raise AnalysisError("La respuesta de Ollama quedó incompleta.")
    try:
        return response.get("model", MODEL), json.loads(response["response"])
    except (KeyError, TypeError, ValueError) as error:
        raise AnalysisError("Ollama devolvió una respuesta sin el formato esperado.") from error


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


def _format_schema(result, event_reference, guide_references):
    return {
        "type": "object",
        "properties": {
            "resumen": {"type": "string"},
            "resultado": {"type": "string", "enum": [result]},
            "evento": {"type": "string", "enum": [event_reference]},
            "guia": {"type": "string", "enum": sorted(guide_references)},
            "incertidumbre": {"type": "string"},
            "siguiente_paso": {"type": "string"},
        },
        "required": sorted(RESPONSE_FIELDS),
        "additionalProperties": False,
    }


def _validated_text(response, result, event_reference, guide_references, citations):
    if (
        not isinstance(response, dict)
        or response.keys() != RESPONSE_FIELDS
        or not all(isinstance(value, str) for value in response.values())
    ):
        raise AnalysisError("La respuesta de Ollama tiene campos incompletos o inválidos.")
    if response["resultado"] != result:
        raise AnalysisError("El resultado del modelo no coincide con la auditoría.")
    if response["evento"] != event_reference or response["guia"] not in guide_references:
        raise AnalysisError("La respuesta contiene citas sin respaldo en la evidencia recuperada.")

    text = tuple(response[key].strip() for key in ("resumen", "incertidumbre", "siguiente_paso"))
    if not text[0] or not text[2] or any(INLINE_REFERENCE.search(value) or len(value) > 600 for value in text):
        raise AnalysisError("El borrador presenta texto incompleto o referencias fuera de los campos de citas.")
    def resolve_alias(match):
        alias = (match.group(1) or match.group(2)).upper()
        if alias not in citations:
            raise AnalysisError("El borrador menciona una cita que falta en el contexto.")
        return citations[alias]

    return tuple(INLINE_ALIAS.sub(resolve_alias, value) for value in text)


def analyze_case(events, sections):
    events = tuple(events)
    if not events or len({event.get("correlation_id") for event in events}) != 1:
        raise AnalysisError("Selecciona una correlación con evidencia de un incidente.")
    primary = _primary_event(events)
    if not primary.get("event_id") or not primary.get("correlation_id"):
        raise AnalysisError("La evidencia no contiene identificadores verificables.")
    result, fact = _verified_fact(primary)
    event_keys = {primary["action"], primary.get("reason_code")}
    guides = {
        f"G{index}": section for index, section in enumerate(sections, 1)
        if event_keys & section.keys and (not section.case_ids or primary["case_id"] in section.case_ids)
    }
    if not guides:
        raise AnalysisError("Evidencia insuficiente: falta una sección de guía para el evento decisivo.")

    context_events = [primary] + [event for event in events[-5:] if event is not primary]
    event_context = [
        {key: event[key] for key in (
            "action", "reason_code", "resulting_state", "object_id", "amount_cents", "rows_returned",
            "version", "distinct_approvals", "required_approvals",
        ) if key in event}
        for event in context_events
    ]
    context = json.dumps({
        "hecho_verificado": fact,
        "huellas_coinciden": (
            primary["approved_sha256"] == primary["observed_sha256"]
            if primary.get("approved_sha256") and primary.get("observed_sha256") else None
        ),
        "eventos": {f"E{index}": event for index, event in enumerate(event_context, 1)},
        "guias": {alias: guide.text[:550] for alias, guide in guides.items()},
    }, ensure_ascii=False)
    prompt = (
        "Eres analista SOC de un laboratorio. Redacta un borrador breve en español fiel al hecho "
        "verificado y a los registros. Usa una frase para resumen y otra para siguiente_paso. "
        "Expresa incertidumbre solo si corresponde, en otro caso escribe una cadena vacía. "
        "Usa los alias de cita solo en evento y guia. Utiliza únicamente el contexto siguiente.\n"
        f"{context}"
    )
    model, response = _generate({
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "format": _format_schema(result, "E1", guides),
        "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 200},
    })
    citations = {
        f"E{index}": f"[{event['event_id']}]"
        for index, event in enumerate(context_events, 1) if event.get("event_id")
    } | {alias: section.citation for alias, section in guides.items()}
    summary, uncertainty, next_step = _validated_text(response, result, "E1", guides, citations)
    return Analysis(
        id=f"analysis-{uuid4().hex}", correlation_id=primary["correlation_id"], model=model,
        verified_fact=fact, result=result, summary=summary, event_id=primary["event_id"],
        guide_citation=guides[response["guia"]].citation, uncertainty=uncertainty, next_step=next_step,
    )
