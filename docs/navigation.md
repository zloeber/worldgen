# World navigation

Worldgen addresses and walks the records it already has. Navigation does not copy entities, assertions, or evidence into another graph. Sessions remember the walk. The World remains the source of truth.

Grammar `was/1` is specified in [ADR 0007](development/adr-0007-world-navigation.md).

## Address

```text
world://<world-id>/entity/e-nas
entity/e-nas
entity/storage box
world://<world-id>/entity/e-nas?via=construct/proposal-backup-recovery
```

A relative address uses the opened World. `via` and `focus` are the perspective you used. They are not part of the record's identity. If several records match, the result is `ambiguous` and nothing is chosen.

```bash
uv run worldgen navigate resolve ./world entity/e-nas
uv run worldgen navigate describe ./world entity/e-nas --json
```

`resolve` exits 2 when the address is ambiguous, unresolved, or names another World.

## Operations

| Command | What it returns |
| --- | --- |
| `navigate locate PATH QUERY` | A starting address, alternatives, and why they scored. |
| `navigate traverse PATH START` | Paths. Each step names the relationship and why it was kept. |
| `navigate expand PATH CONTEXT` | A proposed wider scope. `--apply` compiles a new Context. |
| `navigate focus PATH CONTEXT TARGET` | The records that remain, and the records dropped with reasons. |
| `navigate compare PATH LEFT RIGHT` | Shared records, omissions, and declared conflicts. An omission is not a conflict. |
| `navigate simulate PATH CONTEXT SCENARIO` | A hypothetical registry branch. Canonical records stay put. |
| `navigate reflect PATH LOCATION` | Recommendations. Nothing is accepted or rewritten. |
| `navigate bootstrap PATH --task TASK` | The session-bootstrap document: position, context package, questions, revalidation signals. |
| `navigate bootstrap PATH --session ID` | Resume a session: change report (relevant additions, registry staleness/expiry), outstanding questions, discoveries. |

`locate` accepts `--model` and otherwise stays deterministic. Model suggestions that name an unknown id are discarded.

```bash
uv run worldgen navigate locate ./world "Investigate NAS backup failures"
uv run worldgen navigate traverse ./world entity/e-nas --depth 2 --relationship-type backed_up_by
uv run worldgen navigate reflect ./world entity/e-backup
```

Add `--json` for the machine-readable result. The `execution.strategy` field is `deterministic`, `model-assisted`, or `deterministic_fallback`.

### Graph backends (G1, G6)

`navigate traverse --backend` selects the graph projection used for traversal. All backends must produce identical edge sets for the same World (tested), so traversal behavior never depends on the choice:

| Backend | How it works | Requirements |
| --- | --- | --- |
| `filesystem` (default) | Builds adjacency in memory from catalog Relationship records. | None. |
| `sqlite` | Reads the `edges` table rebuilt by `worldgen index`; falls back to filesystem when the index is absent. | `worldgen index` run at least once. |
| `ladybug` | Materializes the World into an embedded LadybugDB property graph at `indexes/ladybug/world.lbug` and serves adjacency via openCypher. The database is a derived projection: it is wiped and rebuilt from filesystem records on every instantiation, so re-runs are idempotent. | Optional `graph` extra: `uv pip install 'worldgen[graph]'` (PyPI package `ladybug`). |

```bash
uv run worldgen navigate traverse ./world entity/e-nas --depth 2 --backend ladybug --json
```

LadybugDB is the active community fork of the archived Kuzu project (MIT, embedded, serverless). It is optional by design: filesystem records stay canonical, and the graph is always rebuildable. See ADR 0008.

### Engagement indicators (G7)

`navigate engage PATH` reports deterministic behavioral indicators derived from records already on disk — navigation sessions, playthroughs, Goal records, hypothesis Proposals, and participant knowledge overlays. Observable metrics only: no scores, no ranking, no claims about subjective enjoyment. The anti-victory design holds — what a participant accumulates is history and contribution.

```bash
uv run worldgen navigate engage ./world                      # whole world
uv run worldgen navigate engage ./world --participant p-zach # one participant
```

Participant-owned objectives live as **Goal records** (`goals/<id>.json`): created, revised (append-only successor linked by `revised_from`), abandoned, or completed, each with a rationale. The world does not validate goals; the participant's history does.

```bash
uv run worldgen navigate goal create ./world --participant p-agent --title "Map the islands" --rationale "free exploration"
uv run worldgen navigate goal revise ./world <goal-id> --title "Map all four islands"
uv run worldgen navigate goal list ./world --participant p-agent
uv run worldgen navigate goal status ./world <goal-id> completed
```

### Context packages (G3)

`traverse --format package` emits a `context_package` document: a bounded, self-describing slice of the World ready for injection into an agent prompt or story context. It is the generalized form of compiled Contexts — anchored at any address instead of explicit entity ids.

```bash
uv run worldgen navigate traverse ./world entity/e-nas --depth 2 --format package --json
uv run worldgen navigate traverse ./world entity/e-nas --format package --max-entities 20 --max-assertions 40
```

The package contains:

- `anchor` — the resolved starting address and its resolution metadata.
- `world_slice` — full records for the walked neighborhood: `entities`, `relationships`, `assertions`, and the `evidence` backing them.
- `budget_used` — counts of entities, relationships, assertions, evidence, and paths, plus the caps that produced them.
- `exclusions` / `dropped` — what the budget cut, with reasons in the result's `excluded` list. Nothing is dropped silently.
- `state_fingerprint` — a digest of the World's record set. Store it alongside a package; when it changes, the underlying records changed and the package is stale, not silently served.

Budgets (`--max-entities`, `--max-assertions`) reuse the Context compiler's limit semantics: paths are ranked by score first, then trimmed, with seeds always kept and every drop accounted for. `traverse` also accepts `--participant` to restrict the walk to a participant's known subgraph; unknown edges become exclusions rather than leaks.

### Session bootstrap

`navigate bootstrap` is the consumption surface for agent wake-up. It answers "what does this session need right now" in one document:

```bash
uv run worldgen navigate bootstrap ./world --task "Investigate NAS backup failures"
uv run worldgen navigate bootstrap ./world --session <session-id>
```

With `--task`, a fresh session starts and the task is located against the World to produce the anchor. With `--session`, the session resumes and its change report (relevant additions since the last checkpoint, registry staleness, expiring manifests) is folded in. Either way the document contains:

- `session` — id, task, agent, position, outstanding questions, discoveries.
- `anchor` + `context_package` — the bounded walk for the current address (or the located anchor), with the same budget/exclusion semantics as `traverse --format package`, plus a `token_estimate` (`tokens`, `method`, `estimated`).
- `registry_revalidation` — per-manifest probe results (prepared/stale/expired/reconstructable) and which manifests were refreshed.
- `suggested_actions` — planned temporal actions from a `world_changed` event (plus `inspect`/`refresh` when manifests are stale or expiring).

Token estimates are grounded in the resolved tokenizer: `tiktoken` when installed (`method: "tiktoken:<encoding>"`, exact), otherwise a calibrated whitespace/punctuation fallback (`method: "fallback-split"`, `estimated: true`). Budget fitting inside traversal uses the same tokenizer.

The MCP server exposes the same surface as the `bootstrap` tool. Session bootstrap and recall integrations should call it (or `traverse --format package`) instead of reconstructing context from chat history.

## Sessions

```bash
uv run worldgen navigate session start ./world --task "Investigate NAS backup failures" --start construct/proposal-backup-recovery
uv run worldgen navigate session inspect ./world <session-id>
uv run worldgen navigate session resume ./world <session-id>
```

Events are append-only JSON files under `navigation/sessions/<id>/events/`. Resume reads those files and a checkpoint of record digests. It does not need the chat that produced the walk. After new World records arrive, resume reports which of them touch the visit and whether a registered Context needs a new compilation. A registry manifest is `stale` only when its own inputs changed. A new assertion the Context never included is `needs_refresh`.

`expand --apply` and `focus --apply` compile a new Context and, when the subject is a registered context, call `worldgen registry` extend so the previous head is snapshotted. `simulate` calls registry branch. Preparation still uses the metadata-only cache unless a real backend is configured, so a prepared context is not reported as a cache hit.

## Demonstration

`scripts/demo_navigation.py` builds a disposable home-infrastructure World and prints the backup-investigation walk: locate, alias and relative addresses, traversal, reflection, expand, focus, compile, register, prepare, hypothetical branch, checkpoint, resume, a new failure assertion, and a comparison that treats the new assertion as an omission.

```bash
uv run python scripts/demo_navigation.py /tmp/worldgen-navigation-demo
```

`worldgen navigate demo PATH` runs the same story inside an existing World and writes to it.

The Explorer page `/navigate` resolves, locates, traverses, and reflects without writing. Record pages show the address.

## Python

```python
from worldgen.navigation import locate, resolve_address, traverse

found = locate(world, "Investigate NAS backup failures")
nas = resolve_address(world, "entity/e-nas")
paths = traverse(world, "entity/e-nas", depth=2, relationship_types=["backed_up_by"])
```

Pass `completer=` to `locate` only when a model should suggest destinations. The completer's ids are validated against the World.

## MCP server (G4)

`worldgen mcp PATH` serves the navigation operations as MCP tools over stdio (default) or HTTP, so any agent runtime — Hermes, Cursor, storygen playtesters — gets the same bounded traversal as the CLI. Worldgen stays "not an agent framework"; it just speaks a standard protocol.

```bash
uv sync --extra mcp
worldgen mcp ./world                       # stdio
worldgen mcp ./world --transport streamable-http
```

Tools: `locate`, `traverse` (including `format="package"` for bounded context packages, plus `participant`, budgets, and backend selection), `focus`, `compare`, `reflect`, `simulate`, and `bootstrap`. Read-only tools are annotated `readOnlyHint`; `focus --apply`, `simulate`, and `bootstrap` write (a compiled Context, a registry branch, or the session's own append-only files) and are annotated accordingly. Canonical records are never modified by reads.

The server opens one World for its lifetime; the catalog is rebuilt per call, so records added while the server runs are picked up.
