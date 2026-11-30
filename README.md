# Asistente SOC para incidentes bancarios simulados

**Seguridad de Sistemas · Grupo 7 · Tema 9**

[Demostración](#demostración) · [Arquitectura](#arquitectura) · [Instalación](#instalación) · [Evaluación y evidencia](#evaluación-y-evidencia)

Este laboratorio reproduce decisiones de seguridad en Banca Personas y Banca Empresas. La aplicación aplica cuatro controles y registra sus resultados. El panel SOC conecta cada conclusión con un evento de auditoría y una guía de respuesta. Ollama ayuda a seleccionar la siguiente acción de revisión y el analista guarda su veredicto.

Interbank es el caso de estudio. Las cuentas, los importes y los eventos de los escenarios son ficticios.

## Demostración

En Streamlit, pulsa **Entrar**, abre el servicio y elige un riesgo. Recorre la evidencia previa y pulsa **Probar el tratamiento**. El caso indica qué actor usar y qué acción corresponde.

| Etapa | Cuenta | Qué mostrar |
| --- | --- | --- |
| Solicitud | `PRE-01` | Elige un lote en borrador y pulsa **Enviar a aprobación**. |
| Firmas | `APR-01` y `APR-02` | Cada cuenta aprueba la misma versión. El recorrido identifica quién completó cada firma. |
| Verificación y pago | `EXE-01` | Ejecuta el pago simulado. La aplicación compara las huellas antes del asiento. |
| Análisis | `SOC-01` | Elige el incidente y pulsa **Analizar incidente**. El informe muestra el resultado verificado, las citas y la recomendación mientras Ollama la genera. |
| Validación | `SOC-01` | Guarda el veredicto humano y revisa que el último nodo quede completado. |

El recorrido de planillas en el panel de Empresa se actualiza cada tres segundos. Cada nodo usa registros del lote y la versión elegidos. En el panel SOC también se pueden seguir las consultas de movimientos y los intentos de transferencia.


### Exposición por servicio

La línea de tiempo encabeza cada caso. El área central presenta la traza previa y después los controles, los actores y el asistente SOC. **Datos y guías**, al pie, muestra el evento sintético seleccionado, los registros JSONL del tratamiento y el Markdown de las guías.

La primera autenticación dentro del tratamiento prepara una sesión aislada con los datos ficticios iniciales. Usa las contraseñas del laboratorio y el autenticador que ya configuraste. Cambia de actor desde el mismo caso. Si quieres repetirlo desde cero, abre **Reiniciar la sesión de exposición** y pulsa **Preparar demo nueva**.

Identidad visual de referencia: [logotipo de Interbank](https://commons.wikimedia.org/wiki/File:Interbank_logo.svg). Fotografías de [Mikhail Fesenko](https://unsplash.com/photos/p6YWrjhmjhM), [Atlantic Money](https://unsplash.com/photos/j6LFEedJ2FM) y [Vitaly Gariev](https://unsplash.com/photos/Kul6JqIDA3I). Las fotos son ilustrativas.

### Controles implementados

| Caso | Riesgo del escenario | Control y evidencia |
| --- | --- | --- |
| S1-R1 · Transferencia | Transacción sin segundo factor | TOTP ligado a la orden. La operación sin código queda pendiente. [G-MFA](guides/G-MFA.md) |
| S1-R2 · Movimientos | Consulta de otra cuenta | Validación de titularidad en el servidor. La consulta ajena devuelve cero movimientos. [G-ACC](guides/G-ACC.md) |
| S2-R1 · Planilla | Pago con firmas insuficientes | Dos aprobadores distintos sobre la misma versión. El servidor bloquea el pago con una sola firma. [G-APR](guides/G-APR.md) |
| S2-R2 · Integridad | Diferencia entre el lote aprobado y el ejecutado | Huella SHA-256 vinculada a las firmas. El servidor bloquea el asiento si las huellas difieren. [G-INT](guides/G-INT.md) |

## Arquitectura

[![Arquitectura del asistente SOC en EC2 y protocolos de comunicación](docs/arquitectura/arquitectura-soc.png)](docs/arquitectura/arquitectura-soc.svg)

Compose publica Streamlit en `127.0.0.1:8501` del host. La aplicación consulta a Ollama por la red de Compose. Los datos SQLite y el modelo se guardan en volúmenes persistentes.

El panel recupera la guía del evento decisivo y arma el resultado y las citas a partir de la evidencia. Ollama devuelve una recomendación de un conjunto acotado con un esquema JSON de un campo. La interfaz muestra los fragmentos válidos a medida que llegan. Si el flujo queda incompleto o devuelve un valor inválido, el informe conserva el resultado comprobado y etiqueta la recomendación de respaldo como guía aplicada.

## Instalación

### 1. Arrancar los servicios

Ejecuta en un host Linux con Python 3, Docker Engine, Docker Compose y Git. Si tu usuario ya tiene permisos de Docker, puedes omitir `sudo`.

```bash
git clone https://github.com/marKoGit13/soc-g7-lab.git
cd soc-g7-lab
sudo docker compose up -d --build
sudo docker compose exec -T ollama ollama pull qwen3:1.7b
```

### 2. Inicializar las cuentas de una instalación nueva

```bash
mkdir -p runtime
chmod 700 runtime
python3 -m tools.seed --make-demo-passwords runtime/demo-passwords.json
sudo docker compose exec -T app python -m tools.seed --if-empty < runtime/demo-passwords.json
```

Conserva el archivo de contraseñas en `runtime/` y consulta el valor localmente cuando cambies de cuenta. Una instalación existente usa sus credenciales actuales.

Para probar TOTP con `P-01`, ejecuta `sudo docker compose exec -T app python -m tools.enroll_totp P-01` y registra el secreto en tu autenticador. El secreto se muestra en la terminal del operador.

### 3. Abrir el panel

Si lo instalaste en una EC2, abre un túnel desde tu equipo con la IP pública actual.

```bash
ssh -N -L 8501:127.0.0.1:8501 -i /ruta/labsuser.pem ubuntu@IP_EC2
```

Abre [http://127.0.0.1:8501](http://127.0.0.1:8501).

## Evaluación y evidencia

| Evidencia | Contenido |
| --- | --- |
| [Línea base EV6](fixtures/baseline/README.md) | Cuatro escenarios sintéticos previos a los controles. |
| [Regresión de controles](tools/regression_c17.py) | Ocho resultados verificados en EC2. Un bloqueo y una operación legítima por control. |
| [Consultas de evaluación](fixtures/evaluation/C19-consultas.json) | Doce consultas con la respuesta esperada y los eventos de referencia. |
| [Resultados C20](docs/evidencias/C20-evaluacion-soc.md) | Medición original, revisión humana y remedición de la versión de demostración. |

### Remedición de la versión de demostración

El 30 de noviembre de 2026 se repitieron las 12 consultas de C19-v1 con `qwen3:1.7b` en una EC2 `m5.large`. La versión evaluada ([`d90be32`](https://github.com/marKoGit13/soc-g7-lab/commit/d90be329147d6e9e4664a5369097fffcc898a6a7)) cumplió las cinco metas técnicas.

| Indicador | Resultado | Meta |
| --- | --- | --- |
| Resultado técnico correcto | 12 de 12 | Al menos 10 de 12 |
| Evento y sección de guía correctos | 8 de 8 | Al menos 7 de 8 |
| Abstención ante evidencia incompleta | 4 de 4 | 4 de 4 |
| Latencia en frío de Q01 | 22,73 s | Hasta 60 s |
| Mediana en caliente de Q01 | 3,24 s | Hasta 20 s |

Ollama generó las **8 de 8** recomendaciones y la aplicación usó la guía de respaldo en **0 de 8** casos. La mediana en caliente corresponde a tres repeticiones de Q01. Marko revisó las ocho recomendaciones de esta corrida y las confirmó sin observaciones.

### Pruebas y registros

```bash
sudo docker compose exec -T app python - < tests/test_guide_matrix.py
sudo docker compose exec -T app python - < tests/test_soc_analysis.py
sudo docker compose exec -T app python - < tests/test_workflow.py
sudo docker compose exec -T app python -m tools.export_audit
```

La exportación genera `/data/audit/events.jsonl` desde SQLite. Los eventos del mismo intento comparten `correlation_id`. Las planillas se siguen por lote y versión a través de los intentos.

## Estructura

| Ruta | Contenido |
| --- | --- |
| [app.py](app.py) y [ui.py](ui.py) | Sesión, navegación y vista del recorrido |
| [bank/](bank/) | Controles, estado bancario y registros de auditoría |
| [soc/](soc/) y [guides/](guides/) | Recuperación, análisis, seguimiento del proceso y revisión |
| [fixtures/](fixtures/) | Datos ficticios y consultas reproducibles |
| [tests/](tests/) y [tools/](tools/) | Pruebas y herramientas operativas |

Proyecto académico del Grupo 7 de Seguridad de Sistemas.
