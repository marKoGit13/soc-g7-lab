from contextlib import closing
from datetime import datetime, timezone

from bank.db import connect

VERDICTS = {
    "correcto": "Correcto",
    "requiere_correccion": "Requiere corrección",
    "evidencia_insuficiente": "Evidencia insuficiente",
}


def save_review(analyst_id, analysis, verdict, note):
    if verdict not in VERDICTS:
        raise ValueError("Veredicto inválido.")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM users WHERE id = ? AND role = 'analista'", (analyst_id,)).fetchone():
            raise PermissionError("La revisión requiere el rol analista.")
        cursor = db.execute(
            """
            INSERT INTO soc_reviews (
                analysis_id, ts_utc, analyst_id, correlation_id, model, verdict, note,
                event_id, guide_citation, verified_fact, summary, uncertainty, next_step
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(analysis_id) DO NOTHING
            """,
            (
                analysis.id, datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                analyst_id, analysis.correlation_id, analysis.model, verdict, note.strip(),
                analysis.event_id, analysis.guide_citation, analysis.verified_fact, analysis.summary,
                analysis.uncertainty, analysis.next_step,
            ),
        )
        return cursor.rowcount == 1


def list_reviews(correlation_id):
    with closing(connect()) as db:
        return db.execute(
            """
            SELECT analyst_id, ts_utc, model, verdict, note, event_id, guide_citation
            FROM soc_reviews WHERE correlation_id = ? ORDER BY ts_utc DESC
            """,
            (correlation_id,),
        ).fetchall()
