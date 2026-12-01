"""Thin HTTP client for anonymous Shop MCP (stateless MCP protocol 2026-07-28).

Guardrails (see design doc):
- one honest client name, no accounts or keys, no IP rotation or disguise
- minimum spacing between calls
- honour 429 / Retry-After; a second refusal or any 401/403 stops the run
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import httpx

PROTOCOL_VERSION = "2026-07-28"
ENDPOINT = "https://mcp.shop.com/"
CLIENT_INFO = {"name": "mcp-analyzer-poc", "version": "0.1"}
US_CONTEXT = {"address_country": "US", "currency": "USD", "language": "en-US"}
MAX_LIMIT = 50


class Blocked(RuntimeError):
    """Raised when the server refuses us. The run must stop, not retry around it."""


class McpError(RuntimeError):
    pass


@dataclass
class ShopMcpClient:
    endpoint: str = ENDPOINT
    min_interval_s: float = 20.0
    max_retry_after_s: float = 600.0
    timeout_s: float = 30.0
    http: httpx.Client | None = None
    sleep: callable = time.sleep
    clock: callable = time.monotonic
    _last_call: float | None = field(default=None, init=False)
    _id: int = field(default=0, init=False)

    def __post_init__(self):
        if self.http is None:
            self.http = httpx.Client(timeout=self.timeout_s)

    def _pace(self):
        if self._last_call is not None:
            wait = self.min_interval_s - (self.clock() - self._last_call)
            if wait > 0:
                self.sleep(wait)

    def _post(self, method: str, params: dict, name: str | None = None) -> dict:
        self._id += 1
        params = dict(params)
        params["_meta"] = {
            "io.modelcontextprotocol/protocolVersion": PROTOCOL_VERSION,
            "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": CLIENT_INFO,
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
            "Mcp-Method": method,
        }
        if name:
            headers["Mcp-Name"] = name
        body = {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}

        retried = False
        while True:
            self._pace()
            self._last_call = self.clock()
            resp = self.http.post(self.endpoint, headers=headers, json=body)
            if resp.status_code == 429:
                if retried:
                    raise Blocked("429 twice in a row; stopping the run")
                ra = _retry_after(resp.headers.get("Retry-After"))
                if ra is None or ra > self.max_retry_after_s:
                    raise Blocked(f"429 with Retry-After={resp.headers.get('Retry-After')!r}; stopping")
                self.sleep(ra)
                retried = True
                continue
            if resp.status_code in (401, 403):
                raise Blocked(f"HTTP {resp.status_code}; stopping the run")
            if resp.status_code >= 400:
                raise McpError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            return _parse(resp)

    def search_catalog(self, query: str, limit: int = MAX_LIMIT) -> dict:
        args = {"catalog": {
            "query": query,
            "context": US_CONTEXT,
            "filters": {"ships_to": {"country": "US"}},
            "pagination": {"limit": min(limit, MAX_LIMIT)},
        }}
        result = self._post("tools/call", {"name": "search_catalog", "arguments": args},
                            name="search_catalog")
        if result.get("isError"):
            raise McpError(f"tool error: {json.dumps(result)[:300]}")
        if "structuredContent" in result:
            return result["structuredContent"]
        return json.loads(result["content"][0]["text"])


def _retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None  # HTTP-date form: treat as "don't know", stop


def _parse(resp: httpx.Response) -> dict:
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        msg = None
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                msg = json.loads(line[5:].strip())
        if msg is None:
            raise McpError("empty event stream")
    else:
        msg = resp.json()
    if "error" in msg:
        raise McpError(f"JSON-RPC error: {msg['error']}")
    return msg["result"]
