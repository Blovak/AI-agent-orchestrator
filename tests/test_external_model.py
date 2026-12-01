import asyncio
import json
import stat

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from orchestrator import config
from orchestrator.agent import Agent, Run
from orchestrator.app import create_app
from orchestrator.config import Server, Settings
from orchestrator.models import get_key, save_key, wire_messages
from orchestrator.store import Store
from test_orchestrator import auth, demo, wait_for_approval


def test_external_validation_and_old_config():
    assert Settings.model_validate({"model": "existing"}).provider == "ollama"
    deepseek = Settings(provider="deepseek")
    assert deepseek.model == "deepseek-flash"
    assert deepseek.external_base_url == "https://api.deepseek.com"
    assert deepseek.external_api_key_env == "DEEPSEEK_API_KEY"
    for url in ["http://example.com/v1", "https://user:secret@example.com/v1", "https://example.com/v1?key=secret"]:
        with pytest.raises(ValidationError):
            Settings(external_base_url=url)
    assert Settings(provider="openai_compatible", external_base_url="http://127.0.0.1:9000/v1")


@pytest.mark.parametrize("provider,thinking,model", [("openai_compatible", False, "external-test"), ("deepseek", False, "external-test"), ("deepseek", True, "external-test"),
    ("openai_compatible", False, "gpt-6-luna"), ("openai_compatible", False, "gpt-6-sol-2026-10-01")])
async def test_external_agent_auth_tool_ids_and_approval(tmp_path, monkeypatch, provider, thinking, model):
    settings = Settings(provider=provider, deepseek_thinking=thinking, model=model, external_base_url="https://model.example/v1", servers=[demo()])
    monkeypatch.delenv(settings.external_api_key_env, raising=False)
    save_key(tmp_path, settings, "secret-test-value")
    requests = []
    real_client = httpx.AsyncClient

    def respond(request):
        assert str(request.url) == "https://model.example/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer secret-test-value"
        body = json.loads(request.content)
        requests.append(body)
        assert "options" not in body
        if model.startswith("gpt-6-"):
            assert body.get("reasoning_effort") == "none", "Original GPT-6 tools request would be rejected with HTTP 400"
        else:
            assert "reasoning_effort" not in body
        if provider == "deepseek":
            assert body["thinking"]["type"] == ("enabled" if thinking else "disabled")
        else:
            assert "thinking" not in body
        if len(requests) == 1:
            name = next(t["function"]["name"] for t in body["tools"] if "/ add]" in t["function"]["description"])
            message = {"role": "assistant", "content": None, "tool_calls": [{"id": "external-call-1", "type": "function", "function": {"name": name, "arguments": '{"a":28,"b":47}'}}]}
        else:
            assert body["messages"][-1]["tool_call_id"] == "external-call-1"
            assert "tool_name" not in body["messages"][-1]
            assert isinstance(body["messages"][-2]["tool_calls"][0]["function"]["arguments"], str)
            assert "75.0" in body["messages"][-1]["content"]
            if provider == "deepseek":
                assert body["messages"][-2]["reasoning_content"] == "synthetic-provider-state"
            else:
                assert "reasoning_content" not in body["messages"][-2]
            message = {"role": "assistant", "content": "Výsledek je 75."}
        if provider == "deepseek":
            message["reasoning_content"] = "synthetic-provider-state"
        usage = {"prompt_tokens": 100 if len(requests) == 1 else 200, "completion_tokens": 20 if len(requests) == 1 else 30,
                 "total_tokens": 120 if len(requests) == 1 else 230}
        return httpx.Response(200, json={"choices": [{"message": message}], "usage": usage})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw))
    store = Store(tmp_path)
    agent = Agent(store)
    cid = store.create()
    run = agent.start(cid, "Sečti 28 a 47", settings)
    await wait_for_approval(run)
    assert len(requests) == 1
    next(iter(run.pending.values()))["future"].set_result(True)
    await asyncio.wait_for(run.task, 15)
    assert run.status == "completed"
    assert len(requests) == 2
    events = store.events(cid)
    responses = [e["payload"] for e in events if e["kind"] == "llm.response"]
    sent = [e["payload"] for e in events if e["kind"] == "llm.request"]
    assert responses[0]["usage"] == {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    assert responses[0]["request_id"] == sent[0]["request_id"]
    assert responses[1]["request_id"] == sent[1]["request_id"]
    assert sent[0]["request_id"] != sent[1]["request_id"]
    summary = next(e["payload"]["usage"] for e in events if e["kind"] == "run.finished")
    assert summary == {"input_tokens": 300, "output_tokens": 50, "total_tokens": 350, "requests": 2, "complete": True}
    final = store.messages(cid)[-1]["metrics"]
    assert final["usage"]["total_tokens"] == 230
    assert final["query"]["usage"] == summary
    assert final["model"] == settings.model
    assert "secret-test-value" not in "".join(store.export(cid))
    local_history = wire_messages(store.messages(cid), external=False)
    assert isinstance(local_history[1]["tool_calls"][0]["function"]["arguments"], dict)
    assert local_history[2]["tool_name"]
    if provider == "deepseek":
        assert store.messages(cid)[-1]["reasoning_content"] == "synthetic-provider-state"
        assert "reasoning_content" not in local_history[-1]
        next_turn = wire_messages(store.messages(cid), external=True, deepseek=True)
        assert next_turn[-1]["reasoning_content"] == "synthetic-provider-state"
    store.close()


def test_history_migration_and_same_tool_called_twice():
    history = [{"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "add", "arguments": {"a":1,"b":2}}},
        {"function": {"name": "add", "arguments": {"a":3,"b":4}}}]},
        {"role": "tool", "tool_name": "add", "content": "3"},
        {"role": "tool", "tool_name": "add", "content": "7"}]
    result = wire_messages(history, external=True)
    assert result[1]["tool_call_id"] == result[0]["tool_calls"][0]["id"]
    assert result[2]["tool_call_id"] == result[0]["tool_calls"][1]["id"]
    assert result[1]["tool_call_id"] != result[2]["tool_call_id"]


def test_key_is_private_bound_to_endpoint_and_not_exposed(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with TestClient(create_app(tmp_path / "data")) as client:
        auth(client)
        s = client.get("/api/settings").json()
        s.update(provider="openai_compatible", model="test", external_base_url="https://model.example/v1")
        assert client.put("/api/settings", json=s).status_code == 200
        assert client.put("/api/model/key", json={"key": "private-secret"}).status_code == 200
        assert "private-secret" not in client.get("/api/settings").text
        path = tmp_path / "data" / "model-key.json"
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert get_key(path.parent, Settings(**s)) == "private-secret"
        assert get_key(path.parent, Settings(**(s | {"external_base_url": "https://another.example/v1"}))) == ""
        monkeypatch.setenv("OPENAI_API_KEY", "from-env")
        assert get_key(path.parent, Settings(**s)) == "from-env"
        assert client.delete("/api/model/key").status_code == 200
        assert not path.exists()


def test_server_crud_validation_and_busy_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        auth(client)
        server = Server(id="extra", name="Další server", command="{python}", args=["-m", "orchestrator.demo_server"]).model_dump()
        assert client.post("/api/servers", json=server).status_code == 201
        assert client.post("/api/servers", json=server).status_code == 409
        assert len(client.get("/api/settings").json()["servers"]) == 2
        server.update(name="Upravený server", enabled=False)
        assert client.put("/api/servers/extra", json=server).json()["enabled"] is False
        assert client.put("/api/servers/extra", json=server | {"id": "different"}).status_code == 422
        assert client.post("/api/servers", json=server | {"id": "bad id"}).status_code == 422
        fake_run = Run("busy", "cid")
        app.state.agent.runs["busy"] = fake_run
        assert client.delete("/api/servers/extra").status_code == 409
        assert client.put("/api/model/key", json={"key": "secret"}).status_code == 409
        fake_run.status = "completed"
        assert client.delete("/api/servers/extra").status_code == 200
        assert client.delete("/api/servers/extra").status_code == 404
        assert len(client.get("/api/settings").json()["servers"]) == 1


def test_quick_model_selection_preserves_provider_key_and_servers(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        auth(client)
        settings = client.get("/api/settings").json()
        settings.update(provider="openai_compatible",model="gpt-6-luna")
        client.put("/api/settings",json=settings).raise_for_status()
        client.put("/api/model/key",json={"key":"saved-test-key"}).raise_for_status()
        key_file = (tmp_path / "data" / "model-key.json").read_bytes()
        result = client.put("/api/model",json={"model":"another-model"})
        assert result.json() == {"provider":"openai_compatible","model":"another-model"}
        assert client.get("/api/settings").json() == settings | {"model":"another-model"}
        assert (tmp_path / "data" / "model-key.json").read_bytes() == key_file
        assert client.put("/api/model",json={"model":" "}).status_code == 422
        fake_run = Run("busy","cid")
        app.state.agent.runs["busy"] = fake_run
        assert client.put("/api/model",json={"model":"blocked"}).status_code == 409
        assert client.get("/api/settings").json()["model"] == "another-model"
        fake_run.status = "completed"
