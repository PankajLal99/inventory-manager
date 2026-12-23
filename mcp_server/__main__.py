"""CLI entrypoint for the Inventory Manager MCP server."""

from __future__ import annotations

import argparse
import os

import uvicorn

from .server import build_http_app, mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="Inventory Manager MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default=os.environ.get("MCP_TRANSPORT", "stdio"),
        help="Transport protocol (default: stdio, or MCP_TRANSPORT env var).",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("MCP_HOST", "127.0.0.1"),
        help="Bind host for HTTP transports (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MCP_PORT", "8090")),
        help="Bind port for HTTP transports (default: 8090).",
    )
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
        return

    app = build_http_app(transport=args.transport)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
