import httpx
import pytest

from orchestrator.config import Settings
from orchestrator.models import chat


async def test_model_error_keeps_provider_message_and_redacts_key(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCHESTRATOR_ERROR_TEST_KEY","test-private-key")
    settings = Settings(provider="openai_compatible", model="gpt-6-luna", external_api_key_env="ORCHESTRATOR_ERROR_TEST_KEY")
    log = []
    def respond(request):
        return httpx.Response(400,json={"error":{"message":"Unsupported parameter for test-private-key"}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(RuntimeError,match="Unsupported parameter") as exc:
            await chat(client,settings,tmp_path,[{"role":"user","content":"test"}],[],lambda kind,payload: log.append((kind,payload)))
    assert "test-private-key" not in str(exc.value)
    assert "test-private-key" not in str(log)


async def test_luna_without_tools_preserves_default_reasoning(tmp_path,monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY",raising=False)
    def respond(request):
        import json
        body=json.loads(request.content)
        assert "reasoning_effort" not in body
        return httpx.Response(200,json={"choices":[{"message":{"role":"assistant","content":"OK"}}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        await chat(client,Settings(provider="openai_compatible",model="gpt-6-luna"),tmp_path,[{"role":"user","content":"test"}],[],lambda *args: None)
