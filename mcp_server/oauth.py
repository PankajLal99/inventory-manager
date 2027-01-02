"""OAuth 2.1 + PKCE + RFC 9728/8414 provider with per-user Inventory Manager login."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import time
import zlib
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

from .client import get_api_base_url

_SUPPORTED_AUTH_METHODS = {"client_secret_post", "client_secret_basic", "none"}
_DYNAMIC_CLIENT_PREFIX = "dyn2_"
# Legacy/fallback in-memory map not relied upon across restarts; kept only for
# single-use replay prevention of authorization codes within a worker.
_USED_AUTH_CODE_JTIS: dict[str, float] = {}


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


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def _derive_client_secret(client_id: str) -> str:
    sig = hmac.new(
        _signing_key().encode("utf-8"),
        f"oauth-client-secret:{client_id}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return _b64u_encode(sig)


def _encode_dynamic_client_id(redirect_uris: list[str], auth_method: str) -> str:
    payload = json.dumps({"r": redirect_uris, "m": auth_method}, separators=(",", ":")).encode("utf-8")
    compressed = zlib.compress(payload, level=9)
    body = _b64u_encode(compressed)
    sig = hmac.new(
        _signing_key().encode("utf-8"),
        f"oauth-dyn-client:{body}".encode("utf-8"),
        hashlib.sha256,
    ).digest()[:16]
    return f"{_DYNAMIC_CLIENT_PREFIX}{body}.{_b64u_encode(sig)}"


def _decode_dynamic_client(client_id: str) -> dict[str, Any] | None:
    if not client_id.startswith(_DYNAMIC_CLIENT_PREFIX):
        return None
    raw = client_id[len(_DYNAMIC_CLIENT_PREFIX):]
    if "." not in raw:
        return None
    body, sig_b64 = raw.rsplit(".", 1)
    expected_sig = hmac.new(
        _signing_key().encode("utf-8"),
        f"oauth-dyn-client:{body}".encode("utf-8"),
        hashlib.sha256,
    ).digest()[:16]
    if not hmac.compare_digest(sig_b64, _b64u_encode(expected_sig)):
        return None
    try:
        data = json.loads(zlib.decompress(_b64u_decode(body)).decode("utf-8"))
    except Exception:
        return None
    redirect_uris = data.get("r")
    auth_method = str(data.get("m") or "client_secret_post")
    if not isinstance(redirect_uris, list) or not redirect_uris:
        return None
    if auth_method not in _SUPPORTED_AUTH_METHODS:
        auth_method = "client_secret_post"
    secret = "" if auth_method == "none" else _derive_client_secret(client_id)
    return {
        "client_id": client_id,
        "client_secret": secret,
        "redirect_uris": redirect_uris,
        "token_endpoint_auth_method": auth_method,
        "static": False,
    }


def _prune_used_auth_codes(now: float) -> None:
    expired = [jti for jti, exp in _USED_AUTH_CODE_JTIS.items() if exp < now]
    for jti in expired:
        _USED_AUTH_CODE_JTIS.pop(jti, None)


def _lookup_client(client_id: str) -> dict[str, Any] | None:
    static_id = os.environ.get("MCP_OAUTH_CLIENT_ID", "").strip()
    static_secret = os.environ.get("MCP_OAUTH_CLIENT_SECRET", "").strip()
    if static_id and hmac.compare_digest(client_id, static_id):
        return {
            "client_id": static_id,
            "client_secret": static_secret,
            "token_endpoint_auth_method": "client_secret_post" if static_secret else "none",
            "static": True,
        }
    return _decode_dynamic_client(client_id)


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


async def _authenticate_inventory_user(
    username: str,
    password: str,
    api_url: str,
    workspace: str = "",
) -> dict[str, str]:
    login_url = f"{api_url.rstrip('/')}/auth/login/"
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    loopback_https = os.environ.get("INVENTORY_LOOPBACK_FORWARDED_HTTPS", "true").strip().lower() == "true"
    if loopback_https and login_url.startswith(("http://127.0.0.1", "http://localhost")):
        headers["X-Forwarded-Proto"] = "https"

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            login_url,
            json={
                "username": username,
                "password": password,
                **({"workspace": workspace} if workspace else {}),
            },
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
    workspace_data = data.get("workspace") or {}
    return {
        "access": access,
        "refresh": refresh,
        "tenant_id": str(workspace_data.get("id") or ""),
    }


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(60, int(raw))
    except ValueError:
        return default


async def _refresh_django_tokens(django_refresh: str, api_url: str) -> dict[str, str] | None:
    if not django_refresh:
        return None
    refresh_url = f"{api_url.rstrip('/')}/auth/refresh/"
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    loopback_https = os.environ.get("INVENTORY_LOOPBACK_FORWARDED_HTTPS", "true").strip().lower() == "true"
    if loopback_https and refresh_url.startswith(("http://127.0.0.1", "http://localhost")):
        headers["X-Forwarded-Proto"] = "https"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(refresh_url, json={"refresh": django_refresh}, headers=headers)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("access"):
                return {
                    "access": str(data["access"]),
                    "refresh": str(data.get("refresh") or django_refresh),
                }
    except Exception:
        pass
    return None


def _issue_tokens(
    client_id: str,
    scope: str,
    *,
    username: str,
    django_access: str,
    django_refresh: str,
    api_url: str,
    tenant_id: str = "",
) -> dict[str, Any]:
    now = int(time.time())
    access_ttl = _env_int("MCP_OAUTH_ACCESS_TTL_SECONDS", 3600 * 24 * 4)
    refresh_ttl = _env_int("MCP_OAUTH_REFRESH_TTL_SECONDS", 3600 * 24 * 30)
    key = _signing_key()
    shared_claims = {
        "sub": username,
        "aud": "inventory-manager-mcp",
        "client_id": client_id,
        "scope": scope,
        "django_access": django_access,
        "django_refresh": django_refresh,
        "api_url": api_url,
        "tenant_id": tenant_id,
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
      <label for="workspace">Workspace slug (optional for the default workspace)</label>
      <input id="workspace" name="workspace" type="text" placeholder="manish-traders">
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
        try:
            data = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid_client_metadata"}, status_code=400)
        if not isinstance(data, dict):
            return JSONResponse({"error": "invalid_client_metadata"}, status_code=400)
        redirect_uris = data.get("redirect_uris") or []
        if not isinstance(redirect_uris, list) or not redirect_uris or not all(
            isinstance(u, str) and u.strip() for u in redirect_uris
        ):
            return JSONResponse({"error": "invalid_redirect_uri"}, status_code=400)
        clean_redirects = [u.strip() for u in redirect_uris]

        requested_method = str(data.get("token_endpoint_auth_method", "client_secret_post")).strip()
        auth_method = (
            requested_method
            if requested_method in _SUPPORTED_AUTH_METHODS
            else "client_secret_post"
        )
        client_id = _encode_dynamic_client_id(clean_redirects, auth_method)
        response_body: dict[str, Any] = {
            "client_id": client_id,
            "client_id_issued_at": int(time.time()),
            "redirect_uris": clean_redirects,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": auth_method,
        }
        if auth_method != "none":
            response_body["client_secret"] = _derive_client_secret(client_id)
            response_body["client_secret_expires_at"] = 0
        return JSONResponse(response_body, status_code=201)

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
        workspace = str(form.get("workspace", "")).strip()
        api_url = get_api_base_url()

        try:
            tokens = await _authenticate_inventory_user(
                username,
                password,
                api_url,
                workspace,
            )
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

        now = int(time.time())
        code = jwt.encode(
            {
                "typ": "auth_code",
                "aud": "inventory-manager-mcp",
                "jti": secrets.token_urlsafe(16),
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "scope": scope,
                "code_challenge": code_challenge,
                "code_challenge_method": code_challenge_method,
                "sub": username,
                "django_access": tokens["access"],
                "django_refresh": tokens["refresh"],
                "api_url": api_url,
                "tenant_id": str(tokens.get("tenant_id", "")),
                "iat": now,
                "exp": now + 300,
            },
            _signing_key(),
            algorithm="HS256",
        )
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
            try:
                record = jwt.decode(
                    code,
                    _signing_key(),
                    algorithms=["HS256"],
                    audience="inventory-manager-mcp",
                )
            except jwt.PyJWTError:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if record.get("typ") != "auth_code":
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            jti = str(record.get("jti", ""))
            now = time.time()
            _prune_used_auth_codes(now)
            if not jti or jti in _USED_AUTH_CODE_JTIS:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if record.get("client_id") != client_id or record.get("redirect_uri") != redirect_uri:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if not _verify_pkce(
                code_verifier,
                str(record.get("code_challenge", "")),
                str(record.get("code_challenge_method", "")),
            ):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            _USED_AUTH_CODE_JTIS[jti] = float(record.get("exp", now + 300))
            return JSONResponse(
                _issue_tokens(
                    client_id,
                    str(record.get("scope", "mcp:tools")),
                    username=str(record.get("sub", "")),
                    django_access=str(record.get("django_access", "")),
                    django_refresh=str(record.get("django_refresh", "")),
                    api_url=str(record.get("api_url", get_api_base_url())),
                    tenant_id=str(record.get("tenant_id", "")),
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
            django_access = str(payload.get("django_access", ""))
            django_refresh = str(payload.get("django_refresh", ""))
            api_url = str(payload.get("api_url", get_api_base_url()))
            refreshed = await _refresh_django_tokens(django_refresh, api_url)
            if refreshed:
                django_access = refreshed["access"]
                django_refresh = refreshed["refresh"]
            return JSONResponse(
                _issue_tokens(
                    client_id,
                    str(payload.get("scope", "mcp:tools")),
                    username=str(payload.get("sub", "")),
                    django_access=django_access,
                    django_refresh=django_refresh,
                    api_url=api_url,
                    tenant_id=str(payload.get("tenant_id", "")),
                )
            )

        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    return [
        Route("/.well-known/oauth-protected-resource", protected_resource, methods=["GET"]),
        Route("/.well-known/oauth-protected-resource/mcp", protected_resource, methods=["GET"]),
        Route("/.well-known/oauth-authorization-server", auth_server_metadata, methods=["GET"]),
        Route("/.well-known/oauth-authorization-server/mcp", auth_server_metadata, methods=["GET"]),
        Route("/.well-known/openid-configuration", auth_server_metadata, methods=["GET"]),
        Route("/.well-known/openid-configuration/mcp", auth_server_metadata, methods=["GET"]),
        Route("/oauth/register", register_client, methods=["POST"]),
        Route("/oauth/authorize", authorize, methods=["GET", "POST"]),
        Route("/oauth/token", token_endpoint, methods=["POST"]),
    ]
