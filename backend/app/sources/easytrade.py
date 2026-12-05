"""Easy Trade (the office ERP) - read-only, through the CRM's MCP tunnel.

The tunnel is an MCP server over Streamable HTTP (JSON-RPC 2.0) with three tools: list_tables, describe_table and
run_query (one SELECT, at most 1,000 rows, 30 s). It has a monthly request limit, so the inventory report reads it in
a handful of queries that pack thousands of rows into one text value (see dashboards/inventory.py), and only every
INVENTORY_REFRESH_MIN minutes.

Settings (backend/.env or Vercel): ETRADE_MCP_URL, ETRADE_MCP_TOKEN (never commit the token).
"""
from __future__ import annotations

import itertools
import json
import os
import threading

import requests

PROTOCOL = "2025-03-26"


class EasyTradeError(Exception):
    pass


class EasyTradeMCP:
    def __init__(self, url: str, token: str, timeout: float = 45.0, session=None):
        self.url = url
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "ngrok-skip-browser-warning": "1",          # ngrok's free plan shows a warning page to browsers otherwise
        })
        self._sid: str | None = None
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self.calls = 0                                 # tool calls made by this server (they count towards the limit)

    @classmethod
    def from_env(cls) -> "EasyTradeMCP | None":
        url = os.getenv("ETRADE_MCP_URL", "").strip()
        token = os.getenv("ETRADE_MCP_TOKEN", "").strip()
        return cls(url, token) if url and token else None

    # -- JSON-RPC over Streamable HTTP --------------------------------------------------------------------------
    def _post(self, payload: dict, expect_reply: bool = True) -> dict | None:
        headers = {"Mcp-Session-Id": self._sid} if self._sid else {}
        try:
            r = self.session.post(self.url, data=json.dumps(payload), headers=headers, timeout=self.timeout)
        except requests.RequestException as e:
            raise EasyTradeError(f"Easy Trade could not be reached ({type(e).__name__}).") from e
        if r.status_code in (401, 403):
            raise EasyTradeError("Easy Trade refused the token (check ETRADE_MCP_TOKEN).")
        if r.status_code == 404 and self._sid:
            self._sid = None                           # the tunnel restarted: the session is gone
            raise _SessionLost()
        if r.status_code == 429:
            raise EasyTradeError("Easy Trade's request limit was reached.")
        if r.status_code >= 400:
            raise EasyTradeError(f"Easy Trade answered {r.status_code}.")
        sid = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id")
        if sid:
            self._sid = sid
        if not expect_reply:
            return None
        ctype = r.headers.get("Content-Type", "")
        if "text/event-stream" in ctype:
            msg = None
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    try:
                        doc = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    if doc.get("id") == payload.get("id"):
                        msg = doc
            if msg is None:
                raise EasyTradeError("Easy Trade sent no answer.")
            return msg
        try:
            return r.json()
        except ValueError as e:
            raise EasyTradeError("Easy Trade sent an answer that is not JSON.") from e

    def _rpc(self, method: str, params: dict) -> dict:
        msg = self._post({"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params})
        if "error" in msg:
            raise EasyTradeError(f"Easy Trade: {msg['error'].get('message', 'error')}")
        return msg.get("result", {})

    def _open(self):
        self._rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                 "clientInfo": {"name": "flo-wing-dashboard", "version": "1"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_reply=False)

    def call(self, tool: str, args: dict) -> str:
        """Calls one tool and returns its text answer. Opens (or re-opens) the MCP session as needed."""
        content, is_error = self.call_content(tool, args)
        text = "".join(c.get("text", "") for c in content if c.get("type") == "text")
        if is_error:
            raise EasyTradeError(f"Easy Trade: {text[:300]}")
        return text

    def call_content(self, tool: str, args: dict) -> tuple[list[dict], bool]:
        """Calls one tool and returns its content items (text and images) and whether it reported an error."""
        with self._lock:
            for attempt in range(2):
                try:
                    if self._sid is None:
                        self._open()
                    self.calls += 1
                    res = self._rpc("tools/call", {"name": tool, "arguments": args})
                    break
                except _SessionLost:
                    if attempt:
                        raise EasyTradeError("Easy Trade keeps dropping the session.")
        return list(res.get("content") or []), bool(res.get("isError"))

    def photos(self, design_ids: list[int], size: str = "medium") -> dict[int, tuple[bytes, str] | None]:
        """Photos of up to 10 designs: id -> (image bytes, mime type), or None when Easy Trade has no photo."""
        import base64
        import re
        content, is_error = self.call_content("get_design_photos", {"designs": [str(i) for i in design_ids], "size": size})
        if is_error:
            text = " ".join(c.get("text", "") for c in content if c.get("type") == "text")
            raise EasyTradeError(f"Easy Trade: {text[:300]}")
        out: dict[int, tuple[bytes, str] | None] = {int(i): None for i in design_ids}
        current = None
        for c in content:
            if c.get("type") == "text":
                m = re.match(r"\s*ID\s+(\d+)", c.get("text", ""))
                current = int(m.group(1)) if m else current
            elif c.get("type") == "image" and current is not None and c.get("data"):
                try:
                    out[current] = (base64.b64decode(c["data"]), c.get("mimeType") or "image/jpeg")
                except ValueError:
                    pass
                current = None
        return out

    def query(self, sql: str) -> list[dict]:
        """Rows of one read-only SELECT."""
        text = self.call("run_query", {"sql": sql})
        doc = json.loads(text)
        if isinstance(doc, dict) and "result" in doc and isinstance(doc["result"], str):    # some servers wrap twice
            doc = json.loads(doc["result"])
        if isinstance(doc, dict) and "error" in doc:
            raise EasyTradeError(f"Easy Trade: {str(doc['error'])[:300]}")
        rows = doc.get("rows") if isinstance(doc, dict) else doc
        if rows is None:
            raise EasyTradeError("Easy Trade's answer had no rows.")
        return rows


class _SessionLost(Exception):
    pass
