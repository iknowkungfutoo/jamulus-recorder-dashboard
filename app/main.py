from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app import auth, jsonrpc, notify, recordings
from app.config import Config, load_config
from app.logging_config import setup_logging

logger = logging.getLogger(__name__)

setup_logging()
config: Config = load_config()
notify.configure(config.smtp)
auth.ensure_auth_state()

app = FastAPI()
app.add_middleware(
    SessionMiddleware,
    secret_key=config.app.session_secret,
    same_site="strict",
    https_only=True,
    max_age=config.app.session_absolute_hours * 3600,
)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


def require_login(request: Request) -> None:
    session = request.session
    if not session.get("logged_in"):
        raise HTTPException(status_code=303, headers={"Location": "/login"})

    now = datetime.now(timezone.utc)
    last_seen = datetime.fromisoformat(session["last_seen"])
    if now - last_seen > timedelta(minutes=config.app.session_idle_minutes):
        session.clear()
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    session["last_seen"] = now.isoformat()


def require_csrf(request: Request, csrf_token: str = Form(...)) -> None:
    if csrf_token != request.session.get("csrf_token"):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@app.get("/login", response_class=HTMLResponse)
async def login_form(request: Request):
    if request.session.get("logged_in"):
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/login", response_class=HTMLResponse)
async def login_submit(request: Request, password: str = Form(...)):
    result = auth.attempt_login(password, config.lockout, client_ip(request))

    if result == auth.LoginResult.OK:
        request.session.clear()
        request.session["logged_in"] = True
        request.session["last_seen"] = datetime.now(timezone.utc).isoformat()
        request.session["csrf_token"] = secrets.token_urlsafe(32)
        return RedirectResponse("/", status_code=303)

    messages = {
        auth.LoginResult.WRONG_PASSWORD: "Incorrect password.",
        auth.LoginResult.LOCKED_SOFT: (
            f"Too many failed attempts. Locked for {config.lockout.soft_lock_minutes} minutes."
        ),
        auth.LoginResult.LOCKED_HARD: "Account permanently locked. Contact the administrator.",
        auth.LoginResult.MUST_CHANGE_PASSWORD: (
            "No password has been set yet. Run `python -m app.admin reset-password` over SSH."
        ),
    }
    return templates.TemplateResponse(
        request,
        "login.html",
        {"error": messages.get(result, "Login failed.")},
        status_code=401,
    )


@app.post("/logout")
async def logout(request: Request, _: None = Depends(require_login)):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, _: None = Depends(require_login)):
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "instances": config.instances,
            "csrf_token": request.session.get("csrf_token"),
        },
    )


def _disk_warning(free_bytes: int, total_bytes: int) -> bool:
    free_gb = free_bytes / (1024**3)
    free_percent = (free_bytes / total_bytes * 100) if total_bytes else 0
    return (
        free_gb < config.disk_space.warning_threshold_gb
        or free_percent < config.disk_space.warning_threshold_percent
    )


@app.get("/api/status")
async def api_status(request: Request, _: None = Depends(require_login)):
    statuses: dict = {}
    for instance in config.instances:
        entry: dict = {}
        try:
            client = jsonrpc.JamulusRpcClient(
                instance.jsonrpc_host, instance.jsonrpc_port, instance.jsonrpc_secret
            )
            entry["recorder"] = client.get_recorder_status()
        except Exception as exc:
            logger.warning("Failed to fetch recorder status for %s: %s", instance.name, exc)
            entry["recorder"] = {"error": str(exc)}

        try:
            free, total = recordings.disk_usage(instance.recording_dir)
            entry["disk"] = {
                "free_bytes": free,
                "total_bytes": total,
                "warning": _disk_warning(free, total),
            }
        except OSError as exc:
            logger.warning("Failed to read disk usage for %s: %s", instance.name, exc)
            entry["disk"] = {"error": str(exc)}

        statuses[instance.name] = entry
    return statuses


@app.post("/instances/{instance_name}/start")
async def start_recording(
    instance_name: str, _: None = Depends(require_login), __: None = Depends(require_csrf)
):
    instance = config.instance(instance_name)
    client = jsonrpc.JamulusRpcClient(instance.jsonrpc_host, instance.jsonrpc_port, instance.jsonrpc_secret)
    client.set_recording_directory(instance.recording_dir)
    client.start_recording()
    return RedirectResponse("/", status_code=303)


@app.post("/instances/{instance_name}/stop")
async def stop_recording(
    instance_name: str, _: None = Depends(require_login), __: None = Depends(require_csrf)
):
    instance = config.instance(instance_name)
    client = jsonrpc.JamulusRpcClient(instance.jsonrpc_host, instance.jsonrpc_port, instance.jsonrpc_secret)
    client.stop_recording()
    return RedirectResponse("/", status_code=303)


@app.post("/instances/{instance_name}/restart")
async def restart_recording(
    instance_name: str, _: None = Depends(require_login), __: None = Depends(require_csrf)
):
    instance = config.instance(instance_name)
    client = jsonrpc.JamulusRpcClient(instance.jsonrpc_host, instance.jsonrpc_port, instance.jsonrpc_secret)
    client.restart_recording()
    return RedirectResponse("/", status_code=303)


@app.get("/instances/{instance_name}/sessions", response_class=HTMLResponse)
async def sessions_list(instance_name: str, request: Request, _: None = Depends(require_login)):
    instance = config.instance(instance_name)
    sessions = recordings.list_sessions(instance.recording_dir)
    return templates.TemplateResponse(
        request,
        "sessions.html",
        {
            "instance": instance,
            "sessions": sessions,
            "csrf_token": request.session.get("csrf_token"),
        },
    )


@app.get("/instances/{instance_name}/sessions/{session_name}", response_class=HTMLResponse)
async def session_detail(
    instance_name: str, session_name: str, request: Request, _: None = Depends(require_login)
):
    instance = config.instance(instance_name)
    session = recordings.get_session(instance.recording_dir, session_name)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return templates.TemplateResponse(
        request,
        "session_detail.html",
        {
            "instance": instance,
            "session": session,
            "csrf_token": request.session.get("csrf_token"),
        },
    )


@app.get("/instances/{instance_name}/sessions/{session_name}/download/{file_name}")
async def download_file(
    instance_name: str, session_name: str, file_name: str, _: None = Depends(require_login)
):
    instance = config.instance(instance_name)
    try:
        path = recordings.resolve_within(Path(instance.recording_dir), f"{session_name}/{file_name}")
    except recordings.PathTraversalError:
        raise HTTPException(status_code=400, detail="Invalid path")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    def iter_file():
        with path.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                yield chunk

    return StreamingResponse(
        iter_file(),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
    )


@app.get("/instances/{instance_name}/sessions/{session_name}/download-zip")
async def download_zip(instance_name: str, session_name: str, _: None = Depends(require_login)):
    instance = config.instance(instance_name)
    session = recordings.get_session(instance.recording_dir, session_name)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    return StreamingResponse(
        recordings.stream_session_zip(instance.recording_dir, session_name),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{session_name}.zip"'},
    )


@app.post("/instances/{instance_name}/sessions/{session_name}/delete")
async def delete_session_route(
    instance_name: str,
    session_name: str,
    _: None = Depends(require_login),
    __: None = Depends(require_csrf),
):
    instance = config.instance(instance_name)
    recordings.delete_session(instance.recording_dir, session_name)
    return RedirectResponse(f"/instances/{instance_name}/sessions", status_code=303)


@app.post("/instances/{instance_name}/sessions/{session_name}/files/{file_name}/delete")
async def delete_file_route(
    instance_name: str,
    session_name: str,
    file_name: str,
    _: None = Depends(require_login),
    __: None = Depends(require_csrf),
):
    instance = config.instance(instance_name)
    recordings.delete_file(instance.recording_dir, session_name, file_name)
    return RedirectResponse(f"/instances/{instance_name}/sessions/{session_name}", status_code=303)
