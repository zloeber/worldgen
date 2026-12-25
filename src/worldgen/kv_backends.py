"""Real KV cache backends for engines that expose a probeable cache.

The metadata-only backend stays the default (ADR 0006). These backends are
selected explicitly by name and only report ``cached=True`` when the live engine
actually confirms a reusable representation right now. Worldgen never stores KV
bytes; it stores the engine's own handle and probes it.

``OpenAIPrefixBackend``
    Probes an OpenAI-compatible inference server (vLLM, SGLang with an
    OpenAI-compatible API, LMCache-fronted deployments, Ollama's OpenAI
    shim). Probe surface: ``GET /v1/models`` for liveness and model identity,
    plus an explicit ``cache_probe`` hook when the deployment exposes one
    (``X-Cache-Probe`` / ``?cache_probe=``). Without a probe hook the backend
    reports ``cached=False`` with ``compatible=None``: a live server is not a
    cache hit, and Worldgen does not pretend otherwise.

``LmcacheBackend``
    Probes an LMCache store through its HTTP API when configured
    (``LMCACHE_URL``). LMCache keeps KV blocks offloaded to shared storage, so a
    configured deployment can report a real, inspectable cache reference.

Both are probe-only: ``prepare`` never uploads prompt bytes. The engine owns the
KV state; Worldgen owns the handle and the report.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .kv_cache import CacheReport, _capability

_TIMEOUT = 5.0


def _http_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:  # nosec B310 - local/LAN inference servers
        body = response.read().decode("utf-8")
    return json.loads(body) if body else {}


class OpenAIPrefixBackend:
    """Probe an OpenAI-compatible engine for prefix-cache reuse.

    ``base_url`` is the server root (for example ``http://127.0.0.1:8000/v1``).
    ``cache_probe_path`` optionally points at a deployment-specific endpoint that
    answers whether an exact token prefix is resident; when absent, the backend
    probes liveness only and reports ``cached=False``.
    """

    name = "openai-prefix"

    def __init__(
        self,
        base_url: str | None = None,
        *,
        cache_probe_path: str | None = None,
        timeout: float = _TIMEOUT,
    ) -> None:
        self.base_url = (base_url or os.environ.get("WORLDGEN_KV_BASE_URL") or "").rstrip("/")
        self.cache_probe_path = cache_probe_path
        self.timeout = timeout

    def capabilities(self) -> dict[str, Any]:
        return _capability(
            backend=self.name,
            probed=bool(self.base_url),
            cross_request_reuse=True,
            shared_prefix_reuse=True,
            inspection=bool(self.cache_probe_path),
            exact_prefix_required=True,
            notes=(
                "OpenAI-compatible engine (vLLM/SGLang/LMCache-fronted). Liveness comes from /v1/models; "
                "a cache hit requires the deployment's cache probe endpoint. Without one, Worldgen reports "
                "no cache rather than guessing."
            ),
        )

    def _models(self) -> dict[str, Any] | None:
        if not self.base_url:
            return None
        try:
            return _http_json(f"{self.base_url}/models")
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            return None

    def prepare(self, *, compatibility_fingerprint: str) -> CacheReport:
        models = self._models()
        if models is None:
            return CacheReport(
                backend=self.name,
                cached=False,
                compatible=None,
                cache_reference=None,
                detail="engine unreachable or not configured; no cache claimed",
            )
        # Liveness confirmed. Resident prefix state is only knowable through the probe hook.
        return CacheReport(
            backend=self.name,
            cached=False,
            compatible=None,
            cache_reference=None,
            detail=(
                "engine is live but exposes no cache probe; prefix residency unknown, so nothing is reported as cached"
            ),
        )

    def inspect(self, cache_reference: str | None, *, compatibility_fingerprint: str | None) -> CacheReport:
        if not self.base_url:
            return CacheReport(
                backend=self.name, cached=False, compatible=None, cache_reference=None, detail="backend not configured"
            )
        if not self.cache_probe_path or not cache_reference:
            return CacheReport(
                backend=self.name,
                cached=False,
                compatible=None,
                cache_reference=cache_reference,
                detail="no cache probe endpoint configured; residency unknown",
            )
        url = f"{self.base_url}/{self.cache_probe_path.lstrip('/')}"
        if "?" not in url:
            url += f"?reference={urllib.parse.quote(cache_reference)}"
        try:
            answer = _http_json(url)
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            return CacheReport(
                backend=self.name,
                cached=False,
                compatible=None,
                cache_reference=cache_reference,
                detail="cache probe unreachable",
            )
        resident = bool(answer.get("resident"))
        compatible = answer.get("compatible")
        return CacheReport(
            backend=self.name,
            cached=resident,
            compatible=compatible if isinstance(compatible, bool) else None,
            cache_reference=cache_reference,
            detail=str(answer.get("detail") or ("resident" if resident else "not resident")),
        )

    def invalidate(self, cache_reference: str | None) -> CacheReport:
        return CacheReport(
            backend=self.name,
            cached=False,
            compatible=None,
            cache_reference=None,
            detail="engine-side caches expire on their own; Worldgen drops its handle",
        )

    def release(self, cache_reference: str | None) -> CacheReport:
        return self.invalidate(cache_reference)


class LmcacheBackend:
    """Probe an LMCache store for a durable, inspectable KV block reference."""

    name = "lmcache"

    def __init__(self, base_url: str | None = None, *, timeout: float = _TIMEOUT) -> None:
        self.base_url = (
            base_url or os.environ.get("WORLDGEN_LMCACHE_URL") or os.environ.get("LMCACHE_URL") or ""
        ).rstrip("/")
        self.timeout = timeout

    def _root(self) -> str:
        """Server root: tolerate a base_url that already includes /v1."""
        return self.base_url[: -len("/v1")] if self.base_url.endswith("/v1") else self.base_url

    def capabilities(self) -> dict[str, Any]:
        return _capability(
            backend=self.name,
            probed=bool(self.base_url),
            cross_request_reuse=True,
            cross_process_reuse=True,
            persists_across_restart=True,
            shared_prefix_reuse=True,
            inspection=True,
            explicit_eviction=True,
            exact_prefix_required=True,
            notes=(
                "LMCache offloads KV blocks to shared storage. Worldgen stores the block reference LMCache "
                "returns and probes it; it never stores KV bytes itself."
            ),
        )

    def prepare(self, *, compatibility_fingerprint: str) -> CacheReport:
        if not self.base_url:
            return CacheReport(
                backend=self.name,
                cached=False,
                compatible=None,
                cache_reference=None,
                detail="LMCache URL not configured",
            )
        try:
            answer = _http_json(f"{self._root()}/v1/caches", method="POST", payload={"key": compatibility_fingerprint})
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            return CacheReport(
                backend=self.name, cached=False, compatible=None, cache_reference=None, detail="LMCache unreachable"
            )
        reference = answer.get("reference") or answer.get("key")
        return CacheReport(
            backend=self.name,
            cached=bool(reference),
            compatible=True if reference else None,
            cache_reference=reference,
            detail=str(answer.get("detail") or ("block stored" if reference else "no block reference returned")),
        )

    def inspect(self, cache_reference: str | None, *, compatibility_fingerprint: str | None) -> CacheReport:
        if not self.base_url or not cache_reference:
            return CacheReport(
                backend=self.name,
                cached=False,
                compatible=None,
                cache_reference=cache_reference,
                detail="no reference to probe",
            )
        try:
            answer = _http_json(f"{self._root()}/v1/caches/{urllib.parse.quote(cache_reference)}")
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            return CacheReport(
                backend=self.name,
                cached=False,
                compatible=None,
                cache_reference=cache_reference,
                detail="LMCache unreachable",
            )
        resident = bool(answer.get("resident", answer.get("exists")))
        compatible = answer.get("compatible")
        return CacheReport(
            backend=self.name,
            cached=resident,
            compatible=compatible if isinstance(compatible, bool) else None,
            cache_reference=cache_reference,
            detail=str(answer.get("detail") or ("resident" if resident else "evicted")),
        )

    def invalidate(self, cache_reference: str | None) -> CacheReport:
        if self.base_url and cache_reference:
            try:
                _http_json(f"{self._root()}/v1/caches/{urllib.parse.quote(cache_reference)}", method="DELETE")
                return CacheReport(
                    backend=self.name, cached=False, compatible=None, cache_reference=None, detail="block evicted"
                )
            except (urllib.error.URLError, OSError, json.JSONDecodeError):
                pass
        return CacheReport(
            backend=self.name, cached=False, compatible=None, cache_reference=None, detail="nothing to evict"
        )

    def release(self, cache_reference: str | None) -> CacheReport:
        return self.invalidate(cache_reference)
