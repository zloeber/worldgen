"""Inference KV cache backends.

Worldgen does not own KV state. A backend reports whether a reusable computational
representation exists right now. The metadata-only backend is the default: it never
stores a cache and never reports one as present.

Surveyed entries in ``CAPABILITY_MATRIX`` describe public behavior. They are not live
probes and they are not implementations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

CAPABILITY_FIELDS = (
    "cross_request_reuse",
    "cross_session_reuse",
    "cross_process_reuse",
    "persists_across_restart",
    "explicit_cache_identity",
    "shared_prefix_reuse",
    "inspection",
    "explicit_eviction",
    "exact_prefix_required",
)


@dataclass(frozen=True, slots=True)
class CacheReport:
    """Live backend observation. ``cached`` is true only when bytes are reusable or still resident."""

    backend: str
    cached: bool
    compatible: bool | None
    cache_reference: str | None
    detail: str


class KVCacheBackend(Protocol):
    name: str

    def capabilities(self) -> dict[str, Any]: ...

    def prepare(self, *, compatibility_fingerprint: str) -> CacheReport: ...

    def inspect(self, cache_reference: str | None, *, compatibility_fingerprint: str | None) -> CacheReport: ...

    def invalidate(self, cache_reference: str | None) -> CacheReport: ...

    def release(self, cache_reference: str | None) -> CacheReport: ...


def _capability(
    *,
    backend: str,
    probed: bool,
    notes: str,
    cross_request_reuse: bool = False,
    cross_session_reuse: bool = False,
    cross_process_reuse: bool = False,
    persists_across_restart: bool = False,
    explicit_cache_identity: bool = False,
    shared_prefix_reuse: bool = False,
    inspection: bool = False,
    explicit_eviction: bool = False,
    exact_prefix_required: bool | None = None,
) -> dict[str, Any]:
    return {
        "backend": backend,
        "probed": probed,
        "notes": notes,
        "cross_request_reuse": cross_request_reuse,
        "cross_session_reuse": cross_session_reuse,
        "cross_process_reuse": cross_process_reuse,
        "persists_across_restart": persists_across_restart,
        "explicit_cache_identity": explicit_cache_identity,
        "shared_prefix_reuse": shared_prefix_reuse,
        "inspection": inspection,
        "explicit_eviction": explicit_eviction,
        "exact_prefix_required": exact_prefix_required,
    }


class MetadataOnlyBackend:
    """Registry bookkeeping with no KV store behind it."""

    name = "metadata-only"

    def capabilities(self) -> dict[str, Any]:
        return _capability(
            backend=self.name,
            probed=True,
            inspection=True,
            notes="Records context metadata only. Never retains or reports a KV cache.",
        )

    def prepare(self, *, compatibility_fingerprint: str) -> CacheReport:
        del compatibility_fingerprint
        return CacheReport(
            backend=self.name,
            cached=False,
            compatible=None,
            cache_reference=None,
            detail="metadata-only backend does not retain KV state",
        )

    def inspect(self, cache_reference: str | None, *, compatibility_fingerprint: str | None) -> CacheReport:
        del cache_reference, compatibility_fingerprint
        return CacheReport(
            backend=self.name,
            cached=False,
            compatible=None,
            cache_reference=None,
            detail="metadata-only backend does not retain KV state",
        )

    def invalidate(self, cache_reference: str | None) -> CacheReport:
        del cache_reference
        return self.inspect(None, compatibility_fingerprint=None)

    def release(self, cache_reference: str | None) -> CacheReport:
        return self.invalidate(cache_reference)


# Public documentation survey. ``probed`` is false: nothing here was contacted.
CAPABILITY_MATRIX: dict[str, dict[str, Any]] = {
    "vllm-prefix": _capability(
        backend="vllm-prefix",
        probed=False,
        cross_request_reuse=True,
        shared_prefix_reuse=True,
        inspection=True,
        exact_prefix_required=True,
        notes=(
            "vLLM automatic prefix caching reuses token-block hashes inside a running engine. "
            "Reuse is exact-prefix only. There is no durable Worldgen cache handle, and the cache "
            "does not survive a process restart unless a separate offload layer is configured."
        ),
    ),
    "sglang-radix": _capability(
        backend="sglang-radix",
        probed=False,
        cross_request_reuse=True,
        shared_prefix_reuse=True,
        inspection=True,
        exact_prefix_required=True,
        notes=(
            "SGLang RadixAttention keeps a radix tree of shared prefixes in the server process. "
            "Branches that share a token prefix can reuse those blocks. The tree is not a portable "
            "cache reference and is dropped when the process exits."
        ),
    ),
    "lmcache": _capability(
        backend="lmcache",
        probed=False,
        cross_request_reuse=True,
        cross_process_reuse=True,
        persists_across_restart=True,
        shared_prefix_reuse=True,
        inspection=True,
        explicit_eviction=True,
        exact_prefix_required=True,
        notes=(
            "LMCache can offload KV blocks to shared storage, so a configured deployment may reuse "
            "them across processes and restarts. Identity is still the token and model key, not a "
            "Worldgen context id. Exact prefix matching still applies."
        ),
    ),
    "ollama": _capability(
        backend="ollama",
        probed=False,
        cross_request_reuse=True,
        exact_prefix_required=True,
        notes=(
            "Ollama can reuse a prompt prefix while a model stays loaded. It does not expose a "
            "cache reference Worldgen can store, inspect, or restore after the runner drops the model."
        ),
    ),
    "provider-prompt-cache": _capability(
        backend="provider-prompt-cache",
        probed=False,
        cross_request_reuse=True,
        cross_session_reuse=True,
        shared_prefix_reuse=True,
        exact_prefix_required=True,
        notes=(
            "Provider prompt caches (for example Anthropic cache breakpoints or OpenAI automatic "
            "prefix caching) may reuse an exact prefix inside the provider's TTL. Worldgen cannot "
            "inspect the KV bytes or hold a portable cache reference. The provider is not the "
            "source of World knowledge."
        ),
    ),
}


def get_backend(name: str | KVCacheBackend = "metadata-only") -> KVCacheBackend:
    """Resolve a KV cache backend by name.

    ``metadata-only`` (default) never claims a cache. ``openai-prefix`` and
    ``lmcache`` are real probeable backends (see ``kv_backends.py``); they read
    their endpoints from ``WORLDGEN_KV_BASE_URL`` / ``WORLDGEN_LMCACHE_URL`` or
    explicit constructor arguments. A duck-typed backend instance (anything with
    the ``KVCacheBackend`` surface) passes through unchanged — useful for test
    doubles and caller-provided engines. ``register_backend`` adds named
    backends (including test doubles recorded in manifests).
    """
    if not isinstance(name, str):
        required = ("name", "capabilities", "prepare", "inspect", "invalidate", "release")
        missing = [attr for attr in required if not hasattr(name, attr)]
        if missing:
            raise ValueError(f"backend object is missing the KVCacheBackend surface: {missing}")
        return name  # type: ignore[return-value]
    if name == MetadataOnlyBackend.name:
        return MetadataOnlyBackend()
    if name == "openai-prefix":
        from .kv_backends import OpenAIPrefixBackend

        return OpenAIPrefixBackend()
    if name == "lmcache":
        from .kv_backends import LmcacheBackend

        return LmcacheBackend()
    if name in _REGISTERED_BACKENDS:
        return _REGISTERED_BACKENDS[name]
    known = ", ".join(
        dict.fromkeys(["metadata-only", "openai-prefix", "lmcache", *CAPABILITY_MATRIX, *_REGISTERED_BACKENDS])
    )
    raise ValueError(f"unknown KV cache backend: {name}. Known names: {known}.")


_REGISTERED_BACKENDS: dict[str, KVCacheBackend] = {}


def register_backend(backend: KVCacheBackend) -> None:
    """Register a named backend instance (test doubles, caller-provided engines)."""
    _REGISTERED_BACKENDS[backend.name] = backend
