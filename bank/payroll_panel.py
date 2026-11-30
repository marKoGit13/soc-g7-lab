from decimal import Decimal
from sqlite3 import Error as DatabaseError

import streamlit as st

from bank.db import current_database_path, database_scope
from bank.payroll import REQUIRED_APPROVALS, list_batches, perform_action
from soc.workflow import payroll_flow
from ui import render_flow

ROLE_ACTIONS = {
    "preparador": ("submit", "Enviar a aprobación"),
    "aprobador": ("approve", "Aprobar esta versión"),
    "ejecutor": ("execute", "Ejecutar pago simulado"),
}
STATE_NAME = {
    "draft": "Borrador", "pending_approval": "Pendiente de aprobación",
    "approved": "Aprobado", "posted": "Pagado",
}
MESSAGES = {
    "submitted_for_approval": "Lote enviado a aprobación.",
    "approval_registered": "Primera aprobación registrada.",
    "second_approval_registered": "Segunda aprobación registrada. Lote aprobado.",
    "payroll_registered": "Pago simulado registrado.",
    "payroll_unavailable": "Lote no disponible.",
    "role_not_allowed": "Tu rol no permite esta acción.",
    "preparer_required": "La operación requiere al preparador del lote.",
    "preparer_cannot_approve": "El preparador no puede aprobar su lote.",
    "duplicate_approval": "Esta persona ya aprobó esta versión.",
    "insufficient_approvals": "Pago denegado. Se requieren dos aprobaciones distintas.",
    "executor_conflict": "Pago denegado por conflicto de roles.",
    "already_posted": "El lote ya tiene un pago registrado.",
    "invalid_state": "La acción no está disponible para el estado del lote.",
    "empty_batch": "El lote no contiene importes que se puedan procesar.",
    "version_changed": "La versión cambió. Revisa el lote actual.",
    "new_version_created": "Versión nueva creada. Se requieren dos aprobaciones nuevas.",
    "invalid_amount": "El importe ingresado está fuera del rango permitido.",
    "beneficiary_unavailable": "El beneficiario no está disponible en esta versión.",
    "integrity_missing": "Operación bloqueada. Vuelve a solicitar las firmas en una nueva versión.",
    "integrity_mismatch": "Operación bloqueada. Las huellas del lote difieren.",
    "approval_hash_mismatch": "Operación bloqueada. Las firmas no corresponden a la huella aprobada.",
}


def _soles(cents):
    return f"S/ {Decimal(cents).scaleb(-2):.2f}"


def _perform_and_refresh(user_id, batch_id, version, action, **parameters):
    try:
        result = perform_action(user_id, batch_id, version, action, **parameters)
    except DatabaseError:
        st.error("La operación no se pudo registrar.")
    else:
        st.session_state.payroll_notice = (batch_id, result)
        st.rerun()


@st.fragment(run_every="3s")
def _live_flow(user_id, batch_id, version, database_path, progress=None):
    with database_scope(database_path):
        stages = payroll_flow(user_id, batch_id, version)
    if progress:
        progress(stages)
    else:
        render_flow(f"Recorrido de {batch_id} · versión {version}", stages)


def render_payroll_panel(user_id, role, *, batch_filter=None, progress=None):
    if batch_filter is None:
        st.header("Banca Empresas")
    batches = {batch["id"]: batch for batch in list_batches(user_id)
               if batch_filter is None or batch["id"] == batch_filter}
    if not batches:
        st.info("No hay lotes disponibles para tu usuario.")
        return

    preferred = st.session_state.get("batch_hint")
    batch_id = batch_filter or st.selectbox(
        "Planilla", options=list(batches), index=list(batches).index(preferred) if preferred in batches else 0,
    )
    st.session_state.batch_hint = batch_id
    batch = batches[batch_id]
    version = batch["version"]
    state, approvals, total = st.columns(3)
    state.metric("Estado", STATE_NAME[batch["status"]])
    approvals.metric("Aprobaciones válidas", f"{batch['approvals']}/{REQUIRED_APPROVALS}")
    total.metric("Importe total", _soles(sum(item["amount_cents"] for item in batch["items"])))
    _live_flow(user_id, batch_id, version, current_database_path(), progress)

    with st.expander("Beneficiarios y montos", expanded=True):
        st.dataframe([
            {"Beneficiario": item["beneficiary_id"], "Importe": _soles(item["amount_cents"])}
            for item in batch["items"]
        ], hide_index=True)

    action, label = ROLE_ACTIONS[role]
    if st.button(label, type="primary", key=f"payroll-{action}-{batch_id}-{version}"):
        _perform_and_refresh(user_id, batch_id, version, action)

    if role == "preparador" and batch["status"] != "posted" and batch["items"]:
        with st.expander("Crear nueva versión"):
            amounts = {item["beneficiary_id"]: item["amount_cents"] for item in batch["items"]}
            target = st.selectbox("Beneficiario", options=list(amounts), key=f"revision-{batch_id}-{version}")
            amount = st.text_input(
                "Nuevo importe en céntimos", value=str(amounts[target]), max_chars=19,
                key=f"amount-{batch_id}-{version}-{target}",
            )
            if st.button("Guardar nueva versión", key=f"save-revision-{batch_id}-{version}-{target}"):
                _perform_and_refresh(user_id, batch_id, version, "revise", beneficiary_id=target, amount_cents=amount)

    notice = st.session_state.get("payroll_notice")
    if notice and notice[0] == batch_id:
        result = notice[1]
        (st.success if result.allowed else st.error)(MESSAGES[result.reason])
