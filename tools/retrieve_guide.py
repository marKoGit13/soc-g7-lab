import argparse

from soc.retrieval import read_events, retrieve_sections


def main():
    parser = argparse.ArgumentParser(description="Recuperar guías para un incidente de la auditoría.")
    parser.add_argument("--correlation-id", help="Usa la correlación más reciente si se omite.")
    args = parser.parse_args()

    try:
        events = read_events()
    except FileNotFoundError as error:
        raise SystemExit("Primero exporta la auditoría con python -m tools.export_audit.") from error
    if not events:
        raise SystemExit("La auditoría aún no contiene eventos.")

    correlation = args.correlation_id or events[-1]["correlation_id"]
    trace = [event for event in events if event["correlation_id"] == correlation]
    if not trace:
        raise SystemExit("La correlación indicada no existe en el JSONL.")

    sections = retrieve_sections(trace)
    if not sections:
        raise SystemExit("No se encontró una sección pertinente para esta correlación.")

    print(f"Correlación: {correlation}")
    print("Eventos:", ", ".join(event["action"] for event in trace))
    for section in sections:
        print(f"\n{section.citation}\n{section.text}")


if __name__ == "__main__":
    main()
