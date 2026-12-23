"""OAuth 2.1 + PKCE + RFC 9728/8414 provider with per-user Inventory Manager login."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

from .client import get_api_base_url

_DYNAMIC_CLIENTS: dict[str, dict[str, Any]] = {}
_AUTH_CODES: dict[str, dict[str, Any]] = {}


def is_oauth_enabled() -> bool:
    if os.environ.get("MCP_OAUTH_ENABLED", "").strip().lower() == "true":
        return True
    return bool(os.environ.get("MCP_OAUTH_CLIENT_ID", "").strip())


def _signing_key() -> str:
    return (
        os.environ.get("MCP_OAUTH_SIGNING_KEY", "").strip()
        or os.environ.get("MCP_SERVER_TOKEN", "").strip()
        or os.environ.get("MCP_OAUTH_CLIENT_SECRET", "").strip()
        or "dev-insecure-oauth-key"
    )


def _public_origin(request: Request) -> str:
    override = os.environ.get("MCP_PUBLIC_URL", "").strip().rstrip("/")
    if override:
        return override
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc)).split(",")[0].strip()
    return f"{proto}://{host}"


def _allowed_static_redirect(redirect_uri: str) -> bool:
    configured = [
        u.strip()
        for u in os.environ.get("MCP_OAUTH_REDIRECT_URIS", "").split(",")
        if u.strip()
    ]
    if configured:
        return redirect_uri in configured
    return redirect_uri.startswith(
        (
            "https://oauth-redirect.googleusercontent.com/",
            "https://chatgpt.com/",
            "https://chat.openai.com/",
            "http://127.0.0.1:",
            "http://localhost:",
        )
    )


def _lookup_client(client_id: str) -> dict[str, Any] | None:
    static_id = os.environ.get("MCP_OAUTH_CLIENT_ID", "").strip()
    static_secret = os.environ.get("MCP_OAUTH_CLIENT_SECRET", "").strip()
    if static_id and hmac.compare_digest(client_id, static_id):
        return {"client_id": static_id, "client_secret": static_secret, "static": True}
    return _DYNAMIC_CLIENTS.get(client_id)


def decode_oauth_bearer(token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(token, _signing_key(), algorithms=["HS256"], audience="inventory-manager-mcp")
        if payload.get("typ") != "access":
            return None
        return payload
    except jwt.PyJWTError:
        return None


def verify_oauth_bearer(token: str) -> bool:
    return decode_oauth_bearer(token) is not None


async def _authenticate_inventory_user(username: str, password: str, api_url: str) -> dict[str, str]:
    login_url = f"{api_url.rstrip('/')}/auth/login/"
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    loopback_https = os.environ.get("INVENTORY_LOOPBACK_FORWARDED_HTTPS", "true").strip().lower() == "true"
    if loopback_https and login_url.startswith(("http://127.0.0.1", "http://localhost")):
        headers["X-Forwarded-Proto"] = "https"

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            login_url,
            json={"username": username, "password": password},
            headers=headers,
        )
    if resp.status_code != 200:
        detail = "Invalid username or password."
        try:
            err = resp.json()
            detail = err.get("detail") or err.get("error") or detail
        except Exception:
            pass
        raise ValueError(detail)

    data = resp.json()
    access = data.get("access", "")
    refresh = data.get("refresh", "")
    if not access:
        raise ValueError("Login succeeded but no access token was returned.")
    return {"access": access, "refresh": refresh}


def _issue_tokens(
    client_id: str,
    scope: str,
    *,
    username: str,
    django_access: str,
    django_refresh: str,
    api_url: str,
) -> dict[str, Any]:
    now = int(time.time())
    access_ttl = 3600 * 24
    refresh_ttl = 3600 * 24 * 30
    key = _signing_key()
    shared_claims = {
        "sub": username,
        "aud": "inventory-manager-mcp",
        "client_id": client_id,
        "scope": scope,
        "django_access": django_access,
        "django_refresh": django_refresh,
        "api_url": api_url,
    }
    access_token = jwt.encode(
        {**shared_claims, "typ": "access", "iat": now, "exp": now + access_ttl},
        key,
        algorithm="HS256",
    )
    refresh_token = jwt.encode(
        {**shared_claims, "typ": "refresh", "iat": now, "exp": now + refresh_ttl},
        key,
        algorithm="HS256",
    )
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": access_ttl,
        "refresh_token": refresh_token,
        "scope": scope,
    }


def _extract_client_credentials(request: Request, form: dict[str, Any]) -> tuple[str, str]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
            cid, csec = decoded.split(":", 1)
            return cid, csec
        except Exception:
            pass
    return str(form.get("client_id", "")).strip(), str(form.get("client_secret", "")).strip()


def _verify_pkce(code_verifier: str, code_challenge: str, method: str) -> bool:
    if not code_challenge:
        return True
    if method != "S256" or not code_verifier:
        return False
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(computed, code_challenge)


def _render_login_page(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    scope: str,
    code_challenge: str,
    code_challenge_method: str,
    error: str = "",
) -> HTMLResponse:
    err_html = f'<p style="color:#f87171;margin:0 0 12px;font-size:13px;">{html.escape(error)}</p>' if error else ""
    body = f"""<!doctype html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in — Inventory Manager MCP</title>
<style>
  body{{font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:16px}}
  .card{{background:#1e293b;border:1px solid #334155;border-radius:12px;max-width:420px;width:100%;padding:24px;box-shadow:0 10px 30px rgba(0,0,0,.4)}}
  h1{{font-size:18px;margin:0 0 8px}}
  p{{font-size:14px;color:#94a3b8;line-height:1.5;margin:0 0 14px}}
  label{{display:block;font-size:13px;font-weight:600;margin-bottom:6px}}
  input{{width:100%;box-sizing:border-box;padding:10px 12px;border-radius:8px;border:1px solid #475569;background:#0f172a;color:#f8fafc;margin:0 0 14px;font-size:14px}}
  button{{width:100%;padding:11px;border-radius:8px;border:0;background:#2563eb;color:#fff;font-weight:600;font-size:14px;cursor:pointer}}
  button:hover{{background:#1d4ed8}}
  code{{background:#0f172a;padding:2px 6px;border-radius:4px;font-size:12px}}
</style></head>
<body>
  <div class="card">
    <h1>Sign in to Inventory Manager</h1>
    <p>Client <code>{html.escape(client_id)}</code> is requesting access to your Inventory Manager account (<code>{html.escape(scope)}</code>).</p>
    {err_html}
    <form method="post" action="/oauth/authorize">
      <input type="hidden" name="client_id" value="{html.escape(client_id)}">
      <input type="hidden" name="redirect_uri" value="{html.escape(redirect_uri)}">
      <input type="hidden" name="state" value="{html.escape(state)}">
      <input type="hidden" name="scope" value="{html.escape(scope)}">
      <input type="hidden" name="code_challenge" value="{html.escape(code_challenge)}">
      <input type="hidden" name="code_challenge_method" value="{html.escape(code_challenge_method)}">
      <label for="username">Username</label>
      <input id="username" name="username" type="text" placeholder="Inventory Manager username" required autofocus>
      <label for="password">Password</label>
      <input id="password" name="password" type="password" placeholder="Password" required>
      <button type="submit">Sign In &amp; Approve</button>
    </form>
  </div>
</body></html>"""
    return HTMLResponse(body)


def oauth_routes() -> list[Route]:
    async def protected_resource(request: Request) -> JSONResponse:
        origin = _public_origin(request)
        return JSONResponse(
            {
                "resource": f"{origin}/mcp",
                "authorization_servers": [origin],
                "bearer_methods_supported": ["header"],
                "scopes_supported": ["mcp:tools"],
            }
        )

    async def auth_server_metadata(request: Request) -> JSONResponse:
        origin = _public_origin(request)
        return JSONResponse(
            {
                "issuer": origin,
                "authorization_endpoint": f"{origin}/oauth/authorize",
                "token_endpoint": f"{origin}/oauth/token",
                "registration_endpoint": f"{origin}/oauth/register",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "token_endpoint_auth_methods_supported": [
                    "client_secret_post",
                    "client_secret_basic",
                    "none",
                ],
                "code_challenge_methods_supported": ["S256"],
                "scopes_supported": ["mcp:tools"],
            }
        )

    async def register_client(request: Request) -> JSONResponse:
        data = await request.json()
        redirect_uris = data.get("redirect_uris") or []
        if not isinstance(redirect_uris, list) or not redirect_uris:
            return JSONResponse({"error": "invalid_redirect_uri"}, status_code=400)
        client_id = f"dyn_{secrets.token_urlsafe(16)}"
        client_secret = secrets.token_urlsafe(24)
        _DYNAMIC_CLIENTS[client_id] = {
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uris": redirect_uris,
            "static": False,
        }
        return JSONResponse(
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uris": redirect_uris,
                "token_endpoint_auth_method": "client_secret_post",
            },
            status_code=201,
        )

    async def authorize(request: Request):
        if request.method == "GET":
            q = request.query_params
            client_id = q.get("client_id", "").strip()
            redirect_uri = q.get("redirect_uri", "").strip()
            state = q.get("state", "")
            scope = q.get("scope", "mcp:tools")
            code_challenge = q.get("code_challenge", "")
            code_challenge_method = q.get("code_challenge_method", "S256")
        else:
            form = await request.form()
            client_id = str(form.get("client_id", "")).strip()
            redirect_uri = str(form.get("redirect_uri", "")).strip()
            state = str(form.get("state", ""))
            scope = str(form.get("scope", "mcp:tools"))
            code_challenge = str(form.get("code_challenge", ""))
            code_challenge_method = str(form.get("code_challenge_method", "S256"))

        client = _lookup_client(client_id)
        if client is None:
            return JSONResponse({"error": "invalid_client"}, status_code=400)
        if client.get("static"):
            if not _allowed_static_redirect(redirect_uri):
                return JSONResponse({"error": "invalid_redirect_uri"}, status_code=400)
        elif redirect_uri not in client.get("redirect_uris", []):
            return JSONResponse({"error": "invalid_redirect_uri"}, status_code=400)

        if request.method == "GET":
            return _render_login_page(
                client_id=client_id,
                redirect_uri=redirect_uri,
                state=state,
                scope=scope,
                code_challenge=code_challenge,
                code_challenge_method=code_challenge_method,
            )

        form = await request.form()
        username = str(form.get("username", "")).strip()
        password = str(form.get("password", ""))
        api_url = get_api_base_url()

        try:
            tokens = await _authenticate_inventory_user(username, password, api_url)
        except Exception as exc:
            return _render_login_page(
                client_id=client_id,
                redirect_uri=redirect_uri,
                state=state,
                scope=scope,
                code_challenge=code_challenge,
                code_challenge_method=code_challenge_method,
                error=str(exc),
            )

        code = secrets.token_urlsafe(24)
        _AUTH_CODES[code] = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scope,
            "code_challenge": code_challenge,
            "code_challenge_method": code_challenge_method,
            "username": username,
            "django_access": tokens["access"],
            "django_refresh": tokens["refresh"],
            "api_url": api_url,
            "exp": time.time() + 300,
        }
        sep = "&" if "?" in redirect_uri else "?"
        params = {"code": code}
        if state:
            params["state"] = state
        return RedirectResponse(f"{redirect_uri}{sep}{urlencode(params)}", status_code=302)

    async def token_endpoint(request: Request) -> JSONResponse:
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            form = await request.json()
        else:
            raw_form = await request.form()
            form = dict(raw_form)

        grant_type = str(form.get("grant_type", "")).strip()
        client_id, client_secret = _extract_client_credentials(request, form)
        client = _lookup_client(client_id)
        if client is None:
            return JSONResponse({"error": "invalid_client"}, status_code=401)
        expected_secret = client.get("client_secret", "")
        if expected_secret and not hmac.compare_digest(client_secret, expected_secret):
            return JSONResponse({"error": "invalid_client"}, status_code=401)

        if grant_type == "authorization_code":
            code = str(form.get("code", "")).strip()
            redirect_uri = str(form.get("redirect_uri", "")).strip()
            code_verifier = str(form.get("code_verifier", "")).strip()
            record = _AUTH_CODES.pop(code, None)
            if not record or record["exp"] < time.time():
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if record["client_id"] != client_id or record["redirect_uri"] != redirect_uri:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if not _verify_pkce(code_verifier, record["code_challenge"], record["code_challenge_method"]):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            return JSONResponse(
                _issue_tokens(
                    client_id,
                    record["scope"],
                    username=record["username"],
                    django_access=record["django_access"],
                    django_refresh=record["django_refresh"],
                    api_url=record["api_url"],
                )
            )

        if grant_type == "refresh_token":
            refresh_token = str(form.get("refresh_token", "")).strip()
            try:
                payload = jwt.decode(
                    refresh_token, _signing_key(), algorithms=["HS256"], audience="inventory-manager-mcp"
                )
                if payload.get("typ") != "refresh" or payload.get("client_id") != client_id:
                    return JSONResponse({"error": "invalid_grant"}, status_code=400)
            except jwt.PyJWTError:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            return JSONResponse(
                _issue_tokens(
                    client_id,
                    str(payload.get("scope", "mcp:tools")),
                    username=str(payload.get("sub", "")),
                    django_access=str(payload.get("django_access", "")),
                    django_refresh=str(payload.get("django_refresh", "")),
                    api_url=str(payload.get("api_url", get_api_base_url())),
                )
            )

        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    return [
        Route("/.well-known/oauth-protected-resource", protected_resource, methods=["GET"]),
        Route("/.well-known/oauth-protected-resource/mcp", protected_resource, methods=["GET"]),
        Route("/.well-known/oauth-authorization-server", auth_server_metadata, methods=["GET"]),
        Route("/.well-known/openid-configuration", auth_server_metadata, methods=["GET"]),
        Route("/oauth/register", register_client, methods=["POST"]),
        Route("/oauth/authorize", authorize, methods=["GET", "POST"]),
        Route("/oauth/token", token_endpoint, methods=["POST"]),
    ]
