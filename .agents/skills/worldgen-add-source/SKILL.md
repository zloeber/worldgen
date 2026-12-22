---
name: worldgen-add-source
description: Add a new source type adapter to Worldgen — extractor function, registration, tests, docs. Use when extending Worldgen to ingest a new kind of information (API exports, databases, logs, social feeds, etc.).
---

# Worldgen — Adding a Source Adapter

A source adapter turns any information input into `ExtractedObservation` records that feed the Worldgen pipeline. The contract is deliberately minimal: one function, one dict entry, one test file.

## When to use

- Ingesting a new export format (Claude, Gemini, Slack exports, email archives, browser history)
- Wrapping an API (GitHub events, Jira, Grafana snapshots, Prometheus metrics)
- Parsing logs or structured output (JSONL event streams, database dumps)
- Any `<format> → observations` transformation

## The contract

An extractor is a function `Path -> list[ExtractedObservation]`:

```python
from pathlib import Path
from worldgen.adapters import ExtractedObservation

def extract_<source>_observations(source_path: Path) -> list[ExtractedObservation]:
    observations = []
    for item in discover_items(source_path):
        observations.append(
            ExtractedObservation(
                source_reference="<stable-id>",   # unique within source; e.g. "file.json:key"
                observed_at="<ISO-8601 UTC>",     # real timestamp; epoch for static content
                content="<natural language statement>",
                author_role=None,                 # optional: "user" | "assistant" | "system"
                conversation_title=None,          # optional
                code_blocks=[],                   # optional: [{"language": "py", "code": "..."}]
            )
        )
    return observations
```

**Rules:**
- `source_reference` must be deterministic and unique within the source. Use `<path>:<qualifier>` or `<category>/<name>`.
- `observed_at` is the time the fact was observed in the source, not ingestion time. Use `"1970-01-01T00:00:00Z"` for undated/static content.
- `content` is a factual natural-language statement entity extraction can parse. No editorializing.
- Never raise on malformed items — skip them (look at `extract_chatgpt_observations` for the tolerant-walk pattern).

## Steps

### 1. Study an existing adapter

`src/worldgen/adapters.py` — pick the closest pattern:
- **File-tree input** → `extract_markdown_repo_observations`
- **JSON blobs (kubectl-style)** → `extract_kubernetes_observations`
- **Host-organized directory tree** → `extract_ansible_facts_observations`

### 2. Write the extractor

Add to `src/worldgen/adapters.py`. Reuse helpers already there:
- `_walk_export_files()` — zip + directory walk
- `_coerce_utc_datetime()` — timestamp normalization
- `_extract_code_blocks()` — fenced code extraction from text

### 3. Register it

`src/worldgen/ingest.py`, the `extractors` dict in `ingest_source()`:

```python
"my_source": extract_my_source_observations,
```

The CLI accepts the source type as a positional arg: `worldgen ingest <world> my_source <path>`.

### 4. Add fixtures + tests

- Fixture data: `tests/fixtures/my-source/` (small, sanitized, committed)
- Test: `tests/test_my_source.py` — assert on `{obs.source_reference: obs.content}` dicts
- Test idempotence behavior and malformed-input tolerance
- Run `uv run pytest tests/test_my_source.py -v`

### 5. Document it

Add a section to `docs/examples/sources.md`:
- What the source is
- How to obtain/prepare the input
- Ingest command example
- What gets extracted (observation reference formats)

If the source needs a special preparation workflow (like ChatGPT's email-export flow), document the acquisition steps too.

### 6. Ship it

```bash
task prepush        # ruff + 362+ tests + demo drift check
git add -A && git commit -m "feat: add <source> source adapter"
git push -u origin feat/<source>-adapter
gh pr create --title "feat: add <source> source adapter" --body "..."
```

Feature branch + PR to main. Merge publishes nothing (PyPI happens on version tags via the release workflow).

## Design notes

- **No plugin system.** Don't add one until 3+ adapters justify it. The dict entry IS the plugin system.
- **Determinism first.** Same input bytes → same observations. No wall-clock timestamps inside extractors unless they come from the source data.
- **Model interpretation is optional and separate.** Adapters extract raw observations; entity/assertion extraction happens later in the pipeline via LiteLLM. Never call a model inside an adapter.
- **Content hashing handles idempotence.** The ingest layer hashes source bytes; you don't need dedup logic in the adapter.

## Reference

- Full source guide: `docs/examples/sources.md`
- Adapter implementations: `src/worldgen/adapters.py`
- Ingest orchestration: `src/worldgen/ingest.py`
- Fixture pattern: `tests/fixtures/ansible_facts/` + `tests/test_infra_adapters.py`