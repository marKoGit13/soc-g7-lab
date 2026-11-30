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
    baseline_controls, brand_header, case_actors, control_steps, footer, landing, load_baseline,
    navigate, service_overview, service_page, show_evidence,
)
from soc.case_view import empty_steps, payroll_data, personal_events, personal_progress, suggested_actor
from soc.catalogue import CASES, SERVICES
from soc.panel import render_soc_panel
from soc.workflow import Stage
from ui import apply_styles, render_flow

ACCOUNTS = (
    ("P-01", "Cliente"),
    ("P-02", "Cliente"),
    ("PRE-01", "Preparador"),
    ("APR-01", "Aprobador"),
    ("APR-02", "Aprobador"),
    ("EXE-01", "Ejecutor"),
    ("SOC-01", "Analista SOC"),
)


NAVIGATION_KEYS = ("entered", "service_id", "case_id", "account_panel", "demo_workspace", "batch_hint", "demo_stage", "baseline_index")


def clear_credentials():
    navigation = {key: st.session_state[key] for key in NAVIGATION_KEYS if key in st.session_state}
    st.session_state.clear()
    st.session_state.update(navigation)


def sign_in(user_id, password, *, case_session=False):
    try:
        account = authenticate(user_id, password)
    except DatabaseError:
        st.error("La base de datos no está disponible. Comprueba la inicialización del laboratorio.")
        return
    if not account:
        st.error("Usuario o contraseña incorrectos.")
        return

    if case_session and not st.session_state.get("demo_workspace"):
        try:
            workspace = prepare_demo()
            with database_scope(Path(workspace.name) / "soc.sqlite3"):
                account = authenticate(user_id, password)
        except (OSError, DatabaseError, ValueError, KeyError):
            st.error("No se pudo preparar la sesión. Comprueba las cuentas del laboratorio.")
            return
        if not account:
            st.error("Esta cuenta no está disponible en la sesión del caso.")
            return
        st.session_state.demo_workspace = workspace

    clear_credentials()
    st.session_state.account = account
    st.rerun()


def account_switcher(account, accounts=ACCOUNTS, *, case_session=False):
    for offset in range(0, len(accounts), 2):
        for column, (user_id, label) in zip(st.columns(2), accounts[offset:offset + 2]):
            if column.button(
                f"{user_id} · {label}", key=f"account-{user_id}",
                disabled=account is not None and user_id == account[0], width="stretch",
            ):
                st.session_state.switch_to = user_id

    target = st.session_state.get("switch_to")
    if target and target in dict(accounts):
        with st.form(f"switch-{target}", clear_on_submit=True):
            password = st.text_input(f"Contraseña de {target}", type="password", max_chars=256)
            if st.form_submit_button(f"Entrar como {target}", type="primary", width="stretch"):
                sign_in(target, password, case_session=case_session)
        if st.button("Cancelar cambio"):
            st.session_state.pop("switch_to", None)
            st.rerun()


def soles(cents):
    return f"S/ {Decimal(cents).scaleb(-2):.2f}"


def render_movements(user_id, *, guided=False):
    account_number = None
    if guided:
        other, own = st.columns(2)
        if other.button("Consultar C-202 · cuenta ajena", width="stretch", type="primary"):
            account_number = "C-202"
        if own.button("Consultar C-101 · cuenta propia", width="stretch"):
            account_number = "C-101"
    else:
        with st.form("movements"):
            value = st.text_input("Número de cuenta", placeholder="C-101", max_chars=16)
            if st.form_submit_button("Consultar movimientos", type="primary"):
                account_number = value

    if account_number is not None:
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


def render_transfer(user_id, *, guided=False):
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
        confirm = st.form_submit_button("Confirmar transferencia", type="primary")
        test_missing = guided and st.form_submit_button("Comprobar rechazo sin código")
        if confirm or test_missing:
            result = confirm_transfer(user_id, challenge_id, "" if test_missing else code)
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


def start_fresh_session():
    try:
        workspace = prepare_demo()
    except (DatabaseError, OSError, ValueError, KeyError):
        st.error("No se pudo preparar una sesión de exposición.")
    else:
        clear_credentials()
        st.session_state.demo_workspace = workspace
        st.rerun()


def direct_account_panel(account, workspace, audit_path):
    st.title("Mi panel")
    with st.expander("Ingresar o cambiar cuenta", expanded=account is None or bool(st.session_state.get("switch_to"))):
        account_switcher(account)
        with st.popover("Usar otro identificador"):
            with st.form("login", clear_on_submit=True):
                username = st.text_input("Usuario de laboratorio", max_chars=32)
                password = st.text_input("Contraseña", type="password", max_chars=256)
                if st.form_submit_button("Iniciar sesión", type="primary"):
                    sign_in(username, password)
    if workspace and st.button("Volver a los datos del laboratorio"):
        clear_credentials()
        st.session_state.pop("demo_workspace", None)
        st.rerun()
    if not account:
        return

    user, role = account
    if st.button("Cerrar sesión"):
        clear_credentials()
        st.rerun()
    if role == "analista":
        render_soc_panel(user, audit_path=audit_path)
    elif role in PAYROLL_ROLES:
        render_payroll_panel(user, role)
    elif role == "cliente":
        movements, transfer = st.tabs(["Movimientos", "Transferencia"])
        with movements:
            render_movements(user)
        with transfer:
            render_transfer(user)


def case_accounts(case_id, suggested):
    allowed = {"P-01", "SOC-01"} if case_id.startswith("S1") else {
        "PRE-01", "APR-01", "APR-02", "EXE-01", "SOC-01",
    }
    accounts = [account for account in ACCOUNTS if account[0] in allowed]
    return sorted(accounts, key=lambda account: account[0] != suggested)


def case_treatment(case_id, account, workspace, audit_path, progress, evidence):
    case = CASES[case_id]
    actor, role = account or (None, None)
    accounts = case_accounts(case_id, actor)
    is_case_actor = workspace is not None and actor in dict(accounts)
    batch, events = None, []
    if is_case_actor and case_id.startswith("S2"):
        batch, events = payroll_data(actor, role, case_id)
    elif is_case_actor and role == "cliente":
        events = personal_events(actor, case_id)

    st.subheader("Tratamiento en vivo")
    st.write(case.control)
    control_steps(case)
    suggested = actor
    if role != "analista" or not is_case_actor:
        suggested, instruction = suggested_actor(case_id, events, batch)
        st.info(f"**{suggested}** · {instruction}")
    if is_case_actor:
        st.caption(f"Actor activo · {actor}")
    with st.expander("Ingresar al caso" if not is_case_actor else "Cambiar actor",
                     expanded=not is_case_actor or bool(st.session_state.get("switch_to"))):
        account_switcher(account if workspace else None, case_accounts(case_id, suggested), case_session=True)

    if is_case_actor:
        if role == "analista":
            render_soc_panel(actor, case_id=case_id, audit_path=audit_path, progress=progress, evidence=evidence)
            return
        if role in PAYROLL_ROLES:
            render_payroll_panel(actor, role, batch_filter=case.object_id, progress=progress)
        elif role == "cliente":
            if case_id == "S1-R1":
                render_transfer(actor, guided=True)
            else:
                render_movements(actor, guided=True)
            events = personal_events(actor, case_id)
            progress(personal_progress(events, case_id))

    evidence(events, batch=batch)


def render_case(case_id, account, workspace, audit_path):
    case = CASES[case_id]
    st.caption(f"{case_id} · {case.object_id}")
    st.title(case.title)
    top = st.empty()
    interactive = st.container(border=True)
    bottom = st.empty()

    def progress(stages=(), *, previous=None):
        with top.container():
            if previous is None:
                prior = [Stage("Escenario previo", case.baseline, "done")]
            else:
                prior = [
                    Stage(label, case.baseline, "done" if i < previous else "active" if i == previous else "pending")
                    for i, (label, _) in enumerate(case.stages)
                ]
            render_flow("Línea de tiempo", [*prior, *(stages or empty_steps(case_id))])

    def evidence(events=(), sections=(), *, previous_event=None, batch=None):
        with bottom.container():
            show_evidence(case_id, events, sections, previous_event=previous_event, batch=batch)

    with interactive:
        if st.session_state.get("demo_stage") == "Tratamiento en vivo":
            progress()
            if st.button("Ver escenario previo"):
                st.session_state.demo_stage = "Escenario previo"
                st.rerun()
            with st.expander("Actores de este caso y sus tareas"):
                case_actors(case_id)
            case_treatment(case_id, account, workspace, audit_path, progress, evidence)
            if workspace and account:
                with st.popover("Reiniciar la sesión de exposición"):
                    st.write("Abre otra sesión con los datos iniciales del laboratorio.")
                    if st.button("Preparar demo nueva"):
                        start_fresh_session()
        else:
            traces = load_baseline(case)
            index = min(st.session_state.get("baseline_index", 0), max(0, len(traces) - 1))
            progress(previous=index)
            case_actors(case_id)
            baseline_controls(case, index, len(traces))
            evidence(previous_event=traces[index] if traces else None)


def render_app():
    if not st.session_state.get("entered"):
        landing()
        footer()
        return

    brand_header()
    account = st.session_state.get("account")
    workspace = st.session_state.get("demo_workspace")
    root = Path(workspace.name) if workspace else None
    audit_path = root / "audit.jsonl" if root else AUDIT_PATH
    service = st.session_state.get("service_id")
    case_id = st.session_state.get("case_id")
    account_panel = st.session_state.get("account_panel")
    with database_scope(root / "soc.sqlite3" if root else None):
        if case_id:
            if st.button(f"Volver a {SERVICES[service][1]}", key="back-service"):
                navigate(service=service)
            render_case(case_id, account, workspace, audit_path)
        elif service:
            if st.button("Volver a servicios"):
                navigate()
            service_page(service)
        elif account_panel:
            if st.button("Volver a servicios"):
                navigate()
            direct_account_panel(account, workspace, audit_path)
        else:
            service_overview()
            if st.button("Ir a mi panel"):
                navigate(account_panel=True)
    footer()


st.set_page_config(page_title="Asistente SOC · Laboratorio bancario", layout="wide")
apply_styles()
render_app()
