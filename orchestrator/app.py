import asyncio
import hmac
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config
from .agent import Agent
from .mcp_client import connect, error_text, list_tools
from .store import Store
from .models import delete_key, get_key, migrate_keys, save_key
from typing import Literal

STATIC = Path(__file__).parent / "static"


def create_app(data_dir=None):
    token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(data_dir or config.DATA)
        app.state.agent = Agent(app.state.store)
        migrate_keys(app.state.store.path.parent, config.load())
        app.state.store.event(None, "app.started", {})
        # In-flight work is never replayed after restart.
        yield
        await app.state.agent.close()
        app.state.store.event(None, "app.stopped", {})
        app.state.store.close()

    app = FastAPI(title="AI Agent Orchestrator", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"])

    @app.middleware("http")
    async def local_guard(request: Request, call_next):
        from starlette.responses import JSONResponse
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Cizí origin není povolen"}, status_code=403)
        if request.url.path.startswith("/api/") and not hmac.compare_digest(request.headers.get("x-orchestrator-token", ""), token):
            return JSONResponse({"detail": "Obnovte stránku aplikace"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return (STATIC / "index.html").read_text().replace("__TOKEN__", token)

    @app.get("/api/settings")
    async def get_settings():
        return config.load().model_dump()

    @app.put("/api/settings")
    async def set_settings(settings: config.Settings):
        if app.state.agent.active():
            raise HTTPException(409, "Nastavení nelze měnit během běhu")
        config.save(settings)
        app.state.store.event(None, "settings.updated", settings.model_dump())
        return {"ok": True}

    class ModelSelection(BaseModel):
        model: str = Field(min_length=1, max_length=120, pattern=r"^\S(?:.*\S)?$")

    @app.put("/api/model")
    async def select_model(selection: ModelSelection):
        if app.state.agent.active():
            raise HTTPException(409, "Model nelze měnit během běhu. Vyčkejte na dokončení nebo běh zastavte.")
        settings = config.load()
        previous = settings.model
        settings.model = selection.model
        config.save(settings)
        app.state.store.event(None, "model.selected", {"provider": settings.provider, "previous": previous, "model": settings.model})
        return {"model": settings.model, "provider": settings.provider}

    @app.get("/api/health")
    async def health():
        settings = config.load()
        external = settings.provider != "ollama"
        key = get_key(app.state.store.path.parent, settings) if external else ""
        base = settings.external_base_url if external else settings.ollama_url
        info = {"provider": settings.provider, "model": settings.model, "key_configured": bool(key), "models": [], "busy": app.state.agent.active()}
        try:
            async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
                response = await client.get(base.rstrip("/") + ("/models" if external else "/api/tags"),
                                            headers={"Authorization": "Bearer " + key} if key else {})
                response.raise_for_status()
                models = [m["id"] if external else m["name"] for m in response.json()["data" if external else "models"]]
                return info | {"available": True, "ollama": not external, "models": models}
        except Exception as exc:
            return info | {"available": False, "ollama": False, "error": str(exc)}

    @app.get("/api/providers")
    async def providers():
        current = config.load()
        return {provider: config.profile_values(settings) | {
                    "key_configured": bool(get_key(app.state.store.path.parent, settings))}
                for provider in config.PROVIDERS
                for settings in [config.for_provider(current, provider)]}

    class ProviderSelection(BaseModel):
        provider: Literal["ollama", "openai_compatible", "deepseek"]

    @app.put("/api/provider")
    async def select_provider(selection: ProviderSelection):
        if app.state.agent.active():
            raise HTTPException(409, "Poskytovatele nelze měnit během běhu")
        current = config.load()
        # Migrate old single-key storage with the original provider identity.
        migrate_keys(app.state.store.path.parent, current)
        settings = config.for_provider(current, selection.provider)
        config.save(settings)
        app.state.store.event(None, "provider.selected", {"previous": current.provider, "provider": settings.provider, "model": settings.model})
        return settings.model_dump()

    class KeyScope(BaseModel):
        provider: Literal["ollama", "openai_compatible", "deepseek"] | None = None
        base_url: str | None = None

    class ModelKey(KeyScope):
        key: str = Field(min_length=1, max_length=4096, pattern=r"^[^\s]+$")

    def scoped_key_settings(scope):
        current = config.load()
        settings = config.for_provider(current, scope.provider) if scope and scope.provider else current
        try:
            if scope and scope.base_url is not None:
                settings = config.Settings.model_validate(settings.model_dump() | {"external_base_url": scope.base_url})
        except ValueError as exc:
            raise HTTPException(422, "Neplatná adresa API pro ukládání klíče") from exc
        if settings.provider == "ollama":
            raise HTTPException(422, "Nejprve vyberte externího poskytovatele")
        return settings

    @app.put("/api/model/key")
    async def set_model_key(body: ModelKey):
        if app.state.agent.active():
            raise HTTPException(409, "Klíč nelze měnit během běhu")
        settings = scoped_key_settings(body)
        save_key(app.state.store.path.parent, settings, body.key)
        app.state.store.event(None, "model.key.updated", {"provider": settings.provider})
        return {"ok": True}

    @app.delete("/api/model/key")
    async def delete_model_key(scope: KeyScope | None = None):
        if app.state.agent.active():
            raise HTTPException(409, "Klíč nelze měnit během běhu")
        settings = scoped_key_settings(scope)
        delete_key(app.state.store.path.parent, settings)
        app.state.store.event(None, "model.key.deleted", {"provider": settings.provider})
        return {"ok": True}

    def editable_settings():
        if app.state.agent.active():
            raise HTTPException(409, "Servery nelze měnit během běhu")
        return config.load()

    def persist_servers(settings):
        # Revalidate cross-server uniqueness, including additions made through the API.
        settings = config.Settings.model_validate(settings.model_dump())
        config.save(settings)
        app.state.store.event(None, "servers.updated", {"servers": [s.model_dump() for s in settings.servers]})

    @app.post("/api/servers", status_code=201)
    async def add_server(server: config.Server):
        settings = editable_settings()
        if any(s.id == server.id for s in settings.servers):
            raise HTTPException(409, "Server s tímto ID již existuje")
        settings.servers.append(server)
        persist_servers(settings)
        return server.model_dump()

    @app.put("/api/servers/{sid}")
    async def update_server(sid: str, server: config.Server):
        settings = editable_settings()
        if server.id != sid:
            raise HTTPException(422, "ID serveru nelze při úpravě změnit")
        if not any(s.id == sid for s in settings.servers):
            raise HTTPException(404, "Server neexistuje")
        settings.servers = [server if s.id == sid else s for s in settings.servers]
        persist_servers(settings)
        return server.model_dump()

    @app.delete("/api/servers/{sid}")
    async def delete_server(sid: str):
        settings = editable_settings()
        if not any(s.id == sid for s in settings.servers):
            raise HTTPException(404, "Server neexistuje")
        settings.servers = [s for s in settings.servers if s.id != sid]
        persist_servers(settings)
        return {"ok": True}

    @app.get("/api/conversations")
    async def conversations():
        return app.state.store.conversations()

    @app.post("/api/conversations")
    async def create_conversation():
        return {"id": app.state.store.create()}

    def require_conversation(cid):
        if not app.state.store.exists(cid):
            raise HTTPException(404, "Konverzace neexistuje")

    @app.get("/api/conversations/{cid}")
    async def conversation(cid: str, after: int = 0):
        require_conversation(cid)
        run = app.state.agent.current(cid)
        return {"messages": app.state.store.messages(cid), "events": app.state.store.events(cid, after), "run": run.public() if run else None,
                "agent_busy": app.state.agent.active()}

    class Message(BaseModel):
        content: str = Field(min_length=1, max_length=32000)

    @app.post("/api/conversations/{cid}/messages")
    async def send(cid: str, body: Message):
        require_conversation(cid)
        if not body.content.strip():
            raise HTTPException(422, "Zpráva je prázdná")
        try:
            return app.state.agent.start(cid, body.content, config.load()).public()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    class Decision(BaseModel):
        allowed: bool

    @app.post("/api/runs/{rid}/approvals/{call_id}")
    async def decide(rid: str, call_id: str, decision: Decision):
        run = app.state.agent.runs.get(rid)
        pending = run.pending.get(call_id) if run else None
        if not pending or pending["future"].done():
            raise HTTPException(409, "Schválení již není aktuální")
        app.state.store.event(run.conversation_id, "approval.decision", {"id": call_id, "allowed": decision.allowed})
        pending["future"].set_result(decision.allowed)
        return {"ok": True}

    @app.post("/api/runs/{rid}/cancel")
    async def cancel(rid: str):
        run = app.state.agent.runs.get(rid)
        if not run or not run.task or run.task.done():
            raise HTTPException(409, "Běh již skončil")
        run.task.cancel()
        await asyncio.gather(run.task, return_exceptions=True)
        return run.public()

    @app.post("/api/servers/{sid}/test")
    async def test_server(sid: str):
        if app.state.agent.active():
            raise HTTPException(409, "Vyčkejte na dokončení běhu")
        server = next((s for s in config.load().servers if s.id == sid), None)
        if not server:
            raise HTTPException(404, "Server neexistuje")
        cid = app.state.store.create()
        try:
            async with connect(server, app.state.store, cid) as session:
                tools = [t.model_dump(mode="json") for t in await list_tools(session)]
            return {"tools": tools, "conversation_id": cid}
        except Exception as exc:
            raise HTTPException(502, error_text(exc)) from exc

    @app.get("/api/conversations/{cid}/export")
    async def export(cid: str):
        require_conversation(cid)
        # Materialize on the event-loop thread; SQLite connections are thread-bound.
        content = "".join(app.state.store.export(cid))
        return StreamingResponse(iter([content]), media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="audit-{cid}.jsonl"'})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
