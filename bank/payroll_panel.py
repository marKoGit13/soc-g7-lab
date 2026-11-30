from decimal import Decimal
from sqlite3 import Error as DatabaseError

import streamlit as st

from bank.payroll import REQUIRED_APPROVALS, list_batches, perform_action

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
}


def _soles(cents):
    return f"S/ {Decimal(cents).scaleb(-2):.2f}"


def render_payroll_panel(user_id, role):
    st.subheader("Banca Empresas")
    st.caption(f"Rol: {role}")
    batches = {batch["id"]: batch for batch in list_batches(user_id)}
    if not batches:
        st.info("No hay lotes disponibles para tu usuario.")
        return

    batch_id = st.selectbox("Planilla", options=list(batches))
    batch = batches[batch_id]
    version = batch["version"]
    st.write(f"Versión {version} · {STATE_NAME[batch['status']]}")
    st.write(f"Aprobaciones válidas: {batch['approvals']}/{REQUIRED_APPROVALS}")
    st.write(f"Total: {_soles(sum(item['amount_cents'] for item in batch['items']))}")
    if batch["items"]:
        st.dataframe([
            {"Beneficiario": item["beneficiary_id"], "Importe": _soles(item["amount_cents"])}
            for item in batch["items"]
        ], hide_index=True)

    action, label = ROLE_ACTIONS[role]
    if st.button(label, key=f"payroll-{action}-{batch_id}-{version}"):
        try:
            result = perform_action(user_id, batch_id, version, action)
        except DatabaseError:
            st.error("La operación no se pudo registrar.")
        else:
            st.session_state.payroll_notice = (batch_id, result)
            st.rerun()

    notice = st.session_state.get("payroll_notice")
    if notice and notice[0] == batch_id:
        result = notice[1]
        (st.success if result.allowed else st.error)(MESSAGES[result.reason])
