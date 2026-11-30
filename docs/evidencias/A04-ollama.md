# A04 Medición de Ollama en CPU

Se ejecutó una consulta en frío y tres en caliente por configuración en una EC2 m5.large. Se usó la traza sintética [EV6-01](../../fixtures/baseline/EV6-01.jsonl), contexto de 2048 y temperatura 0.

| Configuración | Tope de tokens | Fría | Carga en frío | Caliente 1 | Caliente 2 | Caliente 3 | Mediana caliente |
|---|---:|---:|---:|---:|---:|---:|---:|
| qwen2.5:1.5b | 200 | 45.39 s | 3.84 s | 29.45 s | 29.53 s | 29.63 s | 29.53 s |
| qwen2.5:0.5b | 120 | 16.47 s | 1.07 s | 8.90 s | 8.95 s | 8.96 s | 8.95 s |
| qwen3:1.7b | 120 | 33.13 s | 2.83 s | 14.29 s | 14.28 s | 14.21 s | 14.28 s |
| qwen3:1.7b ajustado | 120 | 29.14 s | 2.92 s | 15.96 s | 16.08 s | 16.19 s | 16.08 s |
| qwen3:4b ajustado | 120 | 89.87 s | 5.34 s | 47.93 s | 48.04 s | 47.97 s | 47.97 s |

Las solicitudes a Qwen3 llevaron `think: false`. El prompt ajustado pidió moneda PEN, dos líneas y una cita para cada evento.

Se eligió `qwen3:1.7b` para la integración. Las respuestas de muestra de ambos Qwen2.5 interpretaron mal el MFA. Qwen3 1.7B acertó sobre la ausencia de MFA en la primera prueba, asumió euros y omitió la cita de inicio de sesión. Con el prompt ajustado, describió incorrectamente la transferencia como pendiente. El 4B superó ambos objetivos de latencia y su respuesta se cortó.

Referencia humana: P-01 inició sesión con contraseña [EV6-01-01]. La orden T-001 se registró por S/ 50.00 sin segundo factor [EV6-01-02]. En C09 se volverán a evaluar las respuestas con hechos y citas extraídos de los eventos.
