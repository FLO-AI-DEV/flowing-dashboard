"""Shared copy of the sheet reads in Upstash Redis, so a server that has just started (Vercel starts them often) opens
with the last data any server read instead of waiting 10+ seconds on Google.

On only when the Upstash variables are set (KV_REST_API_URL / KV_REST_API_TOKEN, which the Vercel Marketplace sets, or
UPSTASH_REDIS_REST_URL / UPSTASH_REDIS_REST_TOKEN). Reads and writes go over Upstash's REST API with `requests`.
Values are zlib-compressed JSON. Any Redis trouble is logged and ignored: the dashboard then reads Google as before.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import requests

log = logging.getLogger(__name__)

PREFIX = "flo:1:"
KEEP_SECONDS = 2 * 24 * 3600     # Redis forgets a copy nobody has refreshed for two days
REWRITE_SECONDS = 15 * 60        # an unchanged copy is re-written (new "read at" time) at most this often
TIMEOUT = 4.0


def _name(key) -> str:
    return PREFIX + hashlib.sha1(json.dumps(key, default=str).encode()).hexdigest()


class SharedCache:
    def __init__(self, url: str, token: str, session=None):
        self.url = url.rstrip("/")
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}"})
        self._written: dict[str, tuple[str, float]] = {}     # name -> (digest, when) of this server's last write
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=2)
        self._pending: list = []

    @classmethod
    def from_env(cls) -> "SharedCache | None":
        url = os.getenv("KV_REST_API_URL", "").strip() or os.getenv("UPSTASH_REDIS_REST_URL", "").strip()
        token = os.getenv("KV_REST_API_TOKEN", "").strip() or os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
        if not url or not token or os.getenv("SHARED_CACHE", "on").strip().lower() in ("off", "0", "false", "no"):
            return None
        return cls(url, token)

    def _cmd(self, *args):
        r = self.session.post(self.url, json=list(args), timeout=TIMEOUT)
        r.raise_for_status()
        return r.json().get("result")

    def get(self, key) -> tuple[float, object] | None:
        """(read at, value) of the shared copy, or None."""
        try:
            raw = self._cmd("GET", _name(key))
            if not raw:
                return None
            doc = json.loads(zlib.decompress(base64.b64decode(raw)))
            return float(doc["t"]), doc["v"]
        except Exception as e:  # noqa: BLE001 - the shared copy is only a shortcut
            log.warning("shared cache read failed: %s", type(e).__name__)
            return None

    def put(self, key, fetched_at: float, value, digest: str = "", keep: int | None = None):
        """Saves in the background. Skipped when this server wrote the same data a short while ago."""
        name = _name(key)
        try:
            body = json.dumps({"t": fetched_at, "v": value}, separators=(",", ":"), default=str)
        except Exception:  # noqa: BLE001
            return
        digest = digest or hashlib.sha1(body[body.index(',"v":'):].encode()).hexdigest()[:12]
        with self._lock:
            last = self._written.get(name)
            if last and last[0] == digest and time.time() - last[1] < REWRITE_SECONDS:
                return
            self._written[name] = (digest, time.time())

        def run():
            try:
                self._cmd("SET", name, base64.b64encode(zlib.compress(body.encode(), 6)).decode(), "EX", int(keep or KEEP_SECONDS))
            except Exception as e:  # noqa: BLE001
                log.warning("shared cache write failed: %s", type(e).__name__)
                with self._lock:
                    self._written.pop(name, None)
        fut = self._pool.submit(run)
        with self._lock:
            self._pending = [f for f in self._pending if not f.done()] + [fut]

    def claim(self, key, seconds: int) -> bool:
        """True for the one server that gets the key first (SET NX): used so only one server reads Easy Trade at a
        time. When Redis cannot be reached, every server may go ahead."""
        try:
            return self._cmd("SET", _name(("claim", key)), "1", "NX", "EX", int(seconds)) == "OK"
        except Exception as e:  # noqa: BLE001
            log.warning("shared cache claim failed: %s", type(e).__name__)
            return True

    def hold(self, key, seconds: int):
        """Keeps a claim taken for `seconds` from now (after a failed Easy Trade read: no server retries before then)."""
        try:
            self._cmd("SET", _name(("claim", key)), "1", "EX", int(seconds))
        except Exception as e:  # noqa: BLE001
            log.warning("shared cache hold failed: %s", type(e).__name__)

    def flush(self, timeout: float = 30.0):
        """Waits for the writes still under way (the warm-up call does, so Vercel does not pause the server mid-write)."""
        with self._lock:
            pending = list(self._pending)
        end = time.time() + timeout
        for f in pending:
            try:
                f.result(timeout=max(0.0, end - time.time()))
            except Exception:  # noqa: BLE001
                pass
