"""Async HTTP client for calling the Inventory Manager Django REST API."""

from __future__ import annotations

import contextvars
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx

try:
    from dotenv import load_dotenv

    _REPO_ROOT = Path(__file__).resolve().parent.parent
    load_dotenv(_REPO_ROOT / ".env")
except ImportError:
    pass


class InventoryAPIError(RuntimeError):
    """Raised when the Inventory Manager API returns an error or is unreachable."""

    def __init__(self, message: str, status_code: int | None = None, payload: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


_USER_AUTH_CTX: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar(
    "mcp_user_auth_ctx", default=None
)


def set_request_auth_context(ctx: dict[str, str] | None) -> contextvars.Token[dict[str, str] | None]:
    return _USER_AUTH_CTX.set(ctx)


def get_request_auth_context() -> dict[str, str] | None:
    return _USER_AUTH_CTX.get()


def reset_request_auth_context(token: contextvars.Token[dict[str, str] | None]) -> None:
    _USER_AUTH_CTX.reset(token)


def _build_auth_header() -> dict[str, str]:
    ctx = _USER_AUTH_CTX.get()
    if ctx and ctx.get("django_access"):
        return {"Authorization": f"Bearer {ctx['django_access']}"}
    service_key = os.environ.get("INVENTORY_MCP_SERVICE_KEY", "").strip()
    if service_key:
        return {"Authorization": f"MCP {service_key}"}
    bearer_token = os.environ.get("INVENTORY_API_TOKEN", "").strip()
    if bearer_token:
        return {"Authorization": f"Bearer {bearer_token}"}
    return {}


def get_api_base_url() -> str:
    ctx = _USER_AUTH_CTX.get()
    if ctx and ctx.get("api_url"):
        return ctx["api_url"].strip().rstrip("/")
    base = os.environ.get("INVENTORY_API_URL", "http://127.0.0.1:8000/api/v1").strip()
    return base.rstrip("/")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(0.0, float(raw))
    except ValueError:
        return default


def _trim_payload(
    data: Any,
    *,
    max_items: int | None = None,
    max_chars: int | None = None,
) -> Any:
    """Cap large lists and oversized JSON payloads for fast MCP responses."""
    resolved_max_items = max_items if max_items is not None else _env_int("MCP_MAX_LIST_ITEMS", 50)
    resolved_max_chars = max_chars if max_chars is not None else _env_int("MCP_MAX_RESPONSE_CHARS", 32000)

    if isinstance(data, list) and len(data) > resolved_max_items:
        data = {
            "results": data[:resolved_max_items],
            "_truncated": True,
            "_total_items": len(data),
            "_returned_items": resolved_max_items,
            "_hint": "Narrow results using search, page/page_size, or date filters.",
        }
    elif isinstance(data, dict) and isinstance(data.get("results"), list) and len(data["results"]) > resolved_max_items:
        total = len(data["results"])
        data = {
            **data,
            "results": data["results"][:resolved_max_items],
            "_truncated": True,
            "_total_items": total,
            "_returned_items": resolved_max_items,
            "_hint": "Narrow results using search, page/page_size, or date filters.",
        }

    serialized = json.dumps(data, default=str)
    if len(serialized) > resolved_max_chars:
        return {
            "_truncated": True,
            "_total_chars": len(serialized),
            "_max_chars": resolved_max_chars,
            "_hint": "Response exceeded MCP size limit; narrow query with filters, smaller page_size, or date range.",
            "preview": serialized[: resolved_max_chars - 512],
        }
    return data


class InventoryAPIClient:
    """Thin async wrapper around the Inventory Manager REST API with pooling & limits."""

    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        self.base_url = (base_url or get_api_base_url()).rstrip("/")
        self.timeout = timeout if timeout is not None else _env_float("MCP_API_TIMEOUT", 15.0)
        self._http: httpx.AsyncClient | None = None
        self._get_cache: dict[str, tuple[float, Any]] = {}

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=5.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._http

    async def _try_refresh_user_token(self, base_url: str) -> bool:
        ctx = _USER_AUTH_CTX.get()
        if not ctx or not ctx.get("django_refresh"):
            return False
        refresh_url = f"{base_url}/auth/refresh/"
        headers = {"Accept": "application/json"}
        loopback_https = os.environ.get("INVENTORY_LOOPBACK_FORWARDED_HTTPS", "true").strip().lower() == "true"
        if loopback_https and refresh_url.startswith(("http://127.0.0.1", "http://localhost")):
            headers["X-Forwarded-Proto"] = "https"
        try:
            resp = await self._get_http().post(
                refresh_url,
                json={"refresh": ctx["django_refresh"]},
                headers=headers,
            )
            if resp.status_code == 200:
                payload = resp.json()
                if payload.get("access"):
                    ctx["django_access"] = payload["access"]
                    if payload.get("refresh"):
                        ctx["django_refresh"] = payload["refresh"]
                    return True
        except Exception:
            pass
        return False

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        max_items: int | None = None,
        max_chars: int | None = None,
    ) -> Any:
        base_url = get_api_base_url()
        url = f"{base_url}/{path.lstrip('/')}"
        headers = {
            "Accept": "application/json",
            **_build_auth_header(),
        }
        loopback_https = os.environ.get("INVENTORY_LOOPBACK_FORWARDED_HTTPS", "true").strip().lower() == "true"
        if loopback_https and url.startswith(("http://127.0.0.1", "http://localhost")):
            headers["X-Forwarded-Proto"] = "https"
        cleaned_params = (
            {k: v for k, v in params.items() if v is not None and v != ""}
            if params
            else None
        )

        cache_ttl = _env_float("MCP_GET_CACHE_TTL", 5.0)
        cache_key = ""
        auth_scope = headers.get("Authorization", "")[-16:]
        if method == "GET" and cache_ttl > 0:
            cache_key = f"{auth_scope}:{url}?{json.dumps(cleaned_params, sort_keys=True, default=str)}:{max_items}:{max_chars}"
            cached = self._get_cache.get(cache_key)
            if cached and (time.monotonic() - cached[0]) < cache_ttl:
                return cached[1]
        elif method != "GET":
            self._get_cache.clear()

        try:
            client = self._get_http()
            response = await client.request(
                method,
                url,
                params=cleaned_params,
                json=json_body,
                headers=headers,
            )
            if response.status_code == 401 and await self._try_refresh_user_token(base_url):
                headers.update(_build_auth_header())
                response = await client.request(
                    method,
                    url,
                    params=cleaned_params,
                    json=json_body,
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise InventoryAPIError(f"Cannot reach Inventory API at {url}: {exc}") from exc

        try:
            data = response.json() if response.content else {}
        except ValueError:
            data = {"raw": response.text}

        if response.status_code >= 300:
            detail = (
                data.get("detail")
                or data.get("error")
                or (data if isinstance(data, str) else None)
                or response.headers.get("location")
                or response.text
                or response.reason_phrase
            )
            raise InventoryAPIError(
                f"API {method} {path} failed ({response.status_code}): {detail}",
                status_code=response.status_code,
                payload=data,
            )

        trimmed = _trim_payload(data, max_items=max_items, max_chars=max_chars)
        if cache_key and cache_ttl > 0:
            if len(self._get_cache) > 128:
                self._get_cache.clear()
            self._get_cache[cache_key] = (time.monotonic(), trimmed)
        return trimmed

    async def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        max_items: int | None = None,
        max_chars: int | None = None,
    ) -> Any:
        return await self.request("GET", path, params=params, max_items=max_items, max_chars=max_chars)

    async def post(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        return await self.request("POST", path, json_body=json_body)

    async def patch(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        return await self.request("PATCH", path, json_body=json_body)

    async def delete(self, path: str) -> Any:
        return await self.request("DELETE", path)
