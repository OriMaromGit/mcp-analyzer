"""Basic server-rendered UI: run health, visibility grid, query detail, experiments."""
from __future__ import annotations

from collections import defaultdict

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from jinja2 import DictLoader, Environment, select_autoescape

from . import db
from .score import need_scores

app = FastAPI(title="mcp-analyzer")

BASE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>mcp-analyzer</title><style>
body{font:14px system-ui,sans-serif;margin:16px;max-width:1100px}table{border-collapse:collapse}
td,th{border:1px solid #ccc;padding:3px 6px;text-align:left}nav a{margin-right:12px}.bad{color:#b00}
.muted{color:#777}</style></head><body><nav><a href="/">Run health</a><a href="/grid">Visibility grid</a>
<a href="/experiments">Experiments</a></nav>{% block body %}{% endblock %}</body></html>"""

TPL = {
    "base": BASE,
    "health": """{% extends "base" %}{% block body %}<h2>Run health</h2>
<p>Calls today: {{ today }} / 150. Raw responses waiting for the 24h purge: {{ raw }}.</p>
<table><tr><th>Run</th><th>Kind</th><th>Started</th><th>Status</th><th>Probes</th><th>Errors</th><th>Note</th></tr>
{% for r in runs %}<tr><td>{{ r.id }}</td><td>{{ r.kind }}</td><td>{{ r.started_at.strftime('%Y-%m-%d %H:%M') }}</td>
<td class="{{ 'bad' if r.status != 'ok' }}">{{ r.status }}</td><td>{{ r.probes }}</td><td>{{ r.errors }}</td>
<td>{{ r.note or '' }}</td></tr>{% endfor %}</table>{% endblock %}""",
    "grid": """{% extends "base" %}{% block body %}<h2>Visibility grid</h2>
<p class="muted">Top-10 presence per need, latest probe of each phrasing. Tracked models first.</p>
<table><tr><th>Need</th>{% for g in groups %}<th>{{ labels.get(g, g[-12:]) }}</th>{% endfor %}</tr>
{% for n in needs %}<tr><td>{{ n.code }}{% if n.holdout %} <span class="muted">(holdout)</span>{% endif %}
{% for p in n.phrasings %} <a href="/query/{{ p }}">q</a>{% endfor %}</td>
{% for g in groups %}{% set s = n.scores.get(g) %}<td>{% if s %}{{ '%.0f'|format(s.presence*100) }}%
{% if s.mean_rank %}<span class="muted">#{{ '%.1f'|format(s.mean_rank) }}</span>{% endif %}
{% if s.near_miss %}<span class="muted">nm {{ '%.0f'|format(s.near_miss*100) }}%</span>{% endif %}{% endif %}</td>{% endfor %}
</tr>{% endfor %}</table>{% endblock %}""",
    "query": """{% extends "base" %}{% block body %}<h2>Query: {{ ph.query }}</h2>
<p>Need: {{ ph.code }} · agent: {{ ph.agent }} · probes: {{ history|length }}</p>
{% if latest %}<h3>Latest top 10 ({{ latest.called_at.strftime('%Y-%m-%d %H:%M') }}, total {{ latest.total_count }})</h3>
<table><tr><th>#</th><th>Model</th><th>Seller</th><th>USD</th><th>Query terms in title</th><th>In description</th></tr>
{% for r in rows %}<tr><td>{{ r.rank }}</td><td>{{ r.label }}</td><td>{{ r.seller_domain or '' }}</td>
<td>{{ '' if r.usd is none else ('yes' if r.usd else 'no') }}</td><td>{{ r.title_terms|join(', ') }}</td>
<td>{{ r.desc_terms|join(', ') }}</td></tr>{% endfor %}</table>{% endif %}
<h3>History</h3><table><tr><th>Probe</th><th>When</th><th>Run</th><th>Repeat</th><th>Total</th><th>Error</th></tr>
{% for h in history %}<tr><td>{{ h.id }}</td><td>{{ h.called_at.strftime('%Y-%m-%d %H:%M') }}</td><td>{{ h.run_id }}</td>
<td>{{ h.repeat_no }}</td><td>{{ h.total_count }}</td><td class="bad">{{ h.error or '' }}</td></tr>{% endfor %}</table>
{% endblock %}""",
    "experiments": """{% extends "base" %}{% block body %}<h2>Suggestions</h2>
<p class="muted">Shown for review only. Never applied automatically.</p>
<table><tr><th>Model</th><th>Need</th><th>Suggestion</th><th>Status</th></tr>
{% for s in suggestions %}<tr><td>{{ s.group_key }}</td><td>{{ s.code or '' }}</td><td>{{ s.text }}</td><td>{{ s.status }}</td></tr>{% endfor %}</table>
<h2>Experiments</h2><p class="muted">Observational. Supported only when lift exceeds 2x noise.</p>
<table><tr><th>Model</th><th>Change</th><th>Changed</th><th>Lift</th><th>Noise</th><th>Verdict</th></tr>
{% for e in experiments %}<tr><td>{{ e.group_key }}</td><td>{{ e.change_desc }}</td><td>{{ e.changed_at.date() }}</td>
<td>{{ e.lift if e.lift is not none else '' }}</td><td>{{ e.noise if e.noise is not none else '' }}</td>
<td>{{ e.verdict or '' }} <span class="muted">({{ e.label }})</span></td></tr>{% endfor %}</table>{% endblock %}""",
}
env = Environment(loader=DictLoader(TPL), autoescape=select_autoescape(default=True))


def render(name, **kw):
    return HTMLResponse(env.get_template(name).render(**kw))


@app.get("/", response_class=HTMLResponse)
def health():
    with db.connect() as c:
        runs = c.execute("""SELECT r.*, count(p.id) probes, count(p.error) errors FROM run r
                            LEFT JOIN probe p ON p.run_id = r.id GROUP BY r.id ORDER BY r.id DESC LIMIT 30""").fetchall()
        today = c.execute("SELECT count(*) c FROM probe WHERE called_at >= date_trunc('day', now())").fetchone()["c"]
        raw = c.execute("SELECT count(*) c FROM raw_response").fetchone()["c"]
    return render("health", runs=runs, today=today, raw=raw)


def latest_ranked(c) -> dict[int, list[str]]:
    """phrasing_id -> group keys in rank order from its latest successful probe."""
    rows = c.execute("""
        WITH latest AS (SELECT DISTINCT ON (phrasing_id) id, phrasing_id FROM probe
                        WHERE error IS NULL AND n_results IS NOT NULL ORDER BY phrasing_id, called_at DESC)
        SELECT l.phrasing_id, r.rank, coalesce(m.group_key, r.product_id) g
        FROM latest l JOIN result r ON r.probe_id = l.id LEFT JOIN model_group m ON m.product_id = r.product_id
        ORDER BY l.phrasing_id, r.rank""").fetchall()
    out = defaultdict(list)
    for r in rows:
        out[r["phrasing_id"]].append(r["g"])
    return out


@app.get("/grid", response_class=HTMLResponse)
def grid():
    with db.connect() as c:
        ranked = latest_ranked(c)
        needs = c.execute("SELECT n.*, array_agg(p.id ORDER BY p.id) phs FROM need n JOIN phrasing p ON p.need_id = n.id "
                          "WHERE p.active GROUP BY n.id ORDER BY n.code").fetchall()
        labels = {r["group_key"]: r["label"] for r in c.execute("SELECT * FROM tracked").fetchall()}
    rows, totals = [], defaultdict(float)
    for n in needs:
        scores = need_scores([ranked[p] for p in n["phs"] if p in ranked])
        for g, s in scores.items():
            totals[g] += s["presence"]
        rows.append({"code": n["code"], "holdout": n["holdout"], "phrasings": n["phs"], "scores": scores})
    others = sorted((g for g in totals if g not in labels), key=lambda g: -totals[g])[:15]
    return render("grid", needs=rows, groups=list(labels) + others, labels=labels)


@app.get("/query/{phrasing_id}", response_class=HTMLResponse)
def query(phrasing_id: int):
    with db.connect() as c:
        ph = c.execute("SELECT p.*, n.code FROM phrasing p JOIN need n ON n.id = p.need_id WHERE p.id = %s",
                       (phrasing_id,)).fetchone()
        history = c.execute("SELECT * FROM probe WHERE phrasing_id = %s ORDER BY called_at DESC", (phrasing_id,)).fetchall()
        latest = next((h for h in history if h["error"] is None and h["n_results"] is not None), None)
        rows = []
        if latest:
            rows = c.execute("""SELECT r.*, coalesce(t.label, m.group_key, r.product_id) label FROM result r
                                LEFT JOIN model_group m ON m.product_id = r.product_id
                                LEFT JOIN tracked t ON t.group_key = m.group_key
                                WHERE r.probe_id = %s AND r.rank <= 10 ORDER BY r.rank""", (latest["id"],)).fetchall()
    return render("query", ph=ph, history=history, latest=latest, rows=rows)


@app.get("/experiments", response_class=HTMLResponse)
def experiments():
    with db.connect() as c:
        sug = c.execute("SELECT s.*, n.code FROM suggestion s LEFT JOIN need n ON n.id = s.need_id ORDER BY s.id DESC").fetchall()
        exps = c.execute("SELECT * FROM experiment ORDER BY changed_at DESC").fetchall()
    return render("experiments", suggestions=sug, experiments=exps)
