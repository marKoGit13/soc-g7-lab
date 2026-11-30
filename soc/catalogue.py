import json
from dataclasses import dataclass
from pathlib import Path

ASSETS = {
    "landing": "https://images.unsplash.com/photo-1631624215749-b10b3dd7bca7?auto=format&fit=crop&w=1400&q=82",
    "brand": "https://upload.wikimedia.org/wikipedia/commons/c/ca/Interbank_logo.svg",
    "S1": "https://images.unsplash.com/photo-1681825984459-47ee999da245?auto=format&fit=crop&w=900&q=78",
    "S2": "https://images.unsplash.com/photo-1758519289022-5f9dea0d8cdc?auto=format&fit=crop&w=900&q=78",
}

SERVICES = {
    "S1": ("Servicio 1", "Banca Personas", "Transferencias y consultas de movimientos."),
    "S2": ("Servicio 2", "Banca Empresas", "Aprobación, integridad y pago de planillas."),
}

PERSONAL_SOC = (
    ("SOC-01", "Analista SOC", "Selecciona el intento, revisa las citas y guarda el veredicto."),
    ("Ollama", "Asistente", "Propone el siguiente paso a partir del evento y la guía."),
)
PAYROLL_ACTORS = (
    ("PRE-01", "Preparador", "Envía el lote y, si corresponde, crea una versión nueva."),
    ("APR-01", "Primer aprobador", "Firma la versión que preparó PRE-01."),
    ("APR-02", "Segundo aprobador", "Completa la doble firma de esa misma versión."),
    ("EXE-01", "Ejecutor", "Comprueba el bloqueo y registra el pago autorizado."),
    *PERSONAL_SOC,
)
CASE_ACTORS = {
    "S1-R1": (
        ("P-01", "Cliente", "Solicita la verificación. Prueba con el campo vacío y luego con su código TOTP."),
        *PERSONAL_SOC,
    ),
    "S1-R2": (
        ("P-01", "Cliente", "Consulta C-202 y C-101 para comparar ambas decisiones."),
        ("P-02", "Titular de C-202", "Actor de referencia para identificar la cuenta ajena."),
        *PERSONAL_SOC,
    ),
    "S2-R1": PAYROLL_ACTORS,
    "S2-R2": PAYROLL_ACTORS,
}

CASES_GUIDES = {"S1-R1": "G-MFA", "S1-R2": "G-ACC", "S2-R1": "G-APR", "S2-R2": "G-INT"}


@dataclass(frozen=True)
class Case:
    title: str
    object_id: str
    baseline: str
    stages: tuple[tuple[str, str], ...]
    control: str
    steps: tuple[str, ...]


CASES = {
    "S1-R1": Case(
        "Transferencia sin segundo factor", "T-001", "EV6-01",
        (("Inicio de sesión", "P-01 inició sesión con contraseña."),
         ("Transferencia sin MFA", "La traza sintética registró un débito de S/ 50,00 y un saldo de S/ 300,00.")),
        "La orden solo se registra cuando el servidor valida el código TOTP.",
        ("Entra como P-01, solicita la verificación y confirma con el código vacío para observar el rechazo.",
         "Introduce un código válido de tu autenticador para registrar la transferencia.",
         "Entra como SOC-01 y revisa la decisión del intento.")),
    "S1-R2": Case(
        "Consulta de movimientos de otra cuenta", "C-202", "EV6-02",
        (("Inicio de sesión", "P-01 inició sesión con la cuenta C-101."),
         ("Consulta de otra cuenta", "La traza sintética devolvió tres movimientos de C-202.")),
        "El servidor comprueba la titularidad antes de devolver movimientos.",
        ("Entra como P-01 y consulta C-202. La vista debe mostrar acceso denegado.",
         "Consulta C-101 con la misma sesión para comprobar el acceso autorizado.",
         "Entra como SOC-01 y compara las dos decisiones.")),
    "S2-R1": Case(
        "Pago de planilla con firmas insuficientes", "L-001", "EV6-03",
        (("Primera firma", "APR-01 registró una de las dos aprobaciones requeridas."),
         ("Pago con una firma", "La traza sintética registró un pago simulado de S/ 2.000,00.")),
        "El pago requiere dos aprobaciones válidas de personas distintas sobre la misma versión.",
        ("Como PRE-01, envía L-001. Como APR-01, registra la primera firma.",
         "Como EXE-01, intenta ejecutar. El servidor debe bloquear el pago con una firma.",
         "Como APR-02, registra la segunda firma. Como EXE-01, ejecuta el pago y luego revísalo como SOC-01.")),
    "S2-R2": Case(
        "Cambio de una planilla aprobada", "L-002", "EV6-04",
        (("Versión aprobada", "La segunda firma dejó una huella aprobada por S/ 2.000,00."),
         ("Pago con huella distinta", "La traza sintética registró un pago de S/ 2.050,00 con otra huella.")),
        "El servidor compara la huella SHA-256 y exige firmas de la versión que va a ejecutar.",
        ("Como PRE-01, envía L-002 y solicita las dos firmas.",
         "Antes del pago, crea una versión nueva desde PRE-01. Comprueba que esa versión vuelve a cero firmas.",
         "Aprueba la nueva versión con APR-01 y APR-02. Como EXE-01, ejecuta y revisa las huellas.",
         "Como SOC-01, analiza la verificación y guarda el veredicto.")),
}


def baseline_events(case):
    path = Path(__file__).resolve().parents[1] / "fixtures" / "baseline" / f"{case.baseline}.jsonl"
    return tuple(json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line)
