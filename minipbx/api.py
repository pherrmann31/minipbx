from __future__ import annotations

import re
from ipaddress import IPv4Address
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, StringConstraints, field_validator

from . import github_update
from .home_assistant import channels_by_extension, detailed_snapshot, snapshot
from .models import Config, Extension, Model
from .provision import Provisioning
from .store import ApplyError, Conflict, SESSION_TTL

COOKIE = "minipbx_session"
MAX_BODY = 64 * 1024**2


class Login(Model):
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


NewPassword = Annotated[str, StringConstraints(min_length=14, max_length=128)]


class Setup(Model):
    code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{32}$")]
    password: NewPassword


class PasswordChange(Login):
    new_password: NewPassword


class HomeAssistantSettings(Model):
    client_ip: IPv4Address

    @field_validator("client_ip", mode="before")
    @classmethod
    def usable_address(cls, value):
        if isinstance(value, str):
            address = IPv4Address(value)
            if not (address.is_unspecified or address.is_multicast or address.is_loopback
                    or int(address) == 0xFFFFFFFF):
                return address
        raise ValueError("Gib die lokale IPv4-Adresse von Home Assistant ein.")


class UpdateRequest(Model):
    version: Annotated[str, StringConstraints(max_length=21)]


class CallAccessSettings(HomeAssistantSettings):
    source: Extension


class IntegrationCall(Model):
    target: Extension
    request_id: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{16,64}$")]


class Change(Model):
    revision: int = Field(ge=1)
    config: Config


class Restore(Change):
    format: Literal["minipbx-config-v1"]


class Boundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        path = scope["path"]
        api = path.startswith("/api/")
        mutation = scope["method"] not in ("GET", "HEAD", "OPTIONS")
        if api and mutation and headers.get(b"x-minipbx") != b"1":
            return await JSONResponse({"detail": "Anfrage abgelehnt."}, 403)(scope, receive, send)
        if api and mutation:
            size = 0
            chunks = []
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > (MAX_BODY if path in ("/api/config", "/api/restore") else 4096):
                    return await JSONResponse({"detail": "Datei oder Anfrage ist zu groß."}, 413)(
                        scope, receive, send)
                chunks.append(chunk)
                if not message.get("more_body"):
                    break

            async def buffered():
                if chunks:
                    body = b"".join(chunks)
                    chunks.clear()
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()
        else:
            buffered = receive

        async def secured(message):
            if message["type"] == "http.response.start":
                extra = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy",
                     b"default-src 'self'; frame-ancestors 'none'; form-action 'self'; "
                     b"object-src 'none'; base-uri 'none'; media-src 'self' blob: data:"),
                ]
                if api or path == "/":
                    extra.append((b"cache-control", b"no-store"))
                message["headers"].extend(extra)
            await send(message)

        await self.app(scope, buffered, secured)


def create_app(service, web: Path):
    app = FastAPI(title="MiniPBX", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Boundary)
    store = service.store
    provisioning = Provisioning.from_env()

    def require_admin(request: Request):
        token = request.cookies.get(COOKIE, "")
        if not store.authenticated(token):
            raise HTTPException(401, "Bitte anmelden.")
        return token

    def bearer(request):
        if request.url.scheme != "https":
            raise HTTPException(404, "Schnittstelle nicht verfügbar.")
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        host = request.client.host if request.client else ""
        return host, token if scheme.lower() == "bearer" else ""

    def integration_denied():
        return HTTPException(401, "Zugriff abgelehnt.", headers={"WWW-Authenticate": "Bearer"})

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        messages = []
        for error in exc.errors()[:8]:
            field = ".".join(str(item) for item in error["loc"] if item != "body")
            message = error["msg"] if error["type"] == "value_error" else "Ungültiger Wert"
            message = message.removeprefix("Value error, ")
            messages.append(f"{field} – {message}" if field else message)
        return JSONResponse({"detail": " · ".join(messages)}, status_code=422)

    @app.get("/api/health")
    def health():
        if not service.consistent:
            raise HTTPException(503, "Konfiguration nicht konsistent.")
        try:
            service.engine.cli("core show version")
        except Exception:
            raise HTTPException(503, "Asterisk ist nicht erreichbar.") from None
        return {"ok": True}

    @app.get("/api/setup")
    def setup_status():
        return {"required": store.setup_required()}

    @app.post("/api/setup")
    def setup(payload: Setup):
        status = store.complete_setup(payload.code, payload.password)
        if status == 409:
            raise HTTPException(409, "MiniPBX ist bereits eingerichtet.")
        if status == 403:
            raise HTTPException(403, "Einrichtungscode ungültig.")
        return {"ok": True}

    @app.post("/api/password", dependencies=[Depends(require_admin)])
    def change_password(payload: PasswordChange, response: Response):
        if not store.change_admin(payload.password, payload.new_password):
            raise HTTPException(400, "Das bisherige Admin-Passwort ist falsch.")
        response.delete_cookie(COOKIE, path="/api")
        return {"ok": True}

    @app.post("/api/login")
    def login(payload: Login, request: Request, response: Response):
        token, code = store.login(payload.password, request.client.host if request.client else "local")
        if not token:
            detail = "Zu viele Versuche. Bitte fünf Minuten warten." if code == 429 else "Anmeldung fehlgeschlagen."
            raise HTTPException(code, detail)
        response.set_cookie(COOKIE, token, max_age=SESSION_TTL, path="/api", httponly=True,
                            secure=request.url.scheme == "https", samesite="strict")
        return {"ok": True}

    @app.post("/api/logout")
    def logout(response: Response, token: str = Depends(require_admin)):
        store.logout(token)
        response.delete_cookie(COOKIE, path="/api")
        return {"ok": True}

    @app.get("/api/config", dependencies=[Depends(require_admin)])
    def config():
        revision, current = service.current()
        return {"revision": revision, "config": current.model_dump()}

    def apply(change):
        try:
            revision = service.apply(change.revision, change.config)
        except Conflict:
            raise HTTPException(409, "Die Konfiguration wurde geändert. Bitte neu laden.") from None
        except ApplyError as exc:
            raise HTTPException(503, str(exc)) from None
        return {"revision": revision, "config": change.config.model_dump()}

    @app.put("/api/config", dependencies=[Depends(require_admin)])
    def update(change: Change):
        return apply(change)

    @app.get("/api/backup", dependencies=[Depends(require_admin)])
    def backup():
        revision, current = service.current()
        return JSONResponse({"format": "minipbx-config-v1", "revision": revision,
                             "config": current.model_dump()},
                            headers={"Content-Disposition": 'attachment; filename="minipbx-backup.json"'})

    @app.post("/api/restore", dependencies=[Depends(require_admin)])
    def restore(change: Restore):
        return apply(change)

    @app.get("/api/status", dependencies=[Depends(require_admin)])
    def status():
        with service.lock:
            try:
                return {**service.engine.status(), "consistent": service.consistent}
            except Exception:
                raise HTTPException(503, "Asterisk ist nicht erreichbar.") from None

    def integration_status(request, describe):
        if not store.home_assistant_authenticated(*bearer(request)):
            raise integration_denied()
        with service.lock:
            if not service.consistent:
                raise HTTPException(503, "Anlage meldet einen Konfigurationsfehler.")
            try:
                return describe(store.config()[1], service.engine.status())
            except Exception:
                raise HTTPException(503, "Asterisk-Status ist nicht verfügbar.") from None

    @app.get("/api/integrations/home-assistant")
    def home_assistant(request: Request):
        return integration_status(request, snapshot)

    @app.get("/api/integrations/home-assistant/details")
    def home_assistant_details(request: Request):
        return integration_status(request, detailed_snapshot)

    @app.get("/api/integrations/home-assistant/call-settings", dependencies=[Depends(require_admin)])
    def integration_call_settings(request: Request):
        return {"access": store.call_access(), "https": request.url.scheme == "https"}

    @app.post("/api/integrations/home-assistant/call-settings", dependencies=[Depends(require_admin)])
    def issue_integration_call_key(payload: CallAccessSettings, request: Request):
        if request.url.scheme != "https":
            raise HTTPException(403, "Öffne MiniPBX über HTTPS, um einen Anrufschlüssel zu erstellen.")
        with service.lock:
            if not any(phone.number == payload.source for phone in store.config()[1].phones):
                raise HTTPException(422, "Wähle eine eingerichtete Nebenstelle.")
            return {"token": store.issue_call_token(str(payload.client_ip), payload.source)}

    @app.delete("/api/integrations/home-assistant/call-settings", dependencies=[Depends(require_admin)])
    def revoke_integration_call_key():
        with service.lock:
            store.revoke_call_token()
        return {"ok": True}

    @app.post("/api/integrations/home-assistant/calls", status_code=202)
    def integration_call(payload: IntegrationCall, request: Request):
        host, token = bearer(request)
        target = payload.target
        identifier = payload.request_id
        with service.lock:
            source = store.call_source(host, token)
            if source is None:
                raise integration_denied()
            try:
                previous = store.call_request(identifier, source, target)
            except Conflict:
                raise HTTPException(409, "Die Anfragenummer wurde für einen anderen Anruf verwendet.") from None
            if previous:
                return {"request_id": identifier, "status": previous, "duplicate": True}
            phones = {phone.number for phone in store.config()[1].phones}
            if target == source or target not in phones:
                raise HTTPException(422, "Wähle eine andere, eingerichtete interne Nebenstelle.")
            if not service.consistent or source not in phones:
                raise HTTPException(503, "Der Anrufstart ist derzeit nicht verfügbar.")
            try:
                contacts = set(re.findall(r"^\s*Contact:\s+(\d+)/", service.engine.cli("pjsip show contacts"), re.M))
                channels = channels_by_extension(service.engine.cli("core show channels concise"))
            except Exception:
                raise HTTPException(503, "Asterisk-Status ist nicht verfügbar.") from None
            if not {source, target} <= contacts or channels[source] or channels[target]:
                raise HTTPException(409, "Eine Nebenstelle ist nicht angemeldet oder bereits im Gespräch.")
            if not store.record_call_request(identifier, source, target):
                raise HTTPException(429, "Bitte warte zwischen Anrufstarts 30 Sekunden.",
                                    headers={"Retry-After": "30"})
            try:
                service.engine.cli(f"channel originate PJSIP/{source} extension {target}@local-dial")
            except Exception:
                store.uncertain_call_request(identifier)
                return {"request_id": identifier, "status": "uncertain", "duplicate": False}
            return {"request_id": identifier, "status": "submitted", "duplicate": False}

    @app.get("/api/integrations/home-assistant/settings", dependencies=[Depends(require_admin)])
    def home_assistant_settings(request: Request):
        return {"client_ip": store.home_assistant_client(), "https": request.url.scheme == "https"}

    @app.get("/api/updates", dependencies=[Depends(require_admin)])
    def updates(check: bool = False):
        current = github_update.installed()
        result = {"installed": current, "status": github_update.status(),
                  "enabled": github_update.SOCKET.is_socket()}
        if check:
            try:
                release = github_update.latest(current)
            except (OSError, ValueError, KeyError, TypeError):
                raise HTTPException(503, "GitHub-Releases sind gerade nicht abrufbar.") from None
            result["available"] = release["version"] if release else None
        return result

    @app.post("/api/updates", status_code=202, dependencies=[Depends(require_admin)])
    def start_update(payload: UpdateRequest):
        try:
            if github_update.version_key(payload.version) <= github_update.version_key(github_update.installed()):
                raise HTTPException(409, "Die Version ist bereits installiert oder älter.")
            started = github_update.request_update(payload.version)
        except ValueError:
            raise HTTPException(422, "Ungültige Versionsnummer.") from None
        except OSError:
            raise HTTPException(503, "Der lokale Update-Dienst ist nicht erreichbar.") from None
        if not started:
            raise HTTPException(409, "Es läuft bereits ein Update.")
        return {"ok": True}

    @app.post("/api/integrations/home-assistant/settings", dependencies=[Depends(require_admin)])
    def create_home_assistant_token(payload: HomeAssistantSettings, request: Request):
        if request.url.scheme != "https":
            raise HTTPException(403, "Öffne MiniPBX über HTTPS, um einen Zugriffsschlüssel zu erstellen.")
        return {"token": store.issue_home_assistant_token(str(payload.client_ip))}

    @app.delete("/api/integrations/home-assistant/settings", dependencies=[Depends(require_admin)])
    def delete_home_assistant_token():
        store.revoke_home_assistant_token()
        return {"ok": True}

    @app.get("/api/provisioning", dependencies=[Depends(require_admin)])
    def provisioning_settings():
        return {"base": provisioning.base, "https": provisioning.base.startswith("https://"),
                "allow_http": provisioning.allow_http}

    @app.get("/provision/{token}/{filename}", include_in_schema=False)
    def yealink(request: Request, token: str, filename: str):
        return provisioning.get(request, service.current()[1], token, filename)

    @app.get("/api/journal", dependencies=[Depends(require_admin)])
    def journal():
        return {"records": service.journal()}

    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def home():
        index = web / "index.html"
        if not index.is_file():
            raise HTTPException(503, "Die Weboberfläche wurde noch nicht gebaut.")
        return FileResponse(index)

    return app
