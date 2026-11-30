import argparse
import json
import platform
import sys
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from time import perf_counter

AUDIT_PATH = Path("/data/regression/C17-auditoria.jsonl")
INSUFFICIENT_EVIDENCE = "Evidencia insuficiente para determinar el resultado del incidente."


def prepare_inputs(spec, audit):
    counts = Counter((query["case_id"], query["category"]) for query in spec["queries"])
    expected = Counter(
        (case, category)
        for case in ("S1-R1", "S1-R2", "S2-R1", "S2-R2")
        for category in ("bloqueo", "exito", "incompleta")
    )
    ids = [query["query_id"] for query in spec["queries"]]
    if counts != expected or ids != [f"Q{index:02d}" for index in range(1, 13)]:
        raise SystemExit("C20: el conjunto C19 debe contener Q01 a Q12 y tres consultas por caso.")

    by_id = {event["event_id"]: event for event in audit}
    inputs = []
    for query in spec["queries"]:
        evidence = query["input"]
        if query["category"] == "incompleta":
            if evidence["action"] != "case_opened" or "event_id" in evidence:
                raise SystemExit(f"C20: contexto incompleto inválido en {query['query_id']}.")
            event = {
                **evidence,
                "event_id": f"ctx-c19-{query['query_id']}",
                "correlation_id": f"corr-c19-{query['query_id']}",
                "case_id": query["case_id"],
                "source": "synthetic_evaluation",
            }
        else:
            event = by_id.get(evidence["event_id"], {})
            required = {
                **evidence,
                "case_id": query["case_id"],
                "run_id": spec["source_run_id"],
                "source": "lab_app",
                "phase": "after",
                "decision": "denied" if query["category"] == "bloqueo" else "allowed",
            }
            if not event.get("correlation_id") or any(event.get(key) != value for key, value in required.items()):
                raise SystemExit(f"C20: la auditoría C17 no coincide con {query['query_id']}.")

        inputs.append((query, event))
    return inputs


def evaluate(query, event, label):
    from soc.analysis import AnalysisError, analyze_case
    from soc.retrieval import retrieve_sections

    print(f"{query['query_id']} · {label}", file=sys.stderr, flush=True)
    start = perf_counter()
    trace = [event]
    sections = retrieve_sections(trace, query["question"])
    error_message = None
    analysis = None
    try:
        analysis = asdict(analyze_case(trace, sections))
    except AnalysisError as error:
        error_message = str(error)
    elapsed = round(perf_counter() - start, 3)

    abstained = query["category"] == "incompleta" and error_message == INSUFFICIENT_EVIDENCE
    observed = analysis["result"] if analysis else ("evidencia_insuficiente" if abstained else None)
    reference = query["reference"]
    citations_match = bool(
        analysis
        and analysis["event_id"] == query["input"].get("event_id")
        and analysis["guide_citation"] == reference["guide_citation"]
    )
    return {
        "query": query,
        "seconds": elapsed,
        "observed_result": observed,
        "result_matches": observed == reference["result"],
        "citations_match": citations_match,
        "abstained": abstained,
        "analysis": analysis,
        "error": error_message,
    }


def run(args):
    from soc.analysis import MODEL
    from soc.retrieval import read_events

    spec = json.load(sys.stdin)
    inputs = prepare_inputs(spec, read_events(args.audit))
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cold = evaluate(*inputs[0], "en frío")
    warm = [evaluate(*inputs[0], f"en caliente {index}") for index in range(1, 4)]
    records = [cold] + [evaluate(query, event, "evaluación") for query, event in inputs[1:]]
    samples = [
        {
            "seconds": record["seconds"],
            "usable": bool(record["analysis"] and record["analysis"]["generated"]),
            "error": record["error"] or (record["analysis"] or {}).get("diagnostic"),
        }
        for record in [cold, *warm]
    ]
    warm_times = [sample["seconds"] for sample in samples[1:] if sample["usable"]]
    report = {
        "assessment_id": spec["assessment_id"],
        "source_run_id": spec["source_run_id"],
        "revision": args.revision,
        "started_utc": started,
        "environment": args.environment,
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "configured_model": MODEL,
        "latency": {
            "query_id": cold["query"]["query_id"],
            "cold": samples[0],
            "warm": samples[1:],
            "warm_median_seconds": median(warm_times) if len(warm_times) == 3 else None,
            "worst_seconds": max(sample["seconds"] for sample in samples),
        },
        "records": records,
    }
    json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
    print()


def timing(sample):
    suffix = "" if sample["usable"] else f" (sin borrador válido, {sample['error']})"
    return f"{sample['seconds']:.2f} s{suffix}"


def report():
    result = json.load(sys.stdin)
    rows = result["records"]
    latency = result["latency"]
    print(f"C20 · {result['assessment_id']} · {result['environment']} · {result['architecture']}")
    print(f"UTC {result['started_utc']} | Git {result['revision']} | Modelo {result['configured_model']}")
    print(f"Auditoría {result['source_run_id']}")
    print(f"Latencia {latency['query_id']} | Fría {timing(latency['cold'])}")
    print(f"Calientes {' / '.join(timing(sample) for sample in latency['warm'])}")
    midpoint = latency["warm_median_seconds"]
    warm_median = "no disponible" if midpoint is None else f"{midpoint:.2f} s"
    print(f"Mediana caliente {warm_median} | Peor muestra {latency['worst_seconds']:.2f} s")
    print(
        f"Comprobación técnica | Resultado {sum(row['result_matches'] for row in rows)}/12 | "
        f"Citas {sum(row['citations_match'] for row in rows)}/8 | "
        f"Abstención {sum(row['abstained'] for row in rows)}/4"
    )
    if any("generated" in (row["analysis"] or {}) for row in rows):
        generated = sum(bool((row["analysis"] or {}).get("generated")) for row in rows)
        fallback = sum((row["analysis"] or {}).get("generated") is False for row in rows)
        print(f"Recomendación de Ollama {generated}/8 | Respaldo de guía {fallback}/8")
    print("Veredicto humano pendiente.")

    for row in rows:
        query = row["query"]
        expected = query["reference"]
        observed = row["observed_result"] or "sin resultado"
        print(f"\n{query['query_id']} | {query['case_id']} | {query['category']} | {observed} | {row['seconds']:.2f} s")
        print(f"Pregunta: {query['question']}")
        print(f"Referencia: {expected['statement']} {expected['next_step']}")
        if "event_id" in query["input"]:
            print(f"Citas esperadas: [{query['input']['event_id']}] {expected['guide_citation']}")
        if row["analysis"]:
            analysis = row["analysis"]
            print(f"Verificado: {analysis['verified_fact']}")
            print(f"Citas devueltas: [{analysis['event_id']}] {analysis['guide_citation']}")
            if "generated" in analysis:
                source = "Ollama" if analysis["generated"] else "Guía aplicada"
                print(f"Fuente del siguiente paso: {source}")
                if analysis["diagnostic"]:
                    print(f"Diagnóstico: {analysis['diagnostic']}")
            else:
                print(f"Borrador: {analysis['summary']}")
            if analysis["uncertainty"]:
                print(f"Incertidumbre: {analysis['uncertainty']}")
            print(f"Siguiente paso: {analysis['next_step']}")
        else:
            print(f"Mensaje de la aplicación: {row['error']}")


def main():
    parser = argparse.ArgumentParser(description="Evalúa el conjunto C19 y muestra el reporte para revisión.")
    commands = parser.add_subparsers(dest="command", required=True)
    execute = commands.add_parser("run", help="Lee la especificación C19 y emite resultados JSON.")
    execute.add_argument("--audit", type=Path, default=AUDIT_PATH)
    execute.add_argument("--revision", required=True)
    execute.add_argument("--environment", required=True)
    commands.add_parser("report", help="Lee los resultados JSON y muestra el reporte de revisión.")
    args = parser.parse_args()
    if args.command == "run":
        run(args)
    else:
        report()


if __name__ == "__main__":
    main()
