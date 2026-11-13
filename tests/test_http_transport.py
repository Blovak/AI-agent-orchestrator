import asyncio
import socket
import subprocess
import sys

import httpx

from orchestrator.config import ROOT, Server
from orchestrator.mcp_client import connect, list_tools
from orchestrator.store import Store


async def test_real_streamable_http_and_audit(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen([sys.executable, "-m", "orchestrator.demo_server", "--http", "--port", str(port)], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    store = Store(tmp_path)
    try:
        url = f"http://127.0.0.1:{port}/mcp"
        async with httpx.AsyncClient(trust_env=False, timeout=.5) as client:
            for _ in range(100):
                try:
                    await client.get(url)
                    break
                except httpx.TransportError:
                    assert process.poll() is None
                    await asyncio.sleep(.05)
            else:
                raise AssertionError("Demo HTTP server se nespustil")
        cid = store.create()
        server = Server(id="http", name="HTTP", transport="streamable_http", url=url)
        async with connect(server, store, cid) as session:
            assert {t.name for t in await list_tools(session)} == {"add", "local_time"}
            result = await session.call_tool("add", {"a": 20, "b": 22})
            assert "42" in result.content[0].text
        assert any(e["kind"] == "mcp.received" for e in store.events(cid))
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        store.close()
