"""FastAPI app: JSON API + Jinja report UI (web/templates).

JSON:  /health  /plugins  /testsets  POST /runs  /runs  /runs/{id}
       /runs/{id}/checks/{check}  /runs/{id}/cases/{case_id}  /releases  /releases/{id}
UI:    /ui/runs → /ui/runs/{id} → (click 1) /ui/runs/{id}/checks/{check}
                               → (click 2) /ui/runs/{id}/cases/{case_id}
       /ui/releases → /ui/releases/{id} → a component's /ui/runs/{id} (then ≤ 2 clicks)"""

import logging
import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine

from common import ssrf
from common.security import check_secrets, harden
from evalcore import auth, db, registry, release, report, runner, testsets
from evalcore.auth import Principal
from evalcore.models import TargetConfig

WEB_DIR = Path(os.environ.get("EVAL_WEB_DIR", Path(__file__).resolve().parents[1] / "web"))


Name = Annotated[str, Field(min_length=1, max_length=200)]


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plugin: Name
    set: Name  # NAME[@VERSION]
    target: str = Field(min_length=1, max_length=2000)
    # Required here (CLAUDE.md rule 7): a run started over the API must record which build of
    # the target it evaluated, or it cannot be reproduced or reused by a release.
    target_version: str = Field(min_length=1, max_length=200)
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    github_login: str = Field(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_ids: list[Name] = Field(min_length=1, max_length=500)
    decision: Literal["approve", "reject"]


class EditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: dict[str, Any] | None = None
    expected: dict[str, Any] | None = None
    tags: list[Annotated[str, Field(max_length=100)]] | None = Field(default=None, max_length=50)


class KeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9 _.:-]+$")
    role: Literal["viewer", "reviewer", "runner", "admin"]


CREDENTIAL_PARAM = re.compile(r"header|secret|passw|token|auth|api[_-]?key|^key$", re.I)


def check_target(url: str) -> None:
    """SSRF guard on a user-supplied target: the URL itself and any URL-valued query parameter
    (e.g. a traces_url) must pass the allowlist + public-address check (common/ssrf.py)."""
    ssrf.check_url(url)
    parts = urlsplit(url)
    if ssrf.is_prod() and (
        parts.fragment or parts.path not in {"", "/", "/v1", "/v1/", "/c/synthetic", "/c/real"}
    ):
        raise ssrf.TargetNotAllowed("Target path is outside the deployment policy")
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        if ssrf.is_prod() and name not in {
            "profile",
            "corpus",
            "model",
            "seed",
            "temperature",
            "max_tokens",
            "timeout_s",
            "min_interval_s",  # a bounded pause between calls (free-tier LLM quotas); no URL
        }:
            raise ssrf.TargetNotAllowed("Target query is outside the deployment policy")
        if CREDENTIAL_PARAM.search(name) and not name.lower().endswith("_env"):
            raise ssrf.TargetNotAllowed(
                f"query parameter {name!r} would carry a credential in the target URL, which is "
                "stored and audited: configure target credentials on the server instead"
            )
        if value.lower().startswith(("http://", "https://")):
            ssrf.check_url(value)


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
    if ssrf.is_prod():
        check_secrets(["EVAL_JWT_SECRET", "EVAL_BFF_SECRET", "DATABASE_URL", "SERVICE_KEY"])
        targets = [
            urlsplit(target.strip())
            for target in os.environ.get("EVAL_TARGET_ALLOWLIST", "").split(",")
            if target.strip()
        ]
        if len({target.hostname for target in targets}) != 6 or any(
            target.scheme != "https"
            or not target.hostname
            or "*" in target.hostname
            or target.port is not None
            or target.username is not None
            or target.path
            or target.query
            or target.fragment
            for target in targets
        ):
            raise RuntimeError("EVAL_TARGET_ALLOWLIST must list the six HTTPS target origins")
    else:
        sync_testsets(eng)
    app = FastAPI(title="evalcore")
    READ = auth.require(eng, "read")
    REVIEW = auth.require(eng, "review")
    RUN = auth.require(eng, "run")
    ADMIN = auth.require(eng, "admin")
    read = APIRouter(dependencies=[Depends(READ)])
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

    @read.get("/plugins")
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

    @read.get("/testsets")
    def list_testsets() -> list[dict]:
        return [r.model_dump(exclude={"body_json", "id"}) for r in db.list_testsets(eng)]

    @read.get("/testsets/catalog")
    def testset_catalog() -> list[dict]:
        """Every set on disk: its published versions (checksum, size) and its draft, if any.
        Read-only: reviewing and publishing need a reviewer identity (docs/SECURITY.md A01)."""
        out = []
        for name in testsets.names():
            versions = []
            for v in testsets.published_versions(name):
                try:
                    ts = testsets.load_published(name, v)
                except testsets.TestSetError as exc:  # a tampered file: shown, not hidden
                    versions.append(
                        {
                            "version": v,
                            "checksum": None,
                            "published_at": None,
                            "cases": None,
                            "plugin": None,
                            "error": str(exc),
                        }
                    )
                    continue
                versions.append(
                    {
                        "version": v,
                        "checksum": ts.checksum,
                        "published_at": ts.published_at,
                        "cases": len(ts.cases),
                        "plugin": ts.plugin,
                        "error": None,
                    }
                )
            draft = None
            if testsets.has_draft(name):
                view = testsets.draft_view(name)
                draft = {k: view[k] for k in ("counts", "publish_blocker", "parent_version")}
            out.append({"name": name, "versions": versions[::-1], "draft": draft})
        return out

    @read.get("/testsets/{name:path}/draft")
    def testset_draft(name: str) -> dict:
        try:
            if testsets.has_draft(name):
                return testsets.draft_view(name)
        except testsets.TestSetError:
            pass  # invalid or out-of-root name: same answer as "no draft" (no path oracle)
        raise HTTPException(404, "no such draft")

    @app.post("/runs", status_code=201)
    def create_run(req: RunRequest, request: Request, who: Principal = Depends(RUN)) -> dict:
        ip = auth.client_ip(request)
        try:
            check_target(req.target)
        except ssrf.TargetNotAllowed as exc:
            auth.audit(
                eng,
                who,
                "run.create",
                req.target,
                outcome="denied",
                ip=ip,
                detail={"reason": str(exc)},
            )
            raise HTTPException(400, f"target not allowed: {exc}") from exc
        target = TargetConfig(url=req.target, version=req.target_version)
        try:
            out = runner.execute(
                eng, plugin=req.plugin, set_ref=req.set, target=target, seed=req.seed
            )
        except runner.ConfigError as exc:
            raise HTTPException(400, str(exc)) from exc
        auth.audit(
            eng,
            who,
            "run.create",
            out.run.id,
            ip=ip,
            detail={"plugin": req.plugin, "set": req.set, "certified": out.run.certified},
        )
        return report.build(out.run, out.results)

    @read.get("/runs")
    def runs() -> list[dict]:
        return [
            r.model_dump(mode="json", exclude={"decision_json", "metrics_json"})
            for r in report.list_runs(eng)
        ]

    @read.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        return _report(run_id)

    @read.get("/runs/{run_id}/checks/{name}")
    def get_check(run_id: str, name: str) -> dict:
        view = report.check_view(eng, *_loaded(run_id), name)
        if view is None:
            raise HTTPException(404, f"check {name} not in run {run_id}")
        return view

    @read.get("/runs/{run_id}/cases/{case_id}")
    def get_case(run_id: str, case_id: str) -> dict:
        return _case(run_id, case_id)

    # ------------------------------------------------------------------ UI
    def _release(release_id: str) -> dict[str, Any]:
        rec = release.load_release(eng, release_id)
        if rec is None:
            raise HTTPException(404, f"release {release_id} not found")
        return release.release_dict(rec)

    @app.post("/releases", status_code=201)
    def create_release(
        manifest: release.Manifest, request: Request, who: Principal = Depends(RUN)
    ) -> dict:
        if len(manifest.components) > 12 or any(c.thresholds for c in manifest.components):
            raise HTTPException(400, "Use bundled thresholds and up to 12 components")
        try:
            for component in manifest.components:
                check_target(component.target)
        except (ssrf.TargetNotAllowed, ValueError) as exc:
            raise HTTPException(400, "A component target is outside the deployment policy") from exc
        rec = release.run_release(eng, manifest, force=True)
        auth.audit(
            eng,
            who,
            "release.create",
            rec.id,
            ip=auth.client_ip(request),
            detail={"name": rec.name, "certified": rec.certified},
        )
        return release.release_dict(rec)

    @read.get("/releases")
    def releases() -> list[dict]:
        return [release.release_view(eng, r) for r in release.list_releases(eng)]

    @read.get("/releases/{release_id}")
    def get_release(release_id: str) -> dict:
        rec = release.load_release(eng, release_id)
        if rec is None:
            raise HTTPException(404, f"release {release_id} not found")
        return release.release_view(eng, rec)

    @read.get("/ui/releases", response_class=HTMLResponse)
    def ui_releases(request: Request):
        rels = [release.release_dict(r) for r in release.list_releases(eng)]
        return templates.TemplateResponse(request, "releases.html", {"releases": rels})

    @read.get("/ui/releases/{release_id}", response_class=HTMLResponse)
    def ui_release(request: Request, release_id: str):
        return templates.TemplateResponse(request, "release.html", {"rel": _release(release_id)})

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/ui/runs")

    @read.get("/ui/runs", response_class=HTMLResponse)
    def ui_runs(request: Request):
        return templates.TemplateResponse(request, "runs.html", {"runs": report.list_runs(eng)})

    @read.get("/ui/runs/{run_id}", response_class=HTMLResponse)
    def ui_run(request: Request, run_id: str):
        return templates.TemplateResponse(request, "run.html", {"r": _report(run_id)})

    @read.get("/ui/runs/{run_id}/checks/{name}", response_class=HTMLResponse)
    def ui_check(request: Request, run_id: str, name: str):
        rep, chk = _check(run_id, name)
        return templates.TemplateResponse(request, "check.html", {"r": rep, "c": chk})

    @read.get("/ui/runs/{run_id}/cases/{case_id}", response_class=HTMLResponse)
    def ui_case(request: Request, run_id: str, case_id: str):
        return templates.TemplateResponse(request, "case.html", {"d": _case(run_id, case_id)})

    # ------------------------------------------------------------------ auth
    @app.post("/auth/token")
    def token(req: TokenRequest, request: Request, x_bff_secret: str | None = Header(default=None)):
        """Called by the frontend's backend after GitHub sign-in (never by browsers)."""
        auth.verify_bff(x_bff_secret)
        tok, roles = auth.issue_token(req.github_login)
        who = Principal(f"github:{req.github_login.lower()}", "user", roles)
        auth.audit(
            eng,
            who,
            "auth.signin",
            who.subject,
            ip=auth.client_ip(request),
            detail={"roles": sorted(roles)},
        )
        return {
            "access_token": tok,
            "token_type": "bearer",
            "expires_in": auth.TOKEN_TTL_S,
            "roles": sorted(roles),
        }

    @app.get("/auth/me")
    def me(who: Principal = Depends(READ)) -> dict:
        return {"subject": who.subject, "kind": who.kind, "roles": sorted(who.roles)}

    @app.post("/auth/keys", status_code=201)
    def create_key(req: KeyRequest, request: Request, who: Principal = Depends(ADMIN)) -> dict:
        key, rec = auth.create_key(eng, name=req.name, role=req.role, created_by=who.subject)
        auth.audit(
            eng,
            who,
            "key.create",
            rec.id,
            ip=auth.client_ip(request),
            detail={"name": rec.name, "role": rec.role},
        )
        return {
            "id": rec.id,
            "name": rec.name,
            "role": rec.role,
            "key": key,
            "note": "shown once; store it as a secret",
        }

    @app.get("/auth/keys")
    def keys(who: Principal = Depends(ADMIN)) -> list[dict]:
        return auth.list_keys(eng)

    @app.delete("/auth/keys/{key_id}", status_code=204)
    def revoke(key_id: str, request: Request, who: Principal = Depends(ADMIN)) -> None:
        if not auth.revoke_key(eng, key_id):
            raise HTTPException(404, "no such active key")
        auth.audit(eng, who, "key.revoke", key_id, ip=auth.client_ip(request))

    @app.get("/audit")
    def audit_log(limit: int = 200, who: Principal = Depends(ADMIN)) -> list[dict]:
        return auth.list_audit(eng, max(1, min(limit, 1000)))

    # ------------------------------------------------------------------ review (reviewer role)
    def _write(action: str, name: str, request: Request, who: Principal, fn, detail=None):
        try:
            out = fn()
        except testsets.TestSetError as exc:
            auth.audit(
                eng,
                who,
                action,
                name,
                outcome="refused",
                ip=auth.client_ip(request),
                detail={"reason": str(exc)[:300], **(detail or {})},
            )
            raise HTTPException(409, str(exc)) from exc
        auth.audit(eng, who, action, name, ip=auth.client_ip(request), detail=detail)
        return out

    @app.post("/testsets/{name:path}/review")
    def review_cases(
        name: str, req: ReviewRequest, request: Request, who: Principal = Depends(REVIEW)
    ) -> dict:
        if req.decision == "approve":  # reviewed_by is the authenticated identity, never the body

            def fn():
                return testsets.review(name, req.case_ids, by=who.subject)
        else:

            def fn():
                return testsets.reject(name, req.case_ids)

        _write(f"review.{req.decision}", name, request, who, fn, {"case_ids": req.case_ids})
        return testsets.draft_view(name)

    @app.post("/testsets/{name:path}/cases/{case_id}")
    def edit(
        name: str,
        case_id: str,
        req: EditRequest,
        request: Request,
        who: Principal = Depends(REVIEW),
    ) -> dict:
        changes = req.model_dump(exclude_none=True)
        _write(
            "case.edit",
            f"{name}/{case_id}",
            request,
            who,
            lambda: testsets.edit_case(name, case_id, changes),
            {"fields": sorted(changes)},
        )
        return testsets.draft_view(name)

    @app.post("/testsets/{name:path}/fork", status_code=201)
    def fork(name: str, request: Request, who: Principal = Depends(REVIEW)) -> dict:
        _write("testset.fork", name, request, who, lambda: testsets.fork(name))
        return testsets.draft_view(name)

    @app.post("/testsets/{name:path}/publish", status_code=201)
    def publish(name: str, request: Request, who: Principal = Depends(REVIEW)) -> dict:
        ts = _write("testset.publish", name, request, who, lambda: testsets.publish(name))
        db.save_testset(eng, ts)
        auth.audit(
            eng,
            who,
            "testset.published",
            f"{ts.name}@v{ts.version}",
            ip=auth.client_ip(request),
            detail={"checksum": ts.checksum},
        )
        return {"name": ts.name, "version": ts.version, "checksum": ts.checksum}

    app.include_router(read)
    for name, factory in registry.extensions():  # read-only, behind the same read permission
        router = factory(eng)
        registry.check_read_only(name, router)
        app.include_router(router, dependencies=[Depends(READ)])
    harden(
        app,
        service="evalcore",
        llm_paths={"/runs", "/releases"},
        required_secrets=["EVAL_JWT_SECRET", "EVAL_BFF_SECRET", "DATABASE_URL", "SERVICE_KEY"],
        require_service_key=False,
    )
    # ------------------------------------------------------------------ docs behind auth (prod)
    if ssrf.is_prod():  # harden() removed the public /docs and /openapi.json; re-add it signed-in
        SIGNED_IN = auth.require(eng, "read", allow_anonymous=False)

        @app.get("/docs", include_in_schema=False)
        @app.get("/openapi.json", include_in_schema=False)
        def openapi(who: Principal = Depends(SIGNED_IN)) -> dict:
            return app.openapi()

    return app
