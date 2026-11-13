import asyncio
import hashlib
import json
import re
import uuid
from contextlib import AsyncExitStack
from dataclasses import dataclass, field

import httpx

from .config import Settings
from .mcp_client import connect, error_text, list_tools


@dataclass
class Run:
    id: str
    conversation_id: str
    status: str = "running"
    pending: dict = field(default_factory=dict)
    task: asyncio.Task | None = None

    def public(self):
        return {"id": self.id, "status": self.status, "pending": [
            {k: v for k, v in p.items() if k != "future"} for p in self.pending.values()]}


class Agent:
    def __init__(self, store):
        self.store = store
        self.runs: dict[str, Run] = {}

    def active(self):
        return any(r.status in ("running", "approval") for r in self.runs.values())

    def current(self, cid):
        return next((r for r in reversed(list(self.runs.values())) if r.conversation_id == cid), None)

    def start(self, cid, text, settings):
        if self.active():
            raise ValueError("Agent už pracuje. Vyčkejte na dokončení nebo běh zastavte.")
        self.store.message(cid, {"role": "user", "content": text})
        run = Run(uuid.uuid4().hex, cid)
        self.runs[run.id] = run
        run.task = asyncio.create_task(self.execute(run, settings))
        def done(task):
            if task.cancelled() and run.status in ("running", "approval"):
                run.status = "cancelled"
                self.store.event(cid, "run.finished", {"id": run.id, "status": run.status})
        run.task.add_done_callback(done)
        return run

    async def approve(self, run, server, name, arguments, timeout):
        if not server.require_approval:
            return True
        call_id = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        run.pending[call_id] = {"id": call_id, "server": server.id, "tool": name, "arguments": arguments, "future": future}
        run.status = "approval"
        self.store.event(run.conversation_id, "approval.request", {k: v for k, v in run.pending[call_id].items() if k != "future"})
        try:
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError:
            self.store.event(run.conversation_id, "approval.timeout", {"id": call_id})
            return False
        finally:
            run.pending.pop(call_id, None)
            run.status = "running"

    async def execute(self, run: Run, settings: Settings):
        cid = run.conversation_id
        log = lambda kind, payload: self.store.event(cid, kind, payload)
        log("run.started", {"id": run.id, "model": settings.model})
        staged = []
        try:
            async with AsyncExitStack() as stack:
                registry = {}
                tools = []
                for server in settings.servers:
                    if not server.enabled:
                        continue
                    # Failed servers abort this turn, so the model cannot silently omit tools.
                    session = await stack.enter_async_context(connect(server, self.store, cid))
                    for tool in await list_tools(session):
                        suffix = hashlib.sha256(f"{server.id}:{tool.name}".encode()).hexdigest()[:8]
                        readable = re.sub(r"[^a-zA-Z0-9_]", "_", tool.name)[:24]
                        alias = f"{server.id[:20]}__{readable}_{suffix}"
                        registry[alias] = (server, session, tool)
                        tools.append({"type": "function", "function": {
                            "name": alias, "description": f"[{server.name} / {tool.name}] {tool.description or ''}",
                            "parameters": tool.inputSchema}})
                messages = [{"role": "system", "content": settings.system_prompt}] + self.store.messages(cid)
                async with httpx.AsyncClient(timeout=300, trust_env=False) as client:
                    for step in range(settings.max_steps):
                        payload = {"model": settings.model, "messages": messages, "stream": False, "tools": tools, "options": {"temperature": 0}}
                        log("llm.request", payload)
                        response = await client.post(settings.ollama_url.rstrip("/") + "/api/chat", json=payload)
                        log("llm.response", {"status": response.status_code, "body": response.text})
                        response.raise_for_status()
                        message = response.json()["message"]
                        if message.get("role") != "assistant":
                            raise ValueError("Model vrátil neplatnou roli zprávy")
                        messages.append(message)
                        staged.append(message)
                        calls = message.get("tool_calls") or []
                        if not calls:
                            if not message.get("content"):
                                raise ValueError("Model vrátil prázdnou odpověď")
                            break
                        if len(calls) > 32:
                            raise ValueError("Model překročil limit 32 nástrojů v jednom kroku")
                        for call in calls:
                            function = call["function"]
                            name = function["name"]
                            arguments = function["arguments"]
                            if isinstance(arguments, str):
                                arguments = json.loads(arguments)
                            if not isinstance(arguments, dict):
                                raise ValueError("Argumenty nástroje musí být objekt")
                            if name not in registry:
                                result = {"isError": True, "error": "Neznámý nástroj"}
                            else:
                                server, session, tool = registry[name]
                                allowed = await self.approve(run, server, tool.name, arguments, settings.approval_timeout)
                                log("tool.decision", {"server": server.id, "tool": tool.name, "arguments": arguments, "allowed": allowed})
                                if allowed:
                                    result = (await session.call_tool(tool.name, arguments)).model_dump(mode="json", by_alias=True, exclude_none=True)
                                else:
                                    result = {"isError": True, "error": "Uživatel neschválil volání nebo vypršel čas."}
                            log("tool.result", {"tool": name, "result": result})
                            tool_message = {"role": "tool", "tool_name": name, "content": json.dumps(result, ensure_ascii=False)}
                            messages.append(tool_message)
                            staged.append(tool_message)
                    else:
                        raise RuntimeError("Dosažen limit kroků agenta. Běh byl zastaven.")
                # Only completed turns enter future model context. All partial turns remain in the audit.
                for message in staged:
                    self.store.message(cid, message)
            run.status = "completed"
        except asyncio.CancelledError:
            run.status = "cancelled"
            log("run.cancelled", {"id": run.id})
        except Exception as exc:
            run.status = "failed"
            log("run.error", {"id": run.id, "error": error_text(exc), "type": type(exc).__name__})
        finally:
            run.pending.clear()
            log("run.finished", {"id": run.id, "status": run.status})

    async def close(self):
        tasks = [r.task for r in self.runs.values() if r.task and not r.task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
