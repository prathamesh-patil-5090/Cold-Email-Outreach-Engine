"""JSON API for the Next.js ops console."""

from __future__ import annotations

import os
import secrets
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from outreach import __version__
from outreach.core.config import ConfigError
from outreach.web import ops


def _strip_private(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    if not plan:
        return plan
    cleaned = dict(plan)
    cleaned.pop("_plan", None)
    cleaned.pop("_state", None)
    cleaned.pop("_now", None)
    return cleaned


def _auth_required() -> bool:
    return bool(os.environ.get("UI_PASSWORD", "").strip())


def _check_auth(authorization: str | None) -> None:
    expected = os.environ.get("UI_PASSWORD", "").strip()
    if not expected:
        return
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = authorization.split(" ", 1)[1].strip()
    if not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


def _load():
    try:
        return ops.load_sheet()
    except ConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


class LoginBody(BaseModel):
    password: str = ""


class LeadUpdateBody(BaseModel):
    outreach_status: str = ""
    notes: str = ""


class ActionBody(BaseModel):
    force: bool = False
    confirm: bool = False
    once: bool = False
    ignore_window: bool = False
    retry_unconfirmed: bool = False
    max_sends: int | None = Field(default=None, ge=1)


def create_app() -> FastAPI:
    app = FastAPI(title="Outreach Engine API", version=__version__)
    origins = [
        origin.strip()
        for origin in os.environ.get(
            "UI_CORS_ORIGINS",
            "http://127.0.0.1:3000,http://localhost:3000",
        ).split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/auth/status")
    def auth_status(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        required = _auth_required()
        authed = True
        if required:
            try:
                _check_auth(authorization)
            except HTTPException:
                authed = False
        return {"required": required, "authed": authed, "version": __version__}

    @app.post("/api/auth/login")
    def login(body: LoginBody) -> dict[str, Any]:
        expected = os.environ.get("UI_PASSWORD", "").strip()
        if not expected:
            return {"ok": True, "token": "", "required": False}
        if not secrets.compare_digest(body.password, expected):
            raise HTTPException(status_code=401, detail="Wrong password")
        return {"ok": True, "token": expected, "required": True}

    @app.get("/api/dashboard")
    def dashboard(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _check_auth(authorization)
        try:
            settings, _repo, data = ops.load_sheet()
        except ConfigError as exc:
            return {
                "config_error": str(exc),
                "status": None,
                "plan": None,
                "ops": None,
            }
        status_payload = ops.status_view(data)
        plan = None
        if data.ready:
            plan = _strip_private(ops.build_plan(settings, data))
        return {
            "config_error": None,
            "status": status_payload,
            "plan": plan,
            "ops": ops.ops_snapshot(settings, data),
        }

    @app.get("/api/leads")
    def leads(
        q: str = Query(""),
        status: str = Query(""),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _check_auth(authorization)
        _settings, _repo, data = _load()
        if not data.ready:
            return {
                "ready": False,
                "message": ops.WAITING,
                "leads": [],
                "statuses": [],
                "total": 0,
                "shown": 0,
            }
        filtered = ops.filter_leads(data.leads, q=q, status=status)
        statuses = sorted({lead.status or "(blank)" for lead in data.leads})
        return {
            "ready": True,
            "message": None,
            "leads": [ops.lead_summary(lead) for lead in filtered],
            "statuses": statuses,
            "total": len(data.leads),
            "shown": len(filtered),
        }

    @app.get("/api/leads/{lead_id}")
    def lead_detail(lead_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _check_auth(authorization)
        _settings, _repo, data = _load()
        lead = ops.find_lead(data, lead_id)
        if lead is None:
            raise HTTPException(status_code=404, detail=f"Lead {lead_id} not found")
        return {"lead": ops.lead_detail(lead)}

    @app.patch("/api/leads/{lead_id}")
    def lead_update(
        lead_id: str,
        body: LeadUpdateBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _check_auth(authorization)
        _settings, repo, data = _load()
        lead = ops.find_lead(data, lead_id)
        if lead is None:
            raise HTTPException(status_code=404, detail=f"Lead {lead_id} not found")
        return ops.update_lead_fields(
            repo,
            lead,
            outreach_status=body.outreach_status,
            notes=body.notes,
        )

    @app.get("/api/plan")
    def plan(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _check_auth(authorization)
        settings, _repo, data = _load()
        if not data.ready:
            return {"ok": False, "error": ops.WAITING, "ready": False}
        return {"ready": True, **(_strip_private(ops.build_plan(settings, data)) or {})}

    @app.get("/api/ops")
    def ops_view(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _check_auth(authorization)
        settings, _repo, data = _load()
        return {"ops": ops.ops_snapshot(settings, data)}

    @app.post("/api/actions/{action}")
    def run_action(
        action: str,
        body: ActionBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _check_auth(authorization)
        settings, repo, data = _load()
        if action == "verify":
            result = ops.run_verify(settings, repo, data)
        elif action == "assemble":
            result = ops.run_assemble(settings, repo, data, force=body.force)
        elif action == "check":
            result = ops.run_check(settings, repo, data)
        elif action == "sync-db":
            result = ops.run_sync_db(settings, data)
        elif action == "send":
            result = ops.run_send(
                settings,
                repo,
                data,
                confirm=body.confirm,
                once=body.once,
                max_sends=body.max_sends,
                ignore_window=body.ignore_window,
                retry_unconfirmed=body.retry_unconfirmed,
            )
            result = _strip_private(result) or result
        else:
            raise HTTPException(status_code=404, detail="Unknown action")

        plan = None
        try:
            settings, _repo, data = ops.load_sheet(settings)
            if data.ready:
                plan = _strip_private(ops.build_plan(settings, data))
        except ConfigError:
            plan = None
        return {"result": result, "plan": plan}

    return app


app = create_app()
