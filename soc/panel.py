import json
from sqlite3 import Error as DatabaseError

import streamlit as st

from bank.audit import export_audit
from soc.analysis import AnalysisError, analyze_case
from soc.retrieval import read_events, retrieve_sections
from soc.reviews import VERDICTS, list_reviews, save_review


def render_soc_panel(analyst_id):
    st.subheader("Panel SOC")
    if st.button("Actualizar auditoría"):
        try:
            count = export_audit()
        except (OSError, DatabaseError):
            st.error("La auditoría no se pudo actualizar.")
        else:
            st.caption(f"{count} eventos disponibles.")

    try:
        events = read_events()
    except (OSError, json.JSONDecodeError):
        st.info("Pulsa «Actualizar auditoría» para cargar los eventos.")
        return
    if not events:
        st.info("La auditoría aún no contiene eventos.")
        return

    traces = {}
    for event in events:
        traces.setdefault(event["correlation_id"], []).append(event)
    correlation_id = st.selectbox("Incidente por correlación", options=list(reversed(traces)))
    trace = traces[correlation_id]
    sections = retrieve_sections(trace)

    with st.expander("Eventos de auditoría", expanded=True):
        st.dataframe([
            {key: event.get(key, "") for key in
             ("event_id", "ts_utc", "action", "reason_code", "resulting_state")}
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

    if sections:
        with st.expander("Secciones recuperadas"):
            for section in sections:
                st.code(section.citation, language=None)
                st.markdown(section.text)

    evidence_key = tuple(event["event_id"] for event in trace)
    if st.button("Analizar incidente"):
        st.session_state.pop("soc_analysis", None)
        try:
            with st.spinner("Analizando evidencia con Ollama…"):
                analysis = analyze_case(trace, sections)
        except AnalysisError as error:
            st.warning(str(error))
        else:
            st.session_state.soc_analysis = (evidence_key, analysis)

    saved = st.session_state.get("soc_analysis")
    if saved and saved[0] == evidence_key:
        analysis = saved[1]
        st.subheader("Resultado verificado")
        st.write(analysis.verified_fact)
        st.code(f"[{analysis.event_id}]  {analysis.guide_citation}", language=None)
        st.subheader("Borrador de Ollama")
        st.text(analysis.summary)
        if analysis.uncertainty:
            st.text(f"Incertidumbre: {analysis.uncertainty}")
        st.text(f"Siguiente paso sugerido: {analysis.next_step}")
        st.caption(analysis.model)

        with st.form(f"review-{analysis.id}"):
            verdict = st.selectbox("Veredicto humano", options=list(VERDICTS), format_func=VERDICTS.__getitem__)
            note = st.text_area("Nota del analista", max_chars=1000)
            if st.form_submit_button("Guardar veredicto"):
                try:
                    created = save_review(analyst_id, analysis, verdict, note)
                except (DatabaseError, PermissionError):
                    st.error("El veredicto no se pudo guardar.")
                else:
                    st.success("Veredicto guardado." if created else "Este análisis ya tiene un veredicto.")

    reviews = list_reviews(correlation_id)
    if reviews:
        with st.expander("Revisiones registradas"):
            st.dataframe([dict(review) for review in reviews], hide_index=True)
