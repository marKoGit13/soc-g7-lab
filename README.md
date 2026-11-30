# Asistente SOC del Grupo 7

Laboratorio de Seguridad de Sistemas para analizar incidentes bancarios simulados con Streamlit y Ollama. Usa datos ficticios.

## Inicio en EC2

1. Ejecutar `sudo docker compose up -d --build`.
2. Descargar el modelo con `sudo docker compose exec -T ollama ollama pull qwen3:1.7b`.
3. Acceder a Streamlit mediante un túnel SSH al puerto 8501 de la EC2.

## Evidencia previa

El [índice de trazas del Anexo B](fixtures/baseline/README.md) contiene la línea base sintética de los cuatro casos.

## Auditoría del laboratorio

SQLite registra los eventos de MFA junto con las decisiones de la aplicación. Para exportar la evidencia de la ejecución, usar `sudo docker compose exec -T app python -m tools.export_audit`. El archivo `/data/audit/events.jsonl` se regenera desde SQLite conservando un registro por evento. Los eventos de una misma verificación comparten `correlation_id`.

## Guías del SOC

La [guía G-MFA](guides/G-MFA.md) documenta cómo interpretar una solicitud, un rechazo y un asiento de transferencia. Después de exportar la auditoría, usar `sudo docker compose exec -T app python -m tools.retrieve_guide`. El comando toma la correlación más reciente y admite `--correlation-id` para elegir otra.

## Panel SOC

Ingresa como `SOC-01` con su credencial local. Pulsa «Actualizar auditoría», elige la correlación y pulsa «Analizar incidente». El panel verifica el resultado y resuelve las citas contra los eventos y guías recuperados. El borrador de Ollama se guarda junto con el veredicto del analista, las citas y la hora de revisión.

## Consulta de movimientos

Entra como `P-01` y consulta `C-101` para verificar un acceso propio. La consulta de `C-202` debe mostrar «Acceso denegado». El analista puede recuperar la [guía G-ACC](guides/G-ACC.md) para ambas decisiones.

## Doble aprobación de planillas

`PRE-01` envía el lote a aprobación. `APR-01` y `APR-02` aprueban la misma versión por separado. `EXE-01` puede ejecutar el pago simulado cuando hay dos firmas válidas. El panel SOC cita la [guía G-APR](guides/G-APR.md) y el evento de auditoría del intento.

## Integridad de planillas

Cada aprobación se vincula con la huella SHA-256 de la versión. El identificador ficticio del beneficiario representa también su destino en el laboratorio. El ejecutor compara la huella aprobada y la recalculada antes del asiento. Desde el panel del preparador, «Crear nueva versión» conserva la versión anterior y abre un borrador con cero firmas vigentes. La [guía G-INT](guides/G-INT.md) describe la verificación. La prueba de integridad reproduce diferencias de huellas en una base temporal.

## Pruebas de recuperación y citas

La matriz `tests/test_guide_matrix.py` usa respuestas simuladas para verificar las cuatro guías, las citas válidas y el rechazo de referencias inventadas. En la EC2, ejecutar `sudo docker compose exec -T app python - < tests/test_guide_matrix.py`.
