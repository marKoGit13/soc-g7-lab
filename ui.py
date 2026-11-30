from html import escape
from pathlib import Path

import streamlit as st


def render_flow(title, stages):
    if not stages:
        return
    latest = max((i for i, stage in enumerate(stages) if stage.status != "pending"), default=0)
    current = next((i for i, stage in enumerate(stages) if stage.status == "active"), latest)
    statuses = {"done": "Completado", "active": "En curso", "blocked": "Bloqueado", "pending": "Pendiente"}
    nodes = []
    for index, stage in enumerate(stages):
        selected = " current" if index == current else ""
        nodes.append(
            f'<li class="soc-node {stage.status}{selected}">'
            f'<span class="soc-dot" aria-hidden="true">{index + 1}</span>'
            f'<strong>{escape(stage.name)}</strong><span>{escape(stage.detail)}</span>'
            f'<small>{statuses[stage.status]}</small></li>'
        )
    st.html(
        f'<section class="soc-flow"><h3>{escape(title)}</h3>'
        f'<ol style="--stages:{len(stages)}">{"".join(nodes)}</ol></section>'
    )


def apply_styles():
    st.html(Path(__file__).with_name("workflow.css"))
