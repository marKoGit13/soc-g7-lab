from decimal import Decimal
from sqlite3 import Error as DatabaseError

import streamlit as st

from bank.identity import authenticate
from bank.movements import list_movements
from bank.payroll import PAYROLL_ROLES
from bank.payroll_panel import render_payroll_panel
from bank.transfer_mfa import confirm_transfer, request_challenge, transfer_for_client
from soc.panel import render_soc_panel

st.set_page_config(page_title="Asistente SOC")
st.title("Asistente SOC")

if "account" not in st.session_state:
    with st.form("login", clear_on_submit=True):
        username = st.text_input("Usuario", max_chars=32)
        password = st.text_input("Contraseña", type="password", max_chars=256)
        if st.form_submit_button("Iniciar sesión"):
            account = authenticate(username, password)
            if account:
                st.session_state.account = account
                st.rerun()
            st.error("Usuario o contraseña incorrectos.")
    st.stop()

user_id, role = st.session_state.account
st.caption(f"Sesión iniciada como {user_id}")
if st.button("Cerrar sesión"):
    st.session_state.clear()
    st.rerun()

if role == "analista":
    render_soc_panel(user_id)
    st.stop()

if role in PAYROLL_ROLES:
    render_payroll_panel(user_id, role)
    st.stop()

if role != "cliente":
    st.info("Tu sesión está activa. Esta pantalla muestra el módulo Banca Personas.")
    st.stop()

st.subheader("Movimientos")
with st.form("movements"):
    account_number = st.text_input("Número de cuenta", placeholder="C-101", max_chars=16)
    if st.form_submit_button("Consultar movimientos"):
        try:
            movements = list_movements(user_id, account_number)
        except DatabaseError:
            st.error("La consulta no pudo completarse.")
        else:
            if movements is None:
                st.error("Acceso denegado.")
            else:
                st.success(f"Consulta permitida. Movimientos: {len(movements)}.")
                if movements:
                    st.dataframe([
                        {
                            "ID": row["id"],
                            "Fecha UTC": row["ts_utc"],
                            "Descripción": row["description"],
                            "Importe": f"S/ {Decimal(row['amount_cents']).scaleb(-2):.2f}",
                        }
                        for row in movements
                    ], hide_index=True)

st.subheader("Transferencia")
order = transfer_for_client(user_id, "T-001")
if not order:
    st.info("No tienes una orden de transferencia para esta demostración.")
    st.stop()

amount = order["amount_cents"]
st.write(f"Orden {order['id']} · {order['source_id']} → {order['destination_id']} · S/ {amount // 100}.{amount % 100:02d}")
balance = order["balance_cents"]
st.write(f"Saldo de origen: S/ {balance // 100}.{balance % 100:02d}")

if order["status"] == "posted":
    st.success("Transferencia registrada.")
    st.stop()

if st.button("Solicitar verificación"):
    status, challenge_id = request_challenge(user_id, order["id"])
    if status == "ready":
        st.session_state.mfa_challenge = challenge_id
    elif status == "not_enrolled":
        st.error("El operador del laboratorio debe configurar tu autenticador.")
    else:
        st.error("La orden ya no está disponible.")

if challenge_id := st.session_state.get("mfa_challenge"):
    with st.form("mfa", clear_on_submit=True):
        code = st.text_input("Código del autenticador", max_chars=6, type="password")
        if st.form_submit_button("Confirmar transferencia"):
            result = confirm_transfer(user_id, challenge_id, code)
            if result == "posted":
                st.session_state.pop("mfa_challenge", None)
                st.rerun()
            messages = {
                "missing": "Ingresa el código del autenticador.",
                "invalid": "Código incorrecto.",
                "expired": "La verificación venció. Solicita otra.",
                "locked": "Se agotaron los intentos. Espera a que venza la verificación.",
                "reused": "Ese código ya se usó. Espera el siguiente.",
                "insufficient": "Saldo insuficiente.",
                "not_enrolled": "Tu autenticador no está configurado.",
                "unavailable": "La orden ya no está disponible.",
            }
            st.error(messages[result])
