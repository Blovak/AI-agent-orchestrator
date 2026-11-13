import json

import httpx
import pytest

from orchestrator.agent import Agent
from orchestrator.config import Settings
from orchestrator.models import token_usage
from orchestrator.store import Store


@pytest.mark.parametrize("data,external,expected", [
    ({"prompt_eval_count": 100, "eval_count": 20}, False, (100,20,120)),
    ({"usage": {"prompt_tokens":100,"completion_tokens":20,"total_tokens":120,
                "prompt_cache_hit_tokens":80,"completion_tokens_details":{"reasoning_tokens":10}}}, True, (100,20,120)),
    ({"usage": {"prompt_tokens":100,"completion_tokens":20}}, True, (100,20,120)),
    ({"prompt_eval_count":0,"eval_count":0}, False, (0,0,0)),
    ({}, True, (None,None,None)),
    ({"usage":{"prompt_tokens":100}}, True, (100,None,None)),
    ({"usage":{"prompt_tokens":-1,"completion_tokens":True,"total_tokens":"120"}}, True, (None,None,None)),
    ({"usage":[]}, True, (None,None,None)),
])
def test_normalized_usage(data, external, expected):
    assert tuple(token_usage(data, external).values()) == expected


async def test_partial_usage_is_not_a_false_zero(tmp_path, monkeypatch):
    real_client = httpx.AsyncClient
    def respond(request):
        return httpx.Response(200, json={"message":{"role":"assistant","content":"OK"}, "prompt_eval_count":40})
    monkeypatch.setattr(httpx,"AsyncClient",lambda **kw: real_client(transport=httpx.MockTransport(respond),**kw))
    store = Store(tmp_path)
    agent = Agent(store)
    cid = store.create()
    run = agent.start(cid, "test", Settings(servers=[]))
    await run.task
    assert run.status == "completed"
    summary = [e["payload"]["usage"] for e in store.events(cid) if e["kind"] == "run.finished"][0]
    assert summary == {"input_tokens":40,"output_tokens":None,"total_tokens":None,"complete":False,"requests":1}
    assert json.loads(list(store.export(cid))[-1])["payload"]["usage"] == summary
    store.close()
