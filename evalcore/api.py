"""FastAPI app: JSON API + Jinja report UI (web/templates).

JSON:  /health  /plugins  /testsets  POST /runs  /runs  /runs/{id}
       /runs/{id}/checks/{check}  /runs/{id}/cases/{case_id}  /releases  /releases/{id}
UI:    /ui/runs → /ui/runs/{id} → (click 1) /ui/runs/{id}/checks/{check}
                               → (click 2) /ui/runs/{id}/cases/{case_id}
       /ui/releases → /ui/releases/{id} → a component's /ui/runs/{id} (then ≤ 2 clicks)"""

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy import Engine

from evalcore import db, registry, release, report, runner, security, testsets
from evalcore.models import TargetConfig

WEB_DIR = Path(os.environ.get("EVAL_WEB_DIR", Path(__file__).resolve().parents[1] / "web"))


class RunRequest(BaseModel):
    plugin: str
    set: str  # NAME[@VERSION]
    target: str
    target_version: str | None = None
    seed: int | None = None


def sync_testsets(engine: Engine, root: Path | None = None) -> int:
    """Mirror every published v<N>.json into the DB (no-op for ones already there)."""
    n = 0
    for name in testsets.names(root):
        for v in testsets.published_versions(name, root):
            try:
                db.save_testset(engine, testsets.load_published(name, v, root))
                n += 1
            except (testsets.TestSetError, db.ChecksumConflict) as exc:
                # Loud but not fatal: runs against this set are refused by runner.execute.
                logging.getLogger("evalcore").error("test set %s@v%s not synced: %s", name, v, exc)
    return n


def create_app(engine: Engine | None = None) -> FastAPI:
    eng = engine or db.get_engine()
    if not security.production():
        sync_testsets(eng)
    app = FastAPI(title="evalcore")
    security.configure(app)
    templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))

    def _loaded(run_id: str):
        loaded = report.load(eng, run_id)
        if loaded is None:
            raise HTTPException(404, f"run {run_id} not found")
        return loaded

    def _report(run_id: str) -> dict[str, Any]:
        return report.build(*_loaded(run_id))

    def _check(run_id: str, name: str) -> tuple[dict, dict]:
        rep = _report(run_id)
        chk = report.check_detail(rep, name)
        if chk is None:
            raise HTTPException(404, f"check {name} not in run {run_id}")
        return rep, chk

    def _case(run_id: str, case_id: str) -> dict:
        run, results = _loaded(run_id)
        detail = report.case_detail(eng, run, results, case_id)
        if detail is None:
            raise HTTPException(404, f"case {case_id} not in run {run_id}")
        return detail

    # ------------------------------------------------------------------ JSON
    @app.get("/health")
    def health() -> dict:
        sha = os.getenv("RENDER_GIT_COMMIT")
        return {"ok": True, "git_sha": sha} if sha else {"ok": True}

    @app.get("/plugins")
    def plugins() -> list[dict]:
        return [
            {
                "name": name,
                "version": p.version,
                "connector": p.connector.name,
                "checks": [{"name": c.name, "level": c.level} for c in p.checks],
            }
            for name, p in sorted(registry.discover().items())
        ]

    @app.get("/testsets")
    def list_testsets() -> list[dict]:
        return [r.model_dump(exclude={"body_json", "id"}) for r in db.list_testsets(eng)]

    @app.post("/runs", status_code=201)
    def create_run(req: RunRequest) -> dict:
        target = TargetConfig(url=req.target, version=req.target_version)
        try:
            out = runner.execute(
                eng, plugin=req.plugin, set_ref=req.set, target=target, seed=req.seed
            )
        except runner.ConfigError as exc:
            raise HTTPException(400, str(exc)) from exc
        if security.production():
            db.audit(eng, "runner", "run", out.run.id)
        return report.build(out.run, out.results)

    @app.get("/runs")
    def runs() -> list[dict]:
        return [
            r.model_dump(mode="json", exclude={"decision_json", "metrics_json"})
            for r in report.list_runs(eng)
        ]

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        return _report(run_id)

    @app.get("/runs/{run_id}/checks/{name}")
    def get_check(run_id: str, name: str) -> dict:
        return _check(run_id, name)[1]

    @app.get("/runs/{run_id}/cases/{case_id}")
    def get_case(run_id: str, case_id: str) -> dict:
        return _case(run_id, case_id)

    # ------------------------------------------------------------------ UI
    def _release(release_id: str) -> dict[str, Any]:
        rec = release.load_release(eng, release_id)
        if rec is None:
            raise HTTPException(404, f"release {release_id} not found")
        return release.release_dict(rec)

    @app.post("/releases", status_code=201)
    def create_release(manifest: release.Manifest) -> dict:
        if not security.production():
            raise HTTPException(404, "Remote certification is disabled")
        if len(manifest.components) > 12 or any(c.thresholds for c in manifest.components):
            raise HTTPException(400, "Use bundled thresholds and up to 12 components")
        try:
            for c in manifest.components:
                security.authorize_target(TargetConfig(url=c.target, version=c.target_version))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        rec = release.run_release(eng, manifest, force=True)
        db.audit(eng, "runner", "release", rec.id)
        return release.release_dict(rec)

    @app.get("/releases")
    def releases() -> list[dict]:
        return [release.release_dict(r) for r in release.list_releases(eng)]

    @app.get("/releases/{release_id}")
    def get_release(release_id: str) -> dict:
        return _release(release_id)

    @app.get("/ui/releases", response_class=HTMLResponse)
    def ui_releases(request: Request):
        rels = [release.release_dict(r) for r in release.list_releases(eng)]
        return templates.TemplateResponse(request, "releases.html", {"releases": rels})

    @app.get("/ui/releases/{release_id}", response_class=HTMLResponse)
    def ui_release(request: Request, release_id: str):
        return templates.TemplateResponse(request, "release.html", {"rel": _release(release_id)})

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/ui/runs")

    @app.get("/ui/runs", response_class=HTMLResponse)
    def ui_runs(request: Request):
        return templates.TemplateResponse(request, "runs.html", {"runs": report.list_runs(eng)})

    @app.get("/ui/runs/{run_id}", response_class=HTMLResponse)
    def ui_run(request: Request, run_id: str):
        return templates.TemplateResponse(request, "run.html", {"r": _report(run_id)})

    @app.get("/ui/runs/{run_id}/checks/{name}", response_class=HTMLResponse)
    def ui_check(request: Request, run_id: str, name: str):
        rep, chk = _check(run_id, name)
        return templates.TemplateResponse(request, "check.html", {"r": rep, "c": chk})

    @app.get("/ui/runs/{run_id}/cases/{case_id}", response_class=HTMLResponse)
    def ui_case(request: Request, run_id: str, case_id: str):
        return templates.TemplateResponse(request, "case.html", {"d": _case(run_id, case_id)})

    return app
