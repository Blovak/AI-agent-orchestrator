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

STATIC = Path(__file__).parent / "static"


def create_app(data_dir=None):
    token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(data_dir or config.DATA)
        app.state.agent = Agent(app.state.store)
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

    @app.get("/api/health")
    async def health():
        settings = config.load()
        try:
            async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
                response = await client.get(settings.ollama_url.rstrip("/") + "/api/tags")
                response.raise_for_status()
                models = [m["name"] for m in response.json()["models"]]
                return {"ollama": True, "models": models, "model": settings.model}
        except Exception as exc:
            return {"ollama": False, "models": [], "model": settings.model, "error": str(exc)}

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
        return {"messages": app.state.store.messages(cid), "events": app.state.store.events(cid, after), "run": run.public() if run else None}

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
