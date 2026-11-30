FROM python:3.12-slim
WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --user-group --uid 10001 soc \
    && install -d -o soc -g soc /data

COPY app.py ui.py demo_ui.py workflow.css ./
COPY .streamlit ./.streamlit
COPY bank ./bank
COPY tools ./tools
COPY soc ./soc
COPY guides ./guides
COPY fixtures/demo.json ./fixtures/demo.json
COPY fixtures/baseline ./fixtures/baseline
USER soc
ENV STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501"]
