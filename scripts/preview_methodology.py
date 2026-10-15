"""Local read-only preview API, using explicit synthetic fixtures. Never use in production.

.venv/bin/uvicorn scripts.preview_methodology:app --host 127.0.0.1 --port 8017
cd web && API_INTERNAL_BASE=http://127.0.0.1:8017 npm run dev -- --port 3017
Open /methodology or /repo/demo/healthy, /repo/demo/partial, /repo/demo/critical.
"""
from fastapi import FastAPI, HTTPException

from repohealth.methodology.docgen import render_markdown
from repohealth.methodology.engine import load_methodology, score_snapshot
from repohealth.snapshot.models import Coverage, SecurityFinding, SourceStatus
from repohealth.views import view_from_score
from tests.scenarios.test_evidence_methodology import complete

app = FastAPI(title="Repo Health methodology preview — synthetic fixtures, read only")


@app.get("/api/v1/methodology")
def methodology():
    return {"methodology": load_methodology()}


@app.get("/api/v1/methodology.md")
def methodology_markdown():
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(render_markdown())


@app.get("/api/v1/repos/demo/{slug}")
def repo(slug: str):
    if slug not in {"healthy", "partial", "critical"}:
        raise HTTPException(404)
    snap = complete()
    snap.meta.org = "demo"
    snap.meta.slug = slug
    snap.meta.description = "Контрольный синтетический сценарий методики 2.1; не реальный репозиторий."
    if slug == "partial":
        for source in snap.coverage:
            if source not in {"files", "tree"}:
                snap.coverage[source] = Coverage(status=SourceStatus.UNAVAILABLE)
                setattr(snap, source, None)
    if slug == "critical":
        snap.security.findings.append(SecurityFinding(kind="sca", severity="critical", status="open"))
    return view_from_score(snap, score_snapshot(snap))
