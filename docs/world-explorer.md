# World Explorer

Status: **implemented** (local, optional). Design: `docs/superpowers/specs/2026-11-29-world-explorer-design.md`. Plan: `docs/superpowers/plans/2026-11-29-world-explorer.md`.

The Explorer is a local web UI over a World Package. It reads the same canonical files and calls the same services as the CLI. There is no second persistence layer, no database of its own, and no account or network dependency.

## Install and start

The Explorer needs the optional `explorer` extra (Starlette, Jinja2, uvicorn, httpx).

```bash
uv sync --extra explorer          # or: pip install 'worldgen[explorer]'
uv run worldgen explore-ui ./demo-world
uv run worldgen explore-ui ./demo-world --port 9000 --open
```

| Option | Default | Notes |
| --- | --- | --- |
| `PATH` | required | A World Package directory (must contain `world.json`). |
| `--host` | `127.0.0.1` | Loopback only by default. The Explorer has no authentication; do not bind a public interface unless you accept that. |
| `--port` | `8765` | |
| `--open/--no-open` | `--no-open` | Open the default browser shortly after start. |

Without the extra, the command exits with a message naming `pip install 'worldgen[explorer]'` / `uv sync --extra explorer`. `worldgen explore` (the index query command: `summary`, `assertions`, `proposals`) is a separate command and is unchanged.

## Pages

| Route | Purpose |
| --- | --- |
| `/` | Overview: World identity, definition, foundation, kind and proposal-status counts, open questions. |
| `/knowledge`, `/records/{id}` | Search and filter canonical records by text, kind, and status; view the canonical JSON of any record. |
| `/graph`, `/api/neighborhood` | Bounded graph neighborhood around one focus record (1-3 hops, node and edge caps). There is no whole-World graph. Co-occurrence edges are off by default and labeled as non-proof. |
| `/constructs`, `/constructs/{id}` | Semantic constructs with members, supporting evidence, overlaps, and source distribution. |
| `/sources`, `/sources/{id}` | Ingested sources and their provenance fields. |
| `/proposals`, `/proposals/{id}` | Proposals by status; accept or reject with an optional note. |
| `/contexts`, `/contexts/compile`, `/contexts/{id}` | Compiled Contexts, a compile form, and the Markdown handoff for each. |
| `/recipes` | Read-only recipe catalog and execution history (newest first). |

## What can write

Every page is a GET and never writes. Only three explicit, same-origin form POSTs mutate the World, each through an existing service:

- `POST /proposals/{id}/accept` calls `review.accept_proposal`.
- `POST /proposals/{id}/reject` calls `review.reject_proposal`.
- `POST /contexts/compile` calls `context.compile_context`.

Cross-site posts are rejected, form bodies are size-bounded, and ids are validated before any path is built. Recipes cannot be run from the UI; use `worldgen recipe run`. The `/recipes` page reads the catalog without seeding missing definition files (`explorer_query.list_recipe_catalog`), so browsing a World does not modify it.

## Epistemic rules in the UI

- Proposals, candidate assertions, inferred and co-occurrence relationships are shown with their status and are never presented as accepted knowledge.
- Conflicting assertions are shown, not resolved.
- Accepting a proposal is an explicit human action recorded with the decision note.

## Light and dark mode

The Explorer follows your operating-system theme by default. The header button switches between light and dark and remembers the choice in the browser (`localStorage`, per origin). No setting is written to the World.

- Palettes are CSS variables at the top of `explorer_static/app.css`; the dark palette must define every variable the light one does (a test enforces this).
- `explorer_static/theme.js` loads in `<head>` so the first paint uses the right theme.
- Stylesheet and script URLs carry a content hash (`?v=...`) so a browser holding an old stylesheet cannot pair it with the new script.
- Without JavaScript the Explorer stays light.

## Code and tests

- `src/worldgen/explorer_query.py`: read-only query facade.
- `src/worldgen/explorer_app.py`, `explorer_templates/`, `explorer_static/`: Starlette app and views.
- `src/worldgen/cli.py`: `explore-ui` command.
- Tests: `tests/test_explorer_query.py`, `tests/test_explorer_app.py`, `tests/test_explorer_review.py`, `tests/test_explore_ui_cli.py`.
