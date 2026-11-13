import asyncio
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from orchestrator import config
from orchestrator.agent import Agent
from orchestrator.app import create_app
from orchestrator.config import Server, Settings
from orchestrator.mcp_client import connect, list_tools
from orchestrator.store import Store


def demo():
    return Server(id="demo", name="Demo", command="{python}", args=["-m", "orchestrator.demo_server"])


def test_config_blocks_cloud_model_and_duplicate_servers():
    with pytest.raises(ValidationError):
        Settings(ollama_url="https://example.com")
    with pytest.raises(ValidationError):
        Settings(servers=[demo(), demo()])


async def test_real_stdio_and_wire_audit(tmp_path):
    store = Store(tmp_path)
    cid = store.create()
    async with connect(demo(), store, cid) as session:
        assert {t.name for t in await list_tools(session)} == {"add", "local_time"}
        result = await session.call_tool("add", {"a": 28, "b": 47})
        assert not result.isError
        assert "75" in result.content[0].text
    events = store.events(cid)
    sent = [e["payload"]["message"] for e in events if e["kind"] == "mcp.sent"]
    assert {e.get("method") for e in sent} >= {"initialize", "notifications/initialized", "tools/list", "tools/call"}
    assert any(e["kind"] == "mcp.received" and "result" in e["payload"]["message"] for e in events)
    assert all(json.loads(line)["conversation_id"] == cid for line in store.export(cid))
    store.close()


def model_stub(monkeypatch, *, forever=False, fail=False):
    real_client = httpx.AsyncClient
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        if fail:
            return httpx.Response(500, json={"error": "model unavailable"})
        if forever or len(requests) == 1:
            name = next(t["function"]["name"] for t in body["tools"] if "/ add]" in t["function"]["description"])
            message = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": {"a": 28, "b": 47}}}]}
        else:
            assert body["messages"][-1]["role"] == "tool"
            message = {"role": "assistant", "content": "Výsledek je 75."}
        return httpx.Response(200, json={"message": message})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw))
    return requests


async def wait_for_approval(run):
    async with asyncio.timeout(15):
        while not run.pending:
            if run.task.done():
                pytest.fail("Běh skončil před schválením")
            await asyncio.sleep(.02)


@pytest.mark.parametrize("allowed", [True, False])
async def test_agent_approval_is_enforced_and_logged(tmp_path, monkeypatch, allowed):
    requests = model_stub(monkeypatch)
    store = Store(tmp_path)
    agent = Agent(store)
    cid = store.create()
    run = agent.start(cid, "Sečti 28 a 47", Settings(servers=[demo()]))
    await wait_for_approval(run)
    assert not any(e["kind"] == "mcp.sent" and e["payload"]["message"].get("method") == "tools/call" for e in store.events(cid))
    next(iter(run.pending.values()))["future"].set_result(allowed)
    await asyncio.wait_for(run.task, 15)
    assert run.status == "completed"
    calls = [e for e in store.events(cid) if e["kind"] == "mcp.sent" and e["payload"]["message"].get("method") == "tools/call"]
    assert len(calls) == int(allowed)
    assert len(requests) == 2
    if not allowed:
        assert "neschválil" in requests[-1]["messages"][-1]["content"]
    assert store.messages(cid)[-1]["content"] == "Výsledek je 75."
    await agent.close()
    store.close()


async def test_cancel_does_not_execute_or_replay_pending_tool(tmp_path, monkeypatch):
    model_stub(monkeypatch)
    store = Store(tmp_path)
    agent = Agent(store)
    cid = store.create()
    run = agent.start(cid, "test", Settings(servers=[demo()]))
    await wait_for_approval(run)
    run.task.cancel()
    await run.task
    assert run.status == "cancelled"
    assert not run.pending
    assert [m["role"] for m in store.messages(cid)] == ["user"]
    assert not any(e["kind"] == "mcp.sent" and e["payload"]["message"].get("method") == "tools/call" for e in store.events(cid))
    store.close()


async def test_model_failure(tmp_path, monkeypatch):
    model_stub(monkeypatch, fail=True)
    store = Store(tmp_path)
    agent = Agent(store)
    cid = store.create()
    run = agent.start(cid, "test", Settings(servers=[]))
    await run.task
    assert run.status == "failed"
    assert any(e["kind"] == "llm.response" and e["payload"]["status"] == 500 for e in store.events(cid))
    store.close()


async def test_step_limit_stops_repeated_tool_calls(tmp_path, monkeypatch):
    model_stub(monkeypatch, forever=True)
    store = Store(tmp_path)
    agent = Agent(store)
    cid = store.create()
    server = demo()
    server.require_approval = False
    run = agent.start(cid, "test", Settings(servers=[server], max_steps=2))
    await asyncio.wait_for(run.task, 15)
    assert run.status == "failed"
    calls = [e for e in store.events(cid) if e["kind"] == "mcp.sent" and e["payload"]["message"].get("method") == "tools/call"]
    assert len(calls) == 2
    assert [m["role"] for m in store.messages(cid)] == ["user"]
    store.close()


def auth(client):
    page = client.get("/")
    token = re.search(r'name="orchestrator-token" content="([^"]+)"', page.text)[1]
    client.headers["X-Orchestrator-Token"] = token


def test_http_access_control_persistence_export_and_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    app = create_app(tmp_path / "db")
    with TestClient(app) as client:
        assert client.get("/api/conversations").status_code == 403
        auth(client)
        assert client.get("/api/conversations", headers={"Origin": "https://evil.example"}).status_code == 403
        assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
        cid = client.post("/api/conversations").json()["id"]
        assert client.get(f"/api/conversations/{cid}").json()["messages"] == []
        exported = client.get(f"/api/conversations/{cid}/export")
        assert exported.status_code == 200
        assert json.loads(exported.text)["kind"] == "conversation.created"
        assert client.get("/api/conversations/missing").status_code == 404
        settings = client.get("/api/settings").json()
        settings["model"] = "test-model"
        assert client.put("/api/settings", json=settings).status_code == 200
        assert client.get("/api/settings").json()["model"] == "test-model"
        assert client.post(f"/api/conversations/{cid}/messages", json={"content": " "}).status_code == 422
    with TestClient(create_app(tmp_path / "db")) as client:
        auth(client)
        assert client.get("/api/conversations").json()[0]["id"] == cid
