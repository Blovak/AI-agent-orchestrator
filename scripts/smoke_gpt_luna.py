"""Real GPT-6 Luna regression check. Uses the configured key, only bundled demo tools."""
import asyncio

from orchestrator import config
from orchestrator.agent import Agent
from orchestrator.config import Server
from orchestrator.store import Store


async def main():
    settings = config.load()
    if settings.provider != "openai_compatible" or settings.model != "gpt-6-luna":
        raise SystemExit("This check requires the configured gpt-6-luna model.")
    settings.servers = [Server(id="demo",name="Lokální demo",command="{python}",args=["-m","orchestrator.demo_server"],require_approval=False)]
    store = Store(config.DATA)
    agent = Agent(store)
    cid = store.create()
    try:
        run = agent.start(cid,"Ověření opravy: sečti 28 a 47 pomocí nástroje add a odpověz jednou krátkou českou větou.",settings)
        await asyncio.wait_for(asyncio.shield(run.task),timeout=120)
        events = store.events(cid)
        requests = [e["payload"] for e in events if e["kind"] == "llm.request"]
        responses = [e["payload"] for e in events if e["kind"] == "llm.response"]
        print("Status:",run.status)
        print("HTTP:",[r["status"] for r in responses])
        print("Reasoning effort:",[r.get("reasoning_effort") for r in requests])
        print("Conversation:",cid)
        assert run.status == "completed", [e["payload"].get("error") for e in events if e["kind"] == "run.error"]
        assert all(r.get("reasoning_effort") == "none" for r in requests)
        assert any(e["kind"] == "mcp.sent" and e["payload"]["message"].get("method") == "tools/call" for e in events)
        assert "75" in store.messages(cid)[-1]["content"]
        print("Real GPT-6 Luna + MCP passed")
    finally:
        await agent.close()
        store.close()


if __name__ == "__main__":
    asyncio.run(main())
