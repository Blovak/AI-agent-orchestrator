import os
import sys
import tempfile
from contextlib import asynccontextmanager
from datetime import timedelta

import anyio
import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from .config import ROOT, Server


@asynccontextmanager
async def tapped(read, write, log):
    """Record JSON-RPC in both directions, including SDK-generated messages."""
    to_client_send, to_client_read = anyio.create_memory_object_stream(100)
    from_client_write, from_client_read = anyio.create_memory_object_stream(100)

    async def pump(source, target, direction):
        async with target:
            async for item in source:
                payload = {"error": str(item)} if isinstance(item, Exception) else item.message.model_dump(mode="json", by_alias=True, exclude_none=True)
                log("mcp." + direction, payload)
                await target.send(item)

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(pump, read, to_client_send, "received")
        tasks.start_soon(pump, from_client_read, write, "sent")
        try:
            yield to_client_read, from_client_write
        finally:
            tasks.cancel_scope.cancel()


def resolve(mapping):
    return {key: os.environ[value] for key, value in mapping.items()}


def error_text(exc):
    if isinstance(exc, BaseExceptionGroup):
        return "; ".join(error_text(child) for child in exc.exceptions)
    return f"{type(exc).__name__}: {exc}"


@asynccontextmanager
async def http_transport(server):
    async with httpx.AsyncClient(headers=resolve(server.headers), timeout=httpx.Timeout(30, read=300), trust_env=False) as client:
        async with streamable_http_client(server.url, http_client=client) as streams:
            yield streams


@asynccontextmanager
async def connect(server: Server, store, cid):
    def log(kind, body):
        store.event(cid, kind, {"server": server.id, "message": body})

    log("mcp.connect", {"transport": server.transport})
    stderr = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    try:
        if server.transport == "stdio":
            command = sys.executable if server.command == "{python}" else server.command
            transport = stdio_client(StdioServerParameters(command=command, args=server.args, env=resolve(server.env), cwd=str(ROOT)), errlog=stderr)
        else:
            transport = http_transport(server)
        async with transport as streams:
            async with tapped(streams[0], streams[1], log) as (read, write):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=60)) as session:
                    await session.initialize()
                    yield session
    except BaseException as exc:
        log("mcp.error", {"error": error_text(exc), "type": type(exc).__name__})
        raise
    finally:
        stderr.seek(0)
        output = stderr.read()
        if output:
            log("mcp.stderr", {"text": output})
        stderr.close()
        log("mcp.disconnect", {})


async def list_tools(session):
    tools = []
    cursor = None
    for _ in range(100):
        result = await session.list_tools(cursor=cursor)
        tools.extend(result.tools)
        if not result.nextCursor:
            return tools
        cursor = result.nextCursor
    raise RuntimeError("MCP server překročil limit 100 stránek nástrojů")
