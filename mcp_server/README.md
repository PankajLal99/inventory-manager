# Inventory Manager MCP Server

Exposes Inventory Manager tools over **stdio** (Gemini CLI, Antigravity, Cursor, Claude Desktop) and **Streamable HTTP / SSE** (OpenAI ChatGPT Connectors / Responses API, remote Gemini HTTP MCP).

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `INVENTORY_API_URL` | `http://127.0.0.1:8000/api/v1` | Base URL of the Django REST API |
| `INVENTORY_MCP_SERVICE_KEY` | *(required for MCP auth)* | Raw service key matching `MCP_SERVICE_KEY_SHA256` on the Django API |
| `INVENTORY_API_TOKEN` | *(optional fallback)* | JWT Bearer token if not using `INVENTORY_MCP_SERVICE_KEY` |
| `MCP_SERVER_TOKEN` | *(optional)* | Bearer / `X-API-Key` token required from remote HTTP MCP clients (recommended for public URLs) |
| `MCP_HOST` | `127.0.0.1` | Bind host for HTTP mode |
| `MCP_PORT` | `8090` | Bind port for HTTP mode |
| `MCP_TOOL_MODE` | `all` | `all` (every API as a tool + Code Mode), `core` (curated tools + Code Mode), or `code` (5 tools: `search`, `fetch`, `list_apis`, `call_api`, `execute_api_batch`) |
| `MCP_DISABLE_DNS_REBINDING` | `true` | Allows reverse-proxy/tunnel `Host` headers (`ngrok`, `cloudflared`, etc.) |

## 1. Run Locally (for Gemini CLI / Antigravity / Cursor via `stdio`)

Add to `~/.gemini/settings.json` (Gemini CLI) or `~/.gemini/antigravity/mcp_config.json`:

```json
{
  "mcpServers": {
    "inventory-manager": {
      "command": "/Users/pankajlal/Desktop/Projects/inventory-manager/temp_venv/bin/python",
      "args": ["-m", "mcp_server"],
      "cwd": "/Users/pankajlal/Desktop/Projects/inventory-manager",
      "env": {
        "INVENTORY_API_URL": "http://127.0.0.1:8000/api/v1",
        "INVENTORY_MCP_SERVICE_KEY": "<your-service-key>"
      }
    }
  }
}
```

## 2. Run over Streamable HTTP (for OpenAI ChatGPT & Remote Gemini)

Start the Django API and the MCP HTTP server:

```bash
export INVENTORY_API_URL="http://127.0.0.1:8000/api/v1"
export INVENTORY_MCP_SERVICE_KEY="<your-service-key>"
export MCP_SERVER_TOKEN="<choose-a-strong-bearer-token>"

temp_venv/bin/python -m mcp_server --transport streamable-http --host 0.0.0.0 --port 8090
```

Endpoints:
- Streamable HTTP MCP: `http://127.0.0.1:8090/mcp`
- Health check: `http://127.0.0.1:8090/health`

### Connect to OpenAI ChatGPT
OpenAI ChatGPT requires a public **HTTPS** URL. For quick local testing, expose port `8090` with Cloudflare Tunnel or ngrok:

```bash
cloudflared tunnel --url http://127.0.0.1:8090
```

Then in ChatGPT (Settings → Connectors / Developer Mode → Add MCP Server) or OpenAI Responses API:
- **URL**: `https://<your-tunnel-or-domain>/mcp`
- **Authentication**: Bearer token (`MCP_SERVER_TOKEN`), or no-auth if `MCP_SERVER_TOKEN` is unset.

### Connect to Gemini CLI via Streamable HTTP
In `~/.gemini/settings.json`:

```json
{
  "mcpServers": {
    "inventory-manager": {
      "httpUrl": "https://<your-tunnel-or-domain>/mcp",
      "headers": {
        "Authorization": "Bearer <MCP_SERVER_TOKEN>"
      }
    }
  }
}
```
