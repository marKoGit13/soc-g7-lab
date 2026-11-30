import json
from html import escape
from pathlib import Path

import streamlit as st

from soc.case_view import guide_text
from soc.catalogue import ASSETS, CASES, CASE_ACTORS, SERVICES, baseline_events
from soc.retrieval import read_events


def landing():
    text, visual = st.columns([1.05, 1], gap="large", vertical_alignment="center")
    with text:
        st.html(
            '<div class="demo-landing">'
            '<h1>Asistente SOC</h1>'
            '<p>Analiza incidentes bancarios simulados, comprueba el tratamiento de los riesgos '
            'y documenta las decisiones con evidencia.</p></div>'
        )
        if st.button("Entrar", type="primary"):
            st.session_state.entered = True
            st.rerun()
    with visual:
        st.html(
            f'<div class="demo-hero-image"><img src="{escape(ASSETS["landing"])}" '
            'alt="Analista frente a una estación de trabajo" referrerpolicy="no-referrer"></div>'
        )


def footer():
    st.html(
        '<footer class="demo-footer"><strong>Entorno simulado</strong> · Grupo 7 · '
        'Interbank se presenta como caso de estudio. Usa únicamente credenciales del laboratorio.</footer>'
    )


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
    st.session_state.baseline_index = 0
    st.session_state.pop("switch_to", None)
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


def case_actors(case_id):
    rows = "".join(
        f'<li><b>{escape(actor)}</b><span>{escape(role)}</span><p>{escape(task)}</p></li>'
        for actor, role, task in CASE_ACTORS[case_id]
    )
    st.html(f'<section class="demo-case-actors"><h3>Actores de este caso</h3><ul>{rows}</ul></section>')


def load_baseline(case):
    try:
        return baseline_events(case)
    except (OSError, ValueError):
        return ()


def baseline_controls(case, index, count):
    if count:
        title, description = case.stages[index]
        st.caption(f"Traza sintética {case.baseline} · evento {index + 1} de {count}")
        st.subheader(title)
        st.write(description)
        if index > 0 and st.button("Evento anterior"):
            st.session_state.baseline_index -= 1
            st.rerun()
        if index + 1 < count:
            if st.button("Ver siguiente evento", type="primary"):
                st.session_state.baseline_index += 1
                st.rerun()
            return
    else:
        st.info("La traza previa no está disponible.")
    if st.button("Probar el tratamiento", type="primary"):
        st.session_state.demo_stage = "Tratamiento en vivo"
        st.rerun()


def control_steps(case):
    with st.expander("Pasos del tratamiento"):
        for step in case.steps:
            st.markdown(f"- {step}")


def show_evidence(case_id, events=(), sections=(), *, previous_event=None, batch=None):
    with st.container(border=True):
        st.subheader("Datos y guías")
        if previous_event is not None:
            st.caption("Evento seleccionado de la traza sintética")
            st.json(previous_event, expanded=True)
            return

        records, reference = st.tabs(["Datos auditados", "Guía Markdown"])
        with records:
            if batch is not None:
                st.caption("Planilla y versión vigentes")
                with st.expander("Ver objeto JSON de la planilla"):
                    st.json({
                        "lote": batch["id"], "version": batch["version"], "estado": batch["status"],
                        "aprobaciones": batch["approvals"], "beneficiarios": [dict(row) for row in batch["items"]],
                    }, expanded=False)
            if events:
                st.dataframe([
                    {"Hora UTC": event["ts_utc"], "Evento": event["action"], "Actor": event.get("actor_id"),
                     "Resultado": event["decision"], "ID": event["event_id"]}
                    for event in events
                ], hide_index=True)
                with st.expander("Ver registros JSONL"):
                    st.code("\n".join(json.dumps(event, ensure_ascii=False) for event in events),
                            language="json", wrap_lines=True)
            else:
                st.caption("Los registros del tratamiento aparecerán aquí al realizar una acción.")
            if case_id == "S2-R2":
                integrity_archive()
        with reference:
            if sections:
                for section in sections:
                    with st.expander(section.citation):
                        st.code(section.text, language="markdown", wrap_lines=True)
            else:
                guide, markdown = guide_text(case_id)
                with st.expander(guide):
                    st.code(markdown, language="markdown", wrap_lines=True)


def integrity_archive():
    try:
        events = read_events(Path("/data/regression/C17-auditoria.jsonl"))
    except (OSError, ValueError):
        return
    evidence = next((event for event in events if event.get("case_id") == "S2-R2"
                     and event.get("action") == "integrity_mismatch"
                     and event.get("decision") == "denied"), None)
    if evidence:
        with st.expander("Prueba C17 del bloqueo por huellas distintas"):
            st.json({
                "evento": evidence["event_id"], "resultado": evidence["decision"],
                "huella_aprobada": evidence.get("approved_sha256"),
                "huella_recalculada": evidence.get("observed_sha256"),
            })
