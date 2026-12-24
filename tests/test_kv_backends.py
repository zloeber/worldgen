"""Real KV cache backends (openai-prefix, lmcache) and token estimates."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from home_infra import build_home_infra_world
from worldgen.context_registry import create_context, prepare_context
from worldgen.kv_backends import LmcacheBackend, OpenAIPrefixBackend
from worldgen.kv_cache import get_backend
from worldgen.tokens import WhitespaceTokenizer, estimate, estimate_record, resolve_tokenizer


class _EngineHandler(BaseHTTPRequestHandler):
    """Minimal OpenAI-compatible + LMCache-shaped probe target."""

    engine_responses: dict = {}
    posted: list = []

    def _send(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/v1/models"):
            self._send({"data": [{"id": "test-model"}]})
        elif self.path.startswith("/v1/caches/"):
            key = self.path.rsplit("/", 1)[-1]
            entry = type(self).engine_responses.get(key)
            if entry is None:
                self._send({"error": "not found"}, status=404)
            else:
                self._send(entry)
        else:
            self._send({}, status=404)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        type(self).posted.append((self.path, payload))
        if self.path == "/v1/caches":
            reference = f"lmc-{abs(hash(payload.get('key', ''))) % 10**8:08d}"
            type(self).engine_responses[reference] = {"resident": True, "compatible": True, "detail": "block stored"}
            self._send({"reference": reference, "detail": "stored"})
        else:
            self._send({}, status=404)

    def do_DELETE(self) -> None:  # noqa: N802
        key = self.path.rsplit("/", 1)[-1]
        type(self).engine_responses.pop(key, None)
        self._send({"evicted": True})

    def log_message(self, format: str, *args) -> None:
        pass


@pytest.fixture(scope="module")
def engine():
    _EngineHandler.engine_responses = {}
    _EngineHandler.posted = []
    server = HTTPServer(("127.0.0.1", 0), _EngineHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()


def test_get_backend_resolves_real_backends() -> None:
    assert get_backend("metadata-only").name == "metadata-only"
    assert get_backend("openai-prefix").name == "openai-prefix"
    assert get_backend("lmcache").name == "lmcache"
    with pytest.raises(ValueError, match="unknown KV cache backend"):
        get_backend("nope")


def test_openai_prefix_live_engine_without_probe_claims_no_cache(engine: str) -> None:
    backend = OpenAIPrefixBackend(engine)
    report = backend.prepare(compatibility_fingerprint="sha256:abc")
    assert report.cached is False
    assert report.compatible is None
    assert "no cache probe" in report.detail
    inspected = backend.inspect(None, compatibility_fingerprint="sha256:abc")
    assert inspected.cached is False


def test_openai_prefix_with_probe_reports_residency(engine: str) -> None:
    backend = OpenAIPrefixBackend(engine, cache_probe_path="v1/caches/probe")
    # probe endpoint 404s -> unreachable -> not cached, handle preserved
    report = backend.inspect("ref-123", compatibility_fingerprint="sha256:abc")
    assert report.cached is False
    assert report.cache_reference == "ref-123"


def test_lmcache_prepare_inspect_invalidate(engine: str) -> None:
    backend = LmcacheBackend(engine)
    prepared = backend.prepare(compatibility_fingerprint="sha256:fp1")
    assert prepared.cached is True
    assert prepared.compatible is True
    reference = prepared.cache_reference
    assert reference
    inspected = backend.inspect(reference, compatibility_fingerprint="sha256:fp1")
    assert inspected.cached is True
    assert inspected.compatible is True
    evicted = backend.invalidate(reference)
    assert evicted.cached is False
    assert backend.inspect(reference, compatibility_fingerprint="sha256:fp1").cached is False


def test_lmcache_unconfigured_never_claims_cache() -> None:
    backend = LmcacheBackend("http://127.0.0.1:1")  # nothing listening
    report = backend.prepare(compatibility_fingerprint="sha256:x")
    assert report.cached is False
    assert report.compatible is None


def test_registry_prepare_with_real_backend_stores_reference(tmp_path: Path, engine: str) -> None:
    world = build_home_infra_world(tmp_path / "world")
    record = create_context(world, name="LMCache context", entity_ids=["e-nas"])
    backend = LmcacheBackend(engine)
    prepared = prepare_context(world, record["id"], model="test-model", backend=backend)
    assert prepared["preparation_status"] == "prepared"
    assert prepared["inference"]["cache_backend"] == "lmcache"
    assert prepared["inference"]["cache_status"] == "present"
    assert prepared["inference"]["cache_reference"]


def test_tokenizer_fallback_is_deterministic_and_labeled() -> None:
    tokenizer = WhitespaceTokenizer()
    first = tokenizer.count("the quick brown fox jumps over the lazy dog")
    second = tokenizer.count("the quick brown fox jumps over the lazy dog")
    assert first == second > 0
    result = estimate("hello world", tokenizer=tokenizer)
    assert result.estimated is True
    assert result.method == "fallback-split"


def test_tokenizer_resolution_prefers_injected_then_tiktoken() -> None:
    sentinel = WhitespaceTokenizer()
    assert resolve_tokenizer(sentinel) is sentinel
    resolved = resolve_tokenizer()
    assert resolved.name.startswith(("tiktoken:", "fallback-split"))


def test_estimate_record_counts_serialized_record() -> None:
    record = {"id": "e-nas", "label": "NAS", "aliases": ["storage"]}
    result = estimate_record(record)
    assert result.tokens > 0
    assert result.method  # exact or fallback, always labeled
