"""Async HTTP client for calling the Inventory Manager Django REST API."""

from __future__ import annotations

import os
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


def _build_auth_header() -> dict[str, str]:
    service_key = os.environ.get("INVENTORY_MCP_SERVICE_KEY", "").strip()
    if service_key:
        return {"Authorization": f"MCP {service_key}"}
    bearer_token = os.environ.get("INVENTORY_API_TOKEN", "").strip()
    if bearer_token:
        return {"Authorization": f"Bearer {bearer_token}"}
    return {}


def get_api_base_url() -> str:
    base = os.environ.get("INVENTORY_API_URL", "http://127.0.0.1:8000/api/v1").strip()
    return base.rstrip("/")


class InventoryAPIClient:
    """Thin async wrapper around the Inventory Manager REST API."""

    def __init__(self, base_url: str | None = None, timeout: float = 30.0):
        self.base_url = (base_url or get_api_base_url()).rstrip("/")
        self.timeout = timeout

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {
            "Accept": "application/json",
            **_build_auth_header(),
        }
        cleaned_params = (
            {k: v for k, v in params.items() if v is not None and v != ""}
            if params
            else None
        )
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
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

        if response.status_code >= 400:
            detail = (
                data.get("detail")
                or data.get("error")
                or (data if isinstance(data, str) else None)
                or response.text
                or response.reason_phrase
            )
            raise InventoryAPIError(
                f"API {method} {path} failed ({response.status_code}): {detail}",
                status_code=response.status_code,
                payload=data,
            )
        return data

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self.request("GET", path, params=params)

    async def post(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        return await self.request("POST", path, json_body=json_body)

    async def patch(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        return await self.request("PATCH", path, json_body=json_body)

    async def delete(self, path: str) -> Any:
        return await self.request("DELETE", path)
