from decimal import Decimal
from sqlite3 import Error as DatabaseError

import streamlit as st

from bank.identity import authenticate
from bank.movements import list_movements
from bank.payroll import PAYROLL_ROLES
from bank.payroll_panel import render_payroll_panel
from bank.transfer_mfa import confirm_transfer, request_challenge, transfer_for_client
from soc.panel import render_soc_panel
from ui import apply_styles

ACCOUNTS = (
    ("P-01", "Cliente"),
    ("P-02", "Cliente"),
    ("PRE-01", "Preparador"),
    ("APR-01", "Aprobador"),
    ("APR-02", "Aprobador"),
    ("EXE-01", "Ejecutor"),
    ("SOC-01", "Analista SOC"),
)


def sign_in(user_id, password):
    try:
        account = authenticate(user_id, password)
    except DatabaseError:
        st.error("La base de datos no está disponible. Comprueba la inicialización del laboratorio.")
        return
    if not account:
        st.error("Usuario o contraseña incorrectos.")
        return

    selected_batch = st.session_state.get("batch_hint")
    st.session_state.clear()
    st.session_state.account = account
    if selected_batch:
        st.session_state.batch_hint = selected_batch
    st.rerun()


def account_switcher(account):
    st.subheader("Cuentas del laboratorio")
    for offset in range(0, len(ACCOUNTS), 2):
        for column, (user_id, label) in zip(st.columns(2), ACCOUNTS[offset:offset + 2]):
            if column.button(
                f"{user_id} · {label}", key=f"account-{user_id}",
                disabled=account is not None and user_id == account[0], width="stretch",
            ):
                st.session_state.switch_to = user_id

    target = st.session_state.get("switch_to")
    if target:
        with st.form(f"switch-{target}", clear_on_submit=True):
            password = st.text_input(f"Contraseña de {target}", type="password", max_chars=256)
            if st.form_submit_button(f"Entrar como {target}", type="primary", width="stretch"):
                sign_in(target, password)
        if st.button("Cancelar cambio"):
            st.session_state.pop("switch_to", None)
            st.rerun()


def soles(cents):
    return f"S/ {Decimal(cents).scaleb(-2):.2f}"


def render_movements(user_id):
    with st.form("movements"):
        account_number = st.text_input("Número de cuenta", placeholder="C-101", max_chars=16)
        if st.form_submit_button("Consultar movimientos", type="primary"):
            st.session_state.pop("movements_result", None)
            try:
                st.session_state.movements_result = (account_number, list_movements(user_id, account_number))
            except DatabaseError:
                st.error("La consulta no pudo completarse.")
    saved = st.session_state.get("movements_result")
    if saved is None:
        return
    account_number, movements = saved
    if movements is None:
        st.error("Acceso denegado.")
        return
    st.success(f"Consulta permitida de {account_number}. Movimientos: {len(movements)}.")
    if movements:
        st.dataframe([
            {"ID": row["id"], "Fecha UTC": row["ts_utc"], "Descripción": row["description"],
             "Importe": soles(row["amount_cents"])}
            for row in movements
        ], hide_index=True)


def render_transfer(user_id):
    order = transfer_for_client(user_id, "T-001")
    if not order:
        st.info("No tienes una orden de transferencia para esta demostración.")
        return

    st.caption(f"Orden {order['id']} · {order['source_id']} → {order['destination_id']}")
    left, right = st.columns(2)
    left.metric("Importe", soles(order["amount_cents"]))
    right.metric("Saldo de origen", soles(order["balance_cents"]))

    if order["status"] == "posted":
        st.success("Transferencia registrada.")
        return
    if st.button("Solicitar verificación", type="primary"):
        status, challenge_id = request_challenge(user_id, order["id"])
        if status == "ready":
            st.session_state.mfa_challenge = challenge_id
        elif status == "not_enrolled":
            st.error("El operador del laboratorio debe configurar tu autenticador.")
        else:
            st.error("La orden ya no está disponible.")

    challenge_id = st.session_state.get("mfa_challenge")
    if not challenge_id:
        return
    with st.form("mfa", clear_on_submit=True):
        code = st.text_input("Código del autenticador", max_chars=6, type="password")
        if st.form_submit_button("Confirmar transferencia", type="primary"):
            result = confirm_transfer(user_id, challenge_id, code)
            if result == "posted":
                st.session_state.pop("mfa_challenge", None)
                st.rerun()
            st.error({
                "missing": "Ingresa el código del autenticador.",
                "invalid": "Código incorrecto.",
                "expired": "La verificación venció. Solicita otra.",
                "locked": "Se agotaron los intentos. Espera a que venza la verificación.",
                "reused": "Ese código ya se usó. Espera el siguiente.",
                "insufficient": "Saldo insuficiente.",
                "not_enrolled": "Tu autenticador no está configurado.",
                "unavailable": "La orden ya no está disponible.",
            }[result])


st.set_page_config(page_title="SOC G7 · Laboratorio bancario", layout="wide", initial_sidebar_state="expanded")
apply_styles()
account = st.session_state.get("account")
with st.sidebar:
    if account:
        st.caption(f"{account[0]} · {account[1].capitalize()}")
        if st.button("Cerrar sesión", width="stretch"):
            st.session_state.clear()
            st.rerun()
    account_switcher(account)

if account is None:
    st.title("Asistente SOC")
    st.write("Laboratorio de banca simulada y revisión de eventos de seguridad.")
    st.info("Elige una cuenta en la barra lateral para ingresar con su contraseña.")
    with st.expander("Ingresar con identificador"):
        with st.form("login", clear_on_submit=True):
            username = st.text_input("Usuario", max_chars=32)
            password = st.text_input("Contraseña", type="password", max_chars=256)
            if st.form_submit_button("Iniciar sesión", type="primary"):
                sign_in(username, password)
    st.stop()

user_id, role = account
if role == "analista":
    render_soc_panel(user_id)
elif role in PAYROLL_ROLES:
    render_payroll_panel(user_id, role)
elif role == "cliente":
    st.header("Banca Personas")
    movements, transfer = st.tabs(["Movimientos", "Transferencia"])
    with movements:
        render_movements(user_id)
    with transfer:
        render_transfer(user_id)
