from datetime import datetime

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("Orchestrator demo")


@mcp.tool()
def add(a: float, b: float) -> float:
    """Sečte dvě čísla. Add two numbers."""
    return a + b


@mcp.tool()
def local_time() -> str:
    """Vrátí aktuální lokální čas s časovým pásmem."""
    return datetime.now().astimezone().isoformat()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--http", action="store_true")
    parser.add_argument("--port", type=int, default=9000)
    args = parser.parse_args()
    if args.http:
        mcp.settings.host = "127.0.0.1"
        mcp.settings.port = args.port
        mcp.run(transport="streamable-http")
    else:
        mcp.run()
