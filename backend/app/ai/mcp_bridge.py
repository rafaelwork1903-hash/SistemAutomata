"""MCP bridge — per-organization Model Context Protocol access.

Server definitions come from an organization's ``mcp`` Integration:
``{"command": ["npx", "-y", "some-mcp-server"], "env": {...}}`` for stdio
servers or ``{"url": "https://..."}`` for streamable-HTTP servers. The
bridge owns one short-lived client session per call (subprocess/HTTP are
external state; isolation and timeouts matter more than pooling here).
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class MCPError(Exception):
    """Base error for MCP bridge failures."""


class MCPNotConfigured(MCPError):
    pass


class MCPUnavailable(MCPError):
    pass


@dataclass(slots=True)
class MCPTool:
    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MCPToolResult:
    content: str
    is_error: bool = False
    raw: Any = None


class MCPBridge:
    """One bridge instance per (org, MCP server) pair."""

    def __init__(self, org_id: str, server_config: dict[str, Any]):
        if not server_config:
            raise MCPNotConfigured("Empty MCP server configuration")
        self.org_id = org_id
        self.server_config = server_config
        self.timeout = settings.mcp_request_timeout_seconds

    # -- public API ---------------------------------------------------------

    async def list_tools(self) -> list[MCPTool]:
        async def _session_ops() -> list[MCPTool]:
            async with self._open_session() as session:
                result = await session.list_tools()
                return [
                    MCPTool(
                        name=tool.name,
                        description=tool.description or "",
                        input_schema=getattr(tool, "inputSchema", {}) or {},
                    )
                    for tool in result.tools
                ]

        return await self._guarded(_session_ops, "list_tools")

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> MCPToolResult:
        async def _session_ops() -> MCPToolResult:
            async with self._open_session() as session:
                result = await session.call_tool(name, arguments or {})
                parts: list[str] = []
                for item in getattr(result, "content", []) or []:
                    text = getattr(item, "text", None)
                    if text is None:
                        text = json.dumps(getattr(item, "model_extra", {}) or {}, default=str)
                    parts.append(str(text))
                return MCPToolResult(
                    content="\n".join(parts),
                    is_error=bool(getattr(result, "isError", False)),
                    raw=result,
                )

        return await self._guarded(_session_ops, f"call_tool:{name}")

    # -- internals ----------------------------------------------------------

    def _open_session(self):
        if self.server_config.get("command"):
            return self._stdio_session()
        if self.server_config.get("url"):
            return self._http_session()
        raise MCPNotConfigured("MCP server config needs 'command' (stdio) or 'url' (HTTP)")

    def _stdio_session(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=self.server_config["command"][0],
            args=list(self.server_config["command"][1:]),
            env=self.server_config.get("env") or None,
        )

        class _Ctx:
            async def __aenter__(_self):
                _self._stdio = stdio_client(params)
                read, write = await _self._stdio.__aenter__()
                _self._session = ClientSession(read, write)
                await _self._session.__aenter__()
                await _self._session.initialize()
                return _self._session

            async def __aexit__(_self, *exc):
                await _self._session.__aexit__(*exc)
                await _self._stdio.__aexit__(*exc)

        return _Ctx()

    def _http_session(self):
        try:
            from mcp import ClientSession
            from mcp.client.streamable_http import streamablehttp_client
        except ImportError as exc:  # pragma: no cover - depends on SDK version
            raise MCPUnavailable("streamable HTTP transport requires mcp>=1.8") from exc

        url = self.server_config["url"]
        headers = self.server_config.get("headers") or {}

        class _Ctx:
            async def __aenter__(_self):
                _self._http = streamablehttp_client(url, headers=headers)
                read, write, _ = await _self._http.__aenter__()
                _self._session = ClientSession(read, write)
                await _self._session.__aenter__()
                await _self._session.initialize()
                return _self._session

            async def __aexit__(_self, *exc):
                await _self._session.__aexit__(*exc)
                await _self._http.__aexit__(*exc)

        return _Ctx()

    async def _guarded(self, operation, label: str):
        try:
            return await asyncio.wait_for(operation(), timeout=self.timeout)
        except TimeoutError as exc:
            raise MCPUnavailable(f"MCP {label} timed out after {self.timeout}s") from exc
        except MCPError:
            raise
        except Exception as exc:
            logger.warning("MCP %s failed: %s", label, exc)
            raise MCPUnavailable(f"MCP {label} failed: {exc}") from exc


class MCPHTTPFallbackBridge(MCPBridge):
    """Minimal JSON-RPC bridge for MCP servers exposed as plain HTTP endpoints."""

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> MCPToolResult:
        url = self.server_config.get("url", "")
        headers = self.server_config.get("headers") or {}
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(url, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            raise MCPUnavailable(f"MCP HTTP call failed: {exc}") from exc
        error = data.get("error")
        if error:
            return MCPToolResult(content=str(error), is_error=True, raw=data)
        return MCPToolResult(content=json.dumps(data.get("result", {}), default=str), raw=data)


__all__ = [
    "MCPBridge",
    "MCPError",
    "MCPHTTPFallbackBridge",
    "MCPNotConfigured",
    "MCPTool",
    "MCPToolResult",
    "MCPUnavailable",
]
