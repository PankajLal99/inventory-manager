"""Persistent MCP tool-call history logger and analytics helper.

Records every MCP tool invocation (HTTP and stdio) to a JSONL file so admins
can inspect what users are asking, which tools are called, where errors or
payload truncations happen, and which tools need improvement.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import threading
from typing import Any

_LOGGER = logging.getLogger("inventory_manager_mcp.history")
_WRITE_LOCK = threading.Lock()
_REPO_ROOT = Path(__file__).resolve().parent.parent

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "cookie",
)
_LARGE_VALUE_LIMIT = 400


def get_history_log_path() -> Path:
    configured = os.environ.get("MCP_HISTORY_LOG_PATH", "").strip()
    if configured:
        return Path(configured)
    return _REPO_ROOT / "logs" / "mcp_tool_history.jsonl"


def is_history_enabled() -> bool:
    return os.environ.get("MCP_HISTORY_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")


def sanitize_value(value: Any, *, key_name: str = "", depth: int = 0) -> Any:
    if depth > 4:
        return "[nested]"
    lower_key = key_name.lower()
    if lower_key and any(frag in lower_key for frag in _SENSITIVE_KEY_FRAGMENTS):
        return "***REDACTED***"
    if isinstance(value, str):
        if len(value) > _LARGE_VALUE_LIMIT:
            return f"{value[:300]}... [truncated {len(value)} chars]"
        return value
    if isinstance(value, dict):
        return {
            str(k): sanitize_value(v, key_name=str(k), depth=depth + 1)
            for k, v in list(value.items())[:40]
        }
    if isinstance(value, (list, tuple)):
        items = [sanitize_value(v, depth=depth + 1) for v in value[:20]]
        if len(value) > 20:
            items.append(f"... [{len(value) - 20} more items]")
        return items
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    text = str(value)
    if len(text) > _LARGE_VALUE_LIMIT:
        return f"{text[:300]}... [truncated {len(text)} chars]"
    return text


def _detect_truncated_and_size(result: Any) -> tuple[bool, int]:
    if result is None:
        return False, 0
    try:
        serialized = json.dumps(result, default=str)
    except Exception:
        serialized = str(result)
    truncated = '"_truncated": true' in serialized or '"_truncated":true' in serialized
    return truncated, len(serialized)


def _rotate_if_needed(path: Path) -> None:
    max_bytes = int(os.environ.get("MCP_HISTORY_MAX_BYTES", str(10 * 1024 * 1024)))
    if max_bytes <= 0 or not path.exists():
        return
    try:
        if path.stat().st_size <= max_bytes:
            return
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        keep_lines = lines[len(lines) // 2 :]
        path.write_text("\n".join(keep_lines) + ("\n" if keep_lines else ""), encoding="utf-8")
    except Exception as exc:
        _LOGGER.debug("Failed to rotate MCP history log: %s", exc)


def record_tool_call(
    *,
    tool_name: str,
    arguments: dict[str, Any] | None,
    duration_ms: float,
    ok: bool,
    error: str | None = None,
    result: Any = None,
    username: str = "",
    client_id: str = "",
    user_agent: str = "",
    transport: str = "stdio",
    tenant_id: str = "",
) -> dict[str, Any] | None:
    """Append a single MCP tool invocation record to the JSONL history log."""
    if not is_history_enabled():
        return None

    truncated, result_chars = _detect_truncated_and_size(result) if ok else (False, 0)
    entry: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "username": username or "service",
        "client_id": client_id or "",
        "tenant_id": tenant_id or "",
        "transport": transport or "stdio",
        "user_agent": (user_agent or "")[:120],
        "tool_name": tool_name,
        "arguments": sanitize_value(arguments or {}),
        "duration_ms": round(float(duration_ms), 1),
        "ok": bool(ok),
        "error": (str(error)[:500] if error else None),
        "truncated": truncated,
        "result_chars": result_chars,
    }

    path = get_history_log_path()
    try:
        with _WRITE_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_needed(path)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, default=str) + "\n")
    except Exception as exc:
        _LOGGER.warning("Unable to write MCP history entry: %s", exc)
    return entry


def _extract_query_hint(entry: dict[str, Any]) -> str | None:
    args = entry.get("arguments")
    if not isinstance(args, dict):
        return None
    for key in ("query", "search", "endpoint", "workflow"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return f"{key}={val.strip()}"
    if isinstance(args.get("calls"), list) and args["calls"]:
        eps = [
            str(c.get("endpoint", "")).strip()
            for c in args["calls"][:5]
            if isinstance(c, dict) and c.get("endpoint")
        ]
        if eps:
            return "batch:" + ",".join(eps)
    return None


def query_tool_history(
    *,
    limit: int = 50,
    tool_name: str = "",
    username: str = "",
    only_errors: bool = False,
    only_truncated: bool = False,
    search: str = "",
    since: str = "",
    tenant_id: str = "",
) -> dict[str, Any]:
    """Read and summarize recorded MCP tool calls (newest first)."""
    path = get_history_log_path()
    safe_limit = max(1, min(int(limit or 50), 200))

    all_entries: list[dict[str, Any]] = []
    if path.exists():
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for raw_line in fh:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                        if isinstance(parsed, dict):
                            all_entries.append(parsed)
                    except ValueError:
                        continue
        except Exception as exc:
            _LOGGER.warning("Unable to read MCP history log: %s", exc)

    tool_filter = tool_name.strip().lower()
    user_filter = username.strip().lower()
    search_filter = search.strip().lower()
    since_filter = since.strip()

    matched: list[dict[str, Any]] = []
    tenant_filter = tenant_id.strip()
    for entry in all_entries:
        if tenant_filter and str(entry.get("tenant_id", "")) != tenant_filter:
            continue
        if tool_filter and tool_filter not in str(entry.get("tool_name", "")).lower():
            continue
        if user_filter and user_filter not in str(entry.get("username", "")).lower():
            continue
        if only_errors and entry.get("ok", True):
            continue
        if only_truncated and not entry.get("truncated", False):
            continue
        if since_filter and str(entry.get("timestamp", "")) < since_filter:
            continue
        if search_filter:
            haystack = json.dumps(
                {
                    "tool_name": entry.get("tool_name"),
                    "username": entry.get("username"),
                    "arguments": entry.get("arguments"),
                    "error": entry.get("error"),
                },
                default=str,
            ).lower()
            if search_filter not in haystack:
                continue
        matched.append(entry)

    # Aggregate stats across matched entries
    tool_stats: dict[str, dict[str, Any]] = {}
    users_counter: Counter[str] = Counter()
    query_counter: Counter[str] = Counter()
    error_count = 0
    truncated_count = 0
    recent_errors: list[dict[str, Any]] = []

    for entry in matched:
        tname = str(entry.get("tool_name") or "unknown")
        stat = tool_stats.setdefault(
            tname,
            {"tool_name": tname, "calls": 0, "errors": 0, "truncated": 0, "_total_ms": 0.0},
        )
        stat["calls"] += 1
        stat["_total_ms"] += float(entry.get("duration_ms") or 0.0)
        if not entry.get("ok", True):
            stat["errors"] += 1
            error_count += 1
        if entry.get("truncated"):
            stat["truncated"] += 1
            truncated_count += 1

        users_counter[str(entry.get("username") or "service")] += 1
        q_hint = _extract_query_hint(entry)
        if q_hint:
            query_counter[q_hint] += 1

    top_tools = []
    for stat in sorted(tool_stats.values(), key=lambda s: (-s["calls"], s["tool_name"]))[:25]:
        avg_ms = round(stat["_total_ms"] / max(1, stat["calls"]), 1)
        top_tools.append(
            {
                "tool_name": stat["tool_name"],
                "calls": stat["calls"],
                "errors": stat["errors"],
                "truncated": stat["truncated"],
                "avg_duration_ms": avg_ms,
            }
        )

    newest_first = list(reversed(matched))
    for entry in newest_first:
        if not entry.get("ok", True):
            recent_errors.append(
                {
                    "timestamp": entry.get("timestamp"),
                    "username": entry.get("username"),
                    "tool_name": entry.get("tool_name"),
                    "arguments": entry.get("arguments"),
                    "error": entry.get("error"),
                }
            )
            if len(recent_errors) >= 10:
                break

    return {
        "log_path": str(path),
        "total_recorded": len(all_entries),
        "matched": len(matched),
        "returned": min(len(newest_first), safe_limit),
        "summary": {
            "error_count": error_count,
            "truncated_count": truncated_count,
            "users": dict(users_counter.most_common(20)),
            "top_tools": top_tools,
            "top_queries": [{"query": q, "count": c} for q, c in query_counter.most_common(20)],
            "recent_errors": recent_errors,
        },
        "entries": newest_first[:safe_limit],
    }
