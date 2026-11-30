from decimal import Decimal
from pathlib import Path
from sqlite3 import Error as DatabaseError

import streamlit as st

from bank.audit import AUDIT_PATH
from bank.db import database_scope
from bank.demo import prepare_demo
from bank.identity import authenticate
from bank.movements import list_movements
from bank.payroll import PAYROLL_ROLES
from bank.payroll_panel import render_payroll_panel
from bank.transfer_mfa import confirm_transfer, request_challenge, transfer_for_client
from demo_ui import (
    actor_block, brand_header, footer, landing, navigate, service_overview, service_page,
    show_baseline, show_integrity_evidence, show_personal_flow, show_treatment_intro,
)
from soc.catalogue import CASES, SERVICES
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


NAVIGATION_KEYS = ("entered", "service_id", "case_id", "account_panel", "demo_workspace", "batch_hint", "demo_stage")


def clear_credentials():
    navigation = {key: st.session_state[key] for key in NAVIGATION_KEYS if key in st.session_state}
    st.session_state.clear()
    st.session_state.update(navigation)


def sign_in(user_id, password):
    try:
        account = authenticate(user_id, password)
    except DatabaseError:
        st.error("La base de datos no está disponible. Comprueba la inicialización del laboratorio.")
        return
    if not account:
        st.error("Usuario o contraseña incorrectos.")
        return

    clear_credentials()
    st.session_state.account = account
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


def render_navigation(account, workspace):
    actor_block()
    st.subheader("Servicios")
    for service, (label, name, _) in SERVICES.items():
        if st.button(f"{label} · {name}", key=f"side-{service}", width="stretch"):
            navigate(service=service)
    if st.button("Ver ambos servicios", width="stretch"):
        navigate()

    st.divider()
    if account:
        st.caption(f"Sesión de {account[0]} · {account[1].capitalize()}")
        personal, logout = st.columns(2)
        if personal.button("Mi panel", width="stretch"):
            navigate(account_panel=True)
        if logout.button("Salir", width="stretch"):
            clear_credentials()
            st.rerun()

    with st.expander("Ingresar o cambiar cuenta", expanded=account is None or bool(st.session_state.get("switch_to"))):
        account_switcher(account)
        with st.popover("Usar otro identificador"):
            with st.form("login", clear_on_submit=True):
                username = st.text_input("Usuario de laboratorio", max_chars=32)
                password = st.text_input("Contraseña", type="password", max_chars=256)
                if st.form_submit_button("Iniciar sesión", type="primary"):
                    sign_in(username, password)

    if workspace:
        st.caption("Sesión de exposición activa")
        if st.button("Volver a los datos del laboratorio", width="stretch"):
            clear_credentials()
            st.session_state.pop("demo_workspace", None)
            st.rerun()

    if account and st.button("Preparar demo nueva", width="stretch"):
        try:
            fresh = prepare_demo()
        except (DatabaseError, OSError, ValueError, KeyError):
            st.error("No se pudo preparar la sesión. Comprueba las cuentas del laboratorio.")
        else:
            clear_credentials()
            st.session_state.demo_workspace = fresh
            st.rerun()


def account_content(account, audit_path, *, case_id=None):
    if account is None:
        st.info("Ingresa con una cuenta del laboratorio desde la barra lateral.")
        return

    user_id, role = account
    if role == "analista":
        render_soc_panel(user_id, case_id=case_id, audit_path=audit_path)
        return

    case = CASES.get(case_id)
    if role in PAYROLL_ROLES and (case is None or case_id.startswith("S2")):
        render_payroll_panel(user_id, role, batch_filter=case.object_id if case else None)
    elif role == "cliente" and (case is None or case_id.startswith("S1")):
        if case_id == "S1-R1":
            render_transfer(user_id)
        elif case_id == "S1-R2":
            render_movements(user_id)
        else:
            st.header("Banca Personas")
            movements, transfer = st.tabs(["Movimientos", "Transferencia"])
            with movements:
                render_movements(user_id)
            with transfer:
                render_transfer(user_id)
        if case_id:
            show_personal_flow(user_id, case_id)
    else:
        st.info("Cambia a uno de los actores de este caso en la barra lateral para ejecutar el tratamiento.")


def render_app():
    if not st.session_state.get("entered"):
        landing()
        footer()
        return

    account = st.session_state.get("account")
    workspace = st.session_state.get("demo_workspace")
    root = Path(workspace.name) if workspace else None
    audit_path = root / "audit.jsonl" if root else AUDIT_PATH
    with database_scope(root / "soc.sqlite3" if root else None):
        navigation, content = st.columns([1.15, 3.4], gap="large")
        with navigation:
            render_navigation(account, workspace)
        with content:
            render_content(account, audit_path)
    footer()


def render_content(account, audit_path):
    brand_header()
    service = st.session_state.get("service_id")
    case_id = st.session_state.get("case_id")
    if st.session_state.get("account_panel"):
        account_content(account, audit_path)
    elif case_id:
        case = CASES[case_id]
        if st.button(f"Volver a {SERVICES[service][1]}", key="back-service"):
            navigate(service=service)
        st.caption(f"{case_id} · {case.object_id}")
        st.title(case.title)
        stages = ("Escenario previo", "Tratamiento en vivo")
        stage_key = f"stage-{case_id}"

        def save_stage():
            st.session_state.demo_stage = st.session_state[stage_key]

        mode = st.radio("Etapa de la exposición", stages,
                        index=stages.index(st.session_state.get("demo_stage", stages[0])),
                        horizontal=True, key=stage_key, on_change=save_stage)
        if mode == "Escenario previo":
            show_baseline(case)
        else:
            with st.expander("Pasos del tratamiento", expanded=not account):
                show_treatment_intro(case)
            if case_id == "S2-R2":
                show_integrity_evidence()
            account_content(account, audit_path, case_id=case_id)
    elif service:
        service_page(service)
    else:
        service_overview()


st.set_page_config(page_title="Asistente SOC · Laboratorio bancario", layout="wide")
apply_styles()
render_app()
