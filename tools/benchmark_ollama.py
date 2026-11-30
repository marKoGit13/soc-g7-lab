import argparse
import json
import sys
from statistics import median
from urllib.request import Request, urlopen


def generate(payload):
    request = Request(
        "http://ollama:11434/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=90) as response:
        return json.load(response)


parser = argparse.ArgumentParser()
parser.add_argument("--model", default="qwen2.5:1.5b")
parser.add_argument("--max-tokens", type=int, default=200)
args = parser.parse_args()

trace = sys.stdin.read().strip()
prompt = (
    "Analiza esta traza SOC sintética en dos o tres frases en español. "
    "Indica cómo se inició la sesión, si se aplicó un segundo factor "
    "y qué ocurrió con la transferencia. Los importes están en céntimos. "
    "Cita los IDs de los eventos que respaldan tu respuesta y usa solo la traza.\n\n"
    f"{trace}"
)

generate({"model": args.model, "keep_alive": 0})
durations = []
print(f"Modelo: {args.model} | Traza: EV6-01")

for label in ("Fría", "Caliente 1", "Caliente 2", "Caliente 3"):
    result = generate({
        "model": args.model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "5m",
        "options": {"temperature": 0, "num_ctx": 2048, "num_predict": args.max_tokens},
    })
    total = result["total_duration"] / 1e9
    load = result["load_duration"] / 1e9
    durations.append(total)
    print(f"{label}: total={total:.2f} s | carga={load:.2f} s")

print(f"Mediana caliente: {median(durations[1:]):.2f} s")
print(f"Respuesta de muestra: {result['response'].strip()}")
