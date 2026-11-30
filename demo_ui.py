from contextlib import closing
from html import escape
from pathlib import Path

import streamlit as st

from bank.db import connect
from soc.catalogue import ASSETS, CASES, ROLES, SERVICES, baseline_events
from soc.retrieval import read_events
from soc.workflow import Stage, decision_flow
from ui import render_flow


def landing():
    st.html(
        '<div class="demo-landing">'
        '<h1>Asistente SOC</h1>'
        '<p>Analiza incidentes bancarios simulados, comprueba el tratamiento de los riesgos '
        'y documenta las decisiones con evidencia.</p></div>'
    )
    if st.button("Entrar", type="primary"):
        st.session_state.entered = True
        st.rerun()


def footer():
    st.html(
        '<footer class="demo-footer"><strong>Entorno simulado</strong> · Grupo 7 · '
        'Interbank se presenta como caso de estudio. Usa únicamente credenciales del laboratorio.</footer>'
    )


def actor_block():
    rows = "".join(f"<dt>{escape(actor)}</dt><dd>{escape(role)}</dd>" for actor, role in ROLES)
    st.html(f'<section class="demo-actors"><h2>Actores del sistema</h2><dl>{rows}</dl></section>')


def brand_header():
    st.html(
        f'<div class="demo-brand"><img src="{ASSETS["brand"]}" alt="Interbank" '
        'referrerpolicy="no-referrer"><span>Caso de estudio</span></div>'
    )


def navigate(*, service=None, case=None, account_panel=False):
    st.session_state.service_id = service
    st.session_state.case_id = case
    st.session_state.account_panel = account_panel
    st.session_state.demo_stage = "Escenario previo"
    st.session_state.pop("soc_incident", None)
    st.session_state.pop("soc_analysis", None)
    st.session_state.pop("movements_result", None)
    st.session_state.pop("payroll_notice", None)
    st.rerun()


def service_overview():
    st.title("Servicios del laboratorio")
    for column, (service, (label, name, description)) in zip(st.columns(2), SERVICES.items()):
        with column:
            with st.container(border=True):
                st.html(
                    f'<div class="demo-service {service}"><img src="{ASSETS[service]}" alt="" '
                    'referrerpolicy="no-referrer"></div>'
                )
                st.caption(label)
                st.subheader(name)
                st.write(description)
                if st.button(f"Explorar {name}", key=f"overview-{service}", width="stretch", type="primary"):
                    navigate(service=service)


def service_page(service):
    label, name, description = SERVICES[service]
    st.caption(label)
    st.title(name)
    st.write(description)
    for column, (case_id, case) in zip(st.columns(2), (
        (case_id, case) for case_id, case in CASES.items() if case_id.startswith(service)
    )):
        with column:
            with st.container(border=True):
                st.caption(case_id)
                st.subheader(case.title)
                st.write(case.control)
                if st.button(f"Abrir {case_id}", width="stretch", type="primary"):
                    navigate(service=service, case=case_id)


def show_baseline(case):
    try:
        events = baseline_events(case)
    except (OSError, ValueError):
        events = ()
    if not events:
        st.info("La traza del escenario previo no está disponible.")
        return
    labels = {i: f"{i + 1}. {title}" for i, (title, _) in enumerate(case.stages[:len(events)])}
    index = st.radio("Reproducir escenario", options=list(labels), format_func=labels.__getitem__,
                     horizontal=True, key=f"baseline-{case.baseline}")
    render_flow("Recorrido de la traza sintética", [
        Stage(title, events[i]["event_id"], "done" if i < index else "active" if i == index else "pending")
        for i, (title, _) in enumerate(case.stages[:len(events)])
    ])
    st.write(case.stages[index][1])
    event = events[index]
    with st.expander("Ver evento JSONL"):
        st.json(event, expanded=False)


def show_treatment_intro(case):
    st.info(case.control)
    for number, step in enumerate(case.steps, 1):
        st.markdown(f"{number}. {step}")


def show_integrity_evidence():
    archive = Path("/data/regression/C17-auditoria.jsonl")
    try:
        events = read_events(archive)
    except (OSError, ValueError):
        return
    evidence = next((e for e in events if e.get("case_id") == "S2-R2"
                     and e.get("action") == "integrity_mismatch"
                     and e.get("decision") == "denied"), None)
    if not evidence:
        return
    with st.expander("Evidencia C17 del bloqueo por huellas distintas"):
        st.write("La prueba de regresión registró un bloqueo antes del asiento.")
        st.json({
            "Evento": evidence["event_id"],
            "Resultado": evidence["decision"],
            "Huella aprobada": evidence.get("approved_sha256"),
            "Huella recalculada": evidence.get("observed_sha256"),
        })


def show_personal_flow(user_id, case_id):
    with closing(connect()) as db:
        recent = db.execute(
            """
            SELECT correlation_id FROM audit_events
            WHERE case_id = ? AND actor_id = ? ORDER BY seq DESC LIMIT 1
            """,
            (case_id, user_id),
        ).fetchone()
        if recent is None:
            return

        correlation = recent["correlation_id"]
        trace = [dict(row) for row in db.execute(
            "SELECT * FROM audit_events WHERE correlation_id = ? ORDER BY seq", (correlation,),
        )]
        reviewed = db.execute(
            "SELECT 1 FROM soc_reviews WHERE correlation_id = ? LIMIT 1", (correlation,),
        ).fetchone()
    analyzed = any(event["action"] == "soc_analyzed" for event in trace)
    render_flow("Recorrido del último intento", decision_flow(trace, analyzed, bool(reviewed)))
