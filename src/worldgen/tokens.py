"""Token-count estimates for budget accounting.

Budget caps need token counts, not character or JSON-length guesses. This module
resolves a tokenizer in priority order:

1. An explicitly supplied tokenizer object (``tokenizer=`` parameter).
2. ``tiktoken`` when installed and the requested encoding is available.
3. A deterministic fallback: a whitespace/punctuation splitter with a
   ``TOKENS_PER_CHAR`` calibration factor. The fallback is an estimate, never a
   claim of exactness, and reports ``estimated: true``.

Every estimate carries the method used so consumers can tell exact from
estimated counts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

# Fallback calibration: average characters per token for English-ish prose and
# JSON-ish structured text. Overridable for tests or world-specific corpora.
TOKENS_PER_CHAR = 0.28

_SPLIT = re.compile(r"\w+|[^\w\s]")


class Tokenizer(Protocol):
    """Anything that can count tokens in a string."""

    name: str

    def count(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class TokenEstimate:
    tokens: int
    method: str
    estimated: bool


class WhitespaceTokenizer:
    """Deterministic fallback splitter: word/punctuation runs, calibrated by chars-per-token."""

    name = "fallback-split"

    def __init__(self, tokens_per_char: float = TOKENS_PER_CHAR) -> None:
        self.tokens_per_char = tokens_per_char

    def count(self, text: str) -> int:
        runs = len(_SPLIT.findall(text))
        calibrated = round(len(text) * self.tokens_per_char)
        # take the larger of the two cheap signals; both are estimates
        return max(runs, calibrated, 0 if not text.strip() else 1)


class TiktokenTokenizer:
    """Exact counts via tiktoken when the encoding is available."""

    def __init__(self, encoding_name: str) -> None:
        import tiktoken

        self._encoding = tiktoken.get_encoding(encoding_name)
        self.name = f"tiktoken:{encoding_name}"

    def count(self, text: str) -> int:
        return len(self._encoding.encode(text, disallowed_special=()))


def resolve_tokenizer(tokenizer: Any | None = None, *, encoding: str = "cl100k_base") -> Tokenizer:
    """Resolve the best available tokenizer. Never raises for a missing tiktoken."""
    if tokenizer is not None and hasattr(tokenizer, "count"):
        return tokenizer  # type: ignore[return-value]
    try:
        return TiktokenTokenizer(encoding)
    except Exception:  # ImportError or unknown encoding: fall back deterministically
        return WhitespaceTokenizer()


def estimate(text: str, tokenizer: Any | None = None, *, encoding: str = "cl100k_base") -> TokenEstimate:
    """Count tokens in ``text`` with the resolved tokenizer and report the method."""
    active = resolve_tokenizer(tokenizer, encoding=encoding)
    count = active.count(text)
    estimated = not active.name.startswith("tiktoken:")
    return TokenEstimate(tokens=count, method=active.name, estimated=estimated)


def estimate_record(
    record: dict[str, Any], tokenizer: Any | None = None, *, encoding: str = "cl100k_base"
) -> TokenEstimate:
    """Token estimate for a JSON-serialized World record (the unit budgets are spent on)."""
    import json

    return estimate(json.dumps(record, sort_keys=True, separators=(",", ":")), tokenizer, encoding=encoding)
