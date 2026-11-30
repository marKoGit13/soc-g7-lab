# Asistente SOC del Grupo 7

Laboratorio de Seguridad de Sistemas para analizar incidentes bancarios simulados con Streamlit y Ollama. Usa datos ficticios.

## Inicio en EC2

1. Ejecutar `sudo docker compose up -d --build`.
2. Descargar el modelo con `sudo docker compose exec -T ollama ollama pull qwen2.5:1.5b`.
3. Acceder a Streamlit mediante un túnel SSH al puerto 8501 de la EC2.

## Evidencia previa

El [índice de trazas del Anexo B](fixtures/baseline/README.md) contiene la línea base sintética de los cuatro casos.
