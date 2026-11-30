import json
from sqlite3 import Error as DatabaseError

import streamlit as st

from bank.audit import AUDIT_PATH, export_audit
from soc.analysis import AnalysisError, analyze_case
from soc.retrieval import read_events, retrieve_sections
from soc.reviews import VERDICTS, list_reviews, mark_analyzed, save_review
from soc.workflow import decision_flow, payroll_flow
from ui import render_flow

CASE_NAMES = {
    "S1-R1": "Transferencia MFA", "S1-R2": "Consulta de movimientos",
    "S2-R1": "Doble aprobación", "S2-R2": "Integridad de planilla",
}


def incident_label(trace):
    event = trace[-1]
    name = CASE_NAMES.get(event["case_id"], event["case_id"])
    target = event.get("object_id") or "Sin objeto"
    time = event["ts_utc"].replace("T", " ").removesuffix("Z")
    return f"{name} · {target} · {time} UTC · {event['action']}"


def render_evidence(trace, sections):
    detail, guides = st.tabs(["Eventos", "Guías recuperadas"])
    with detail:
        st.dataframe([
            {"Hora UTC": event.get("ts_utc", ""), "Evento": event.get("action", ""),
             "Actor": event.get("actor_id", ""), "Motivo": event.get("reason_code", ""),
             "ID": event.get("event_id", "")}
            for event in trace
        ], hide_index=True)
        hashes = [
            {"Evento": event["event_id"], "Versión": event.get("version", ""),
             "Huella aprobada": event.get("approved_sha256", ""),
             "Huella recalculada": event.get("observed_sha256", "")}
            for event in trace if event.get("approved_sha256") or event.get("observed_sha256")
        ]
        if hashes:
            with st.expander("Huellas de integridad"):
                st.dataframe(hashes, hide_index=True)
    with guides:
        for section in sections:
            with st.expander(section.citation):
                st.markdown(section.text)
        if not sections:
            st.caption("Sin secciones pertinentes para este evento.")


def render_analysis(analyst_id, analysis):
    with st.container(border=True):
        st.subheader("Informe SOC")
        st.write(analysis.verified_fact)
        st.code(f"[{analysis.event_id}]  {analysis.guide_citation}", language=None, wrap_lines=True)
        st.markdown("**Siguiente paso**")
        st.text(analysis.next_step)
        if analysis.generated:
            st.caption(f"Recomendación seleccionada por {analysis.model}")
        else:
            st.warning(f"Recomendación de la guía aplicada. {analysis.diagnostic}")
    with st.form(f"review-{analysis.id}"):
        verdict = st.selectbox("Veredicto humano", options=list(VERDICTS), format_func=VERDICTS.__getitem__)
        note = st.text_area("Nota del analista", max_chars=1000)
        if st.form_submit_button("Guardar veredicto", type="primary"):
            try:
                created = save_review(analyst_id, analysis, verdict, note)
            except (DatabaseError, PermissionError):
                st.error("El veredicto no se pudo guardar.")
            else:
                st.session_state.review_notice = "Veredicto guardado." if created else "Este análisis ya tiene un veredicto."
                st.rerun()


def render_soc_panel(analyst_id, *, case_id=None, audit_path=AUDIT_PATH, progress=None, evidence=None):
    st.header("Panel SOC")
    refresh = st.button("Actualizar auditoría")
    if refresh or case_id or not st.session_state.get("audit_loaded"):
        try:
            export_audit(audit_path)
        except (OSError, DatabaseError):
            st.warning("La auditoría no se pudo actualizar.")
        else:
            st.session_state.audit_loaded = True

    try:
        events = read_events(audit_path)
    except (OSError, json.JSONDecodeError):
        st.info("Pulsa «Actualizar auditoría» para cargar los eventos.")
        return

    traces, analyzed = {}, set()
    for event in events:
        if event["action"] == "soc_analyzed":
            analyzed.add(event["correlation_id"])
        else:
            traces.setdefault(event["correlation_id"], []).append(event)
    if case_id:
        traces = {
            key: matching for key, trace in traces.items()
            if (matching := [event for event in trace if event["case_id"] == case_id])
        }
    if not traces:
        st.info("Todavía no hay eventos de este caso. Ejecuta la prueba con el rol correspondiente.")
        return

    options = list(reversed(traces))
    hint = st.session_state.get("batch_hint")
    default = next((index for index, key in enumerate(options)
                    if hint and traces[key][-1].get("object_id") == hint), 0)
    correlation_id = st.selectbox("Incidente", options=options, index=default,
                                  format_func=lambda key: incident_label(traces[key]), key="soc_incident")
    trace = traces[correlation_id]
    sections = retrieve_sections(trace)
    evidence_key = tuple(event["event_id"] for event in trace)
    saved = st.session_state.get("soc_analysis")
    analysis = saved[1] if saved and saved[0] == evidence_key else None
    reviews = list_reviews(correlation_id)
    flow = st.empty() if progress is None else None
    last = trace[-1]

    def show_flow(running=False):
        if last.get("version") and last["case_id"] in {"S2-R1", "S2-R2"}:
            stages = payroll_flow(analyst_id, last["object_id"], last["version"],
                                  correlation_id=correlation_id, running=running)
        else:
            stages = decision_flow(trace, bool(analysis) or correlation_id in analyzed, bool(reviews), running)
        if progress:
            progress(stages)
        elif flow is not None:
            with flow.container():
                render_flow("Recorrido del incidente", stages)

    show_flow()
    if evidence:
        evidence(trace, sections)
    else:
        render_evidence(trace, sections)
    if st.button("Analizar incidente", type="primary"):
        st.session_state.pop("soc_analysis", None)
        analysis = None
        show_flow(running=True)
        preview = st.empty()
        with st.spinner("Verificando la evidencia y consultando Ollama…"):
            try:
                analysis = analyze_case(trace, sections, on_progress=preview.text)
            except AnalysisError as error:
                st.warning(str(error))
            else:
                st.session_state.soc_analysis = (evidence_key, analysis)
                try:
                    mark_analyzed(analyst_id, analysis)
                except (DatabaseError, PermissionError):
                    st.warning("No se pudo registrar esta etapa del recorrido.")
        preview.empty()
        show_flow()

    if notice := st.session_state.pop("review_notice", None):
        st.success(notice)
    if analysis:
        render_analysis(analyst_id, analysis)
    if reviews:
        with st.expander("Revisiones registradas"):
            st.dataframe([dict(review) for review in reviews], hide_index=True)
