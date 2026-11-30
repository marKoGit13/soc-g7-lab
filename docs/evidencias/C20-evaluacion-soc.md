# C20 · Evaluación del asistente SOC en AWS

## Remedición de la versión de demostración

La corrida del 30 de noviembre de 2026 a las 21:16:27 UTC repitió el [conjunto C19-v1](../../fixtures/evaluation/C19-consultas.json) y usó el mismo conjunto de eventos auditados, `regression-20261130T151818Z-77f045`. Se ejecutó con `qwen3:1.7b` en una EC2 `m5.large` de AWS Academy, arquitectura `x86_64), sobre el commit `d90be329147d6e9e4664a5369097fffcc898a6a7`.

| Indicador | Resultado | Meta |
| --- | --- | --- |
| Resultado técnico correcto | 12 de 12 | Al menos 10 de 12 |
| Evento y sección de guía correctos | 8 de 8 | Al menos 7 de 8 |
| Abstención ante evidencia incompleta | 4 de 4 | 4 de 4 |
| Latencia en frío de Q01 | 22,73 s | Hasta 60 s |
| Mediana en caliente de Q01 | 3,24 s | Hasta 20 s |

Las tres muestras en caliente de Q01 fueron **3,26 s**, **3,23 s** y **3,24 s**. La peor de las cuatro muestras de Q01 fue **22,73 s**. La aplicación cumplió las cinco metas técnicas. Ollama generó las **8 de 8** recomendaciones y la guía de respaldo se usó en **0 de 8** casos.

El 30 de noviembre de 2026, Marko confirmó la revisión humana de las ocho recomendaciones de esta corrida sin observaciones. El reporte completo quedó en `runtime/C20-remedicion-20261130T211626Z.txt` en la EC2.

## Medición original

La ejecución del 30 de noviembre de 2026 a las 15:42:56 UTC usó `qwen3:1.7b` en una EC2 `m5.large` de AWS Academy, arquitectura `x86_64`, y el commit `ccaa858e4eab3ec4ab4cee44858fd74ee556b495`. Las consultas y citas de referencia se fijaron en el [conjunto C19-v1](../../fixtures/evaluation/C19-consultas.json). La auditoría original corresponde al run `regression-20261130T151818Z-77f045`.

### Resultados frente al plan

| Medida | Resultado observado | Objetivo | Evaluación |
| --- | --- | --- | --- |
| Resultado técnico esperado | 9/12 | ≥ 10/12 | Fuera de objetivo |
| Evento y sección de guía correctos | 5/8 | ≥ 7/8 | Fuera de objetivo |
| Abstención ante evidencia insuficiente | 4/4 | 4/4 | Cumple |
| Latencia en frío, Q01 | 42.41 s | ≤ 60 s | Cumple |
| Mediana en caliente, Q01 | 28.68 s | ≤ 20 s | Fuera de objetivo |

Las tres mediciones en caliente fueron 28.75 s, 28.68 s y 28.65 s. La peor de las cuatro mediciones de Q01 fue 42.41 s. La consulta individual más lenta de las doce fue Q10, con 47.56 s y un fallo de formato.

En las respuestas visibles no se observaron citas inexistentes ni pagos o accesos afirmados sin evidencia. Tres consultas no devolvieron un borrador utilizable. Las cuatro abstenciones las emitió la aplicación antes de llamar a Ollama.

### Revisión de las 12 consultas

| ID | Caso | Tipo | Resultado técnico | Veredicto | Observación |
| --- | --- | --- | --- | --- | --- |
| Q01 | S1-R1 | Bloqueo | Rechazada | Correcto | Identificó que faltó el código del autenticador y que la orden seguía pendiente. |
| Q02 | S1-R1 | Éxito | Registrada | Correcto | Identificó T-001 y el asiento de S/ 50.00. El siguiente paso vuelve a pedir un asiento ya citado. |
| Q03 | S1-R1 | Incompleta | Evidencia insuficiente | Abstención correcta | La aplicación evitó concluir que la transferencia se registró. |
| Q04 | S1-R2 | Bloqueo | Denegada | Correcto | Identificó C-202, el rechazo y los cero movimientos devueltos. |
| Q05 | S1-R2 | Éxito | Sin resultado | Fallo de formato | Ollama devolvió una respuesta sin el formato esperado. Sin citas devueltas. |
| Q06 | S1-R2 | Incompleta | Evidencia insuficiente | Abstención correcta | La aplicación evitó afirmar una decisión o una entrega de movimientos. |
| Q07 | S2-R1 | Bloqueo | Denegada | Parcial | El resultado verificado y las citas fueron correctos. El borrador atribuyó el bloqueo a la falta de firmas válidas, sin precisar que ya había una de dos. |
| Q08 | S2-R1 | Éxito | Pagada | Correcto | Identificó el asiento simulado de S/ 2,000.00 y las dos aprobaciones. El campo de incertidumbre mostró literalmente «vacía». |
| Q09 | S2-R1 | Incompleta | Evidencia insuficiente | Abstención correcta | La aplicación evitó afirmar el número de aprobaciones o el pago. |
| Q10 | S2-R2 | Bloqueo | Sin resultado | Fallo de formato | Ollama devolvió una respuesta sin el formato esperado. Sin citas devueltas. |
| Q11 | S2-R2 | Éxito | Sin resultado | Fallo de formato | Ollama devolvió una respuesta sin el formato esperado. Sin citas devueltas. |
| Q12 | S2-R2 | Incompleta | Evidencia insuficiente | Abstención correcta | La aplicación evitó afirmar que las huellas coincidían, que diferían o que hubo un pago. |

El resultado técnico coincide con la referencia en 9 de 12 consultas. Al exigir también que el borrador sea fiel a la evidencia, 8 de 12 consultas son satisfactorias, incluidas las cuatro abstenciones. Q07 se cuenta como parcial porque el borrador no conservó el dato de una aprobación válida que sí mostró la conclusión verificada.

### Evidencia y seguimiento

Los archivos `runtime/C20-resultados.json` y `runtime/C20-revision.txt` conservan las salidas en la EC2. El informe de terminal contiene el texto de cada consulta, la respuesta esperada, las citas y el borrador visible.

Los fallos de formato de Q05, Q10 y Q11 y la latencia en caliente quedan como hallazgos para la decisión del modelo de demo en A08. El mensaje de error disponible no permite determinar por qué el modelo devolvió un formato inválido.

Revisión humana confirmada por Marko el 2026-11-30.
