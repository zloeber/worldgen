# Exploration: Worldgen as a Graph-Aware Interactive World Engine

Status: exploration report, no implementation. Authored 2026-12-22 (Ares, with Zach + Forge mission brief).
Scope question: can Worldgen evolve from a filesystem-native knowledge system into a persistent, graph-aware world engine that humans and AI agents can inhabit, understand, change, and help create?

Companion docs: `exploration-narrative-universe-engine.md` (narrower story-focused exploration, 2026-12-22), `adr-0007-world-navigation.md`, `data-contract-v1.md`.

**Central answer, up front:** yes — and more of it already exists than the mission brief assumes. The narrative substrate (Story/Passage/Playthrough records, deterministic playtesting, Twee compilation) shipped and is proven by [storygen](https://github.com/zloeber/storygen)'s Salt Marsh. What is genuinely missing is (a) a first-class **graph abstraction** over the filesystem records, (b) an **epistemic layer** (participant knowledge/belief distinct from world truth), and (c) **bounded context traversal as an agent API**. All three can be built incrementally on existing machinery without a graph database becoming canonical.

---

## 1. Current-state assessment (verified against `src/`, not assumed)

| Capability | State | Where |
|---|---|---|
| Canonical record model: World, Source, Observation, Entity, Relationship, Assertion, Evidence, Context, Proposal, **Story, Passage, Playthrough** | Implemented, JSON Schema validated, filesystem-native (`entities/<id>.json`, `stories/<story>/passages/<pid>.json`) | `src/worldgen/schemas.py`, `contracts.py`, PR #42 (`cf87663`, on main) |
| Referential integrity across story↔world (`world_entity_ids`, `world_refs`, `evidence_ids`, per-choice refs) | Implemented, enforced by `worldgen validate` | `_check_referential_integrity`, `tests/test_story_records.py` |
| Navigation: `locate`, `traverse`, `expand`, `focus`, `compare`, `simulate`, `reflect`; append-only sessions | Implemented. `traverse` already supports depth, relationship-type filters, status filters, evidence requirement, `within` boundary, exclusions, result limits, scoring, and explainable `excluded` reasons | `src/worldgen/navigation/engine.py` (~1,470 lines), `docs/navigation.md`, ADR 0007 |
| Addresses carry **perspective** (`via`, `focus`) separate from record identity | Implemented — the seed of the epistemic layer exists as a concept | `src/worldgen/navigation/address.py:3-4,122` |
| `simulate` creates hypothetical branches (`reality: hypothetical`) without touching canonical records | Implemented — this is already a world-state-branching primitive | `engine.py:531` |
| Interpretation levels: `source_claim` / `interpretation` / `inference` / `accepted`; no auto-promotion | Implemented — partial truth/knowledge distinction | `docs/data-contract-v1.md` |
| SQLite index rebuilt deterministically from filesystem records | Implemented — the "generated graph index" pattern already exists | `src/worldgen/indexer.py` (`indexes/sqlite/world.db`) |
| Context compilation (deterministic, fingerprinted, bounded) + Context Registry (prepare/branch/extend/version) | Implemented | `context.py`, `context_registry.py`, ADR 0006 |
| Recipes with contract/catalog/execution records, dependency composition, human-review governance | Implemented | `recipes.py`, `recipes/` |
| Proposals + `review accept|reject` | Implemented — agents propose, humans accept | `proposals.py`, `review.py` |
| Story records → Twee 3 → standalone HTML, deterministic playtest runner, coverage reports, continuity linter | **Implemented downstream** in storygen: Salt Marsh (52 passages, 7 endings, 3 agent playtests with verdicts) | [storygen](https://github.com/zloeber/storygen) `src/storygen/{core,compile,playtest,continuity,lint}.py`; `tweego` installed at `~/.local/bin/tweego` |

**What does not exist:**

1. **A graph abstraction.** Records reference each other by id; adjacency is computed on the fly (`_adjacency(catalog)`) or partially materialized in the SQLite index (which has no `relationships` table — edges live only in JSON files). There is no `GraphBackend` seam, no typed-edge query language, no edge attributes beyond what Relationship records carry.
2. **Participant epistemics.** No Participant record, no per-participant knowledge/belief state, no "what does X know about Y" query. `navigate`'s `via`/`focus` perspective is an addressing convenience, not stored belief. Salt Marsh models character trust in SugarCube `$relationships` — inside the compiled game, not in the world model.
3. **Agent-facing world API.** Navigation is a Click CLI + read-only Explorer. There is no structured "give me a bounded context package for this address under these constraints" tool contract an agent runtime can call (MCP or otherwise).
4. **Cross-world / multi-world federation.** One world package = one world. The mission's "multiple participants sharing one world" works within a package (stories only reference entity ids; nothing writes back) but there's no identity or history layer for participants across stories.

**Known substrate warnings** (from the 2026-12-11 verdict, still true): home-network corpus is ~42% conflicting assertions, mostly ChatGPT-transcript debris; the pipeline was write-only (si-009). Narrative is the first real consumer — storygen proved the consumption loop closes. Fiction worlds must be curated from day one; Salt Marsh was.

---

## 2. Conceptual architecture

Four layers, matching the mission's §6 separation. Everything below maps to existing or proposed components; proposed items are marked.

```
┌─────────────────────────────────────────────────────────────┐
│ Interaction interfaces                                      │
│   Twine/SugarCube (storygen, shipped) · agent CLI/MCP (new) │
│   Explorer UI (shipped) · conversational (future)           │
├─────────────────────────────────────────────────────────────┤
│ Participant experience                          [NEW]       │
│   Participant records: identity, history, goals            │
│   Knowledge/belief overlay: what this participant knows,    │
│     believes, disputes — derived, never canonical           │
├─────────────────────────────────────────────────────────────┤
│ World simulation (shipped, extended)                        │
│   Canonical records: entities, relationships, assertions,   │
│   evidence, sources · interpretation levels · proposals     │
│   Navigation: locate/traverse/expand/focus/simulate/reflect │
│   Story records: Story/Passage/Playthrough (shipped)        │
├─────────────────────────────────────────────────────────────┤
│ Graph abstraction                               [NEW]       │
│   Logical typed property graph over canonical records       │
│   Backends: filesystem+SQLite index (default) → LadybugDB   │
│   (optional). Filesystem stays canonical; graph is derived. │
└─────────────────────────────────────────────────────────────┘
```

Design rules inherited from the existing charter:

- **Filesystem is canonical.** The graph layer is a derived, rebuildable projection — exactly like `indexes/sqlite/world.db` and `stories/<id>/graph.json` already are. Nothing canonical lives only in a graph engine.
- **Deterministic core, optional model, human acceptance.** Unchanged. Graph queries are deterministic; model-assisted interpretation stays behind recipe boundaries.
- **Provenance is not optional.** Every edge in the logical graph carries its source record ids; traversal results carry evidence ids (already true in `traverse` output).

---

## 3. Graph model proposal

### Nodes

Node = canonical record. No new node kinds required for the base graph:

| Node | From record | Key properties |
|---|---|---|
| `Entity` | `entities/<id>.json` | label, aliases, entity_class, status |
| `Relationship` | `relationships/<id>.json` | relationship_type, evidence_ids (edge-as-node preserves provenance) |
| `Assertion` | `assertions/<id>.json` | predicate, object_text, interpretation_level, confidence, conflicts_with |
| `Evidence` / `Source` / `Observation` | respective dirs | provenance chain |
| `Story` / `Passage` / `Playthrough` | `stories/` | story_id, world_refs (shipped) |
| `Construct`, `Context`, `Proposal` | respective dirs | shipped |
| `Participant` | **new kind** (additive) | id, display_name, kind (human|agent), created_at |

### Edges (logical graph)

Two edge classes, both derived:

1. **Record edges** — structural references: `passage --world_ref--> entity`, `assertion --about--> entity`, `evidence --supports--> assertion`, `story --set_in--> entity`. Derived from existing id fields; no new storage.
2. **Relationship-record edges** — `entity --[relationship_type]--> entity`, materialized from Relationship records with their `evidence_ids` and `status` as edge attributes. This is what `traverse` computes in memory today; the graph layer just makes it queryable and indexable.

Edge attributes: `relationship_type`, `evidence_ids`, `status` (active/superseded), `created_at`. Temporal state today = assertion `status` + `conflicts_with` + navigation sessions; a full temporal model (edge validity intervals) is a later increment, not a PoC requirement — record it as an open question (§10).

### Truth, knowledge, belief, perspective — the epistemic layer

The mission's key distinction, mapped onto what exists:

| Layer | Representation | Status |
|---|---|---|
| **World truth** | Canonical records with `status: active/superseded`; `interpretation_level: accepted` for human-ratified claims | Shipped |
| **World uncertainty** | `interpretation_level: source_claim/interpretation/inference`, `confidence`, `conflicts_with`, Proposal governance | Shipped |
| **Character/participant knowledge** | **New:** `knows` edges scoped to a Participant: `participant --knows[confidence, since, via_evidence]--> entity/assertion`. Stored as records (`participants/<id>/knowledge/<kid>.json`) or a single per-participant overlay file. Derived view: "known subgraph" = traverse restricted to knows-edges. | **New** |
| **Character/participant belief** | Same mechanism, `believes` edge type with `confidence` and optional `contradicted_by` (world assertion id). A belief never mutates world truth — exactly the mission's requirement, and exactly how Proposals already avoid auto-promotion. | **New** |
| **Participant interpretation** | Playthrough records already model divergent runs; a `perspective` field on Playthrough (or a Participant-linked variant) records whose run it was. | Partial (Playthrough shipped, participant linkage new) |

Smallest viable version: a `Participant` record kind + two edge types (`knows`, `believes`) + one derivation function `known_subgraph(world_path, participant_id) -> restricted traversal`. No new storage engine; JSON files + existing catalog.

---

## 4. Graph backend comparison (verified 2026-12-22)

| Candidate | Model | Maintenance (verified) | License | Deployment | Fit |
|---|---|---|---|---|---|
| **Filesystem + SQLite adjacency index** | Derived index over JSON records | Already ours (`indexer.py`) | — | Zero-dependency, in-process | **Default.** Smallest useful graph implementation; matches existing rebuild.sh determinism story |
| **LadybugDB** | Embedded columnar property graph, openCypher, FTS + vector indices | Active community fork of archived Kuzu (Kuzu archived Oct 2025 after Apple acquisition); strong commit continuity; PyPI `ladybug` (pre-release channel) | MIT | Embedded, serverless, `uv pip install` | **Best future backend.** DuckDB-for-graphs philosophy matches Worldgen's local-first determinism |
| **FalkorDB** | In-memory (GraphBLAS sparse matrices), Redis protocol | Active | Dual (open-core; RedisGraph lineage) | Server required | Poor fit: RAM-priced, server-bound, violates filesystem-canonical simplicity for our scale (hundreds–thousands of records) |
| **Neo4j** | Mature property graph, Cypher | Active | GPLv3 community / commercial | JVM server | Overkill; server dependency; GPL friction |
| **Apache AGE** | Cypher-over-PostgreSQL extension | Active (TLP since 2022; 1.8.0 released Aug 2026, supports PG 18) | Apache 2.0 | PostgreSQL server | Viable if a Postgres ever becomes central; not for a local-first package |
| **Kuzu** | — | **Archived Oct 2025** — excluded per mission | MIT | Embedded | Dead |

**Recommendation:** define a thin `GraphBackend` protocol (`nodes()`, `edges()`, `traverse(seeds, depth, filters)`) with two implementations:

1. `FilesystemGraph` — catalog + in-memory adjacency (what `_adjacency()` does today), optionally backed by a new `relationships` table in the SQLite index for scale.
2. `LadybugGraph` — optional extra (`worldgen[graph]`), loads the world package into an embedded Ladybug DB on demand, rebuildable from filesystem at any time.

The protocol is ~5 functions. Do not build backend #2 until backend #1's limits are actually felt (they won't be soon: home-network is ~87k files, trivial for in-process adjacency).

---

## 5. Context traversal proposal

`navigate traverse` is already 80% of this. The gap is the **agent-facing contract** and **perspective filtering**.

### Existing (shipped)

```bash
worldgen navigate traverse was/1 --depth 2 --relationship-types knows_of,located_in \
  --require-evidence --limit 30 --json
```

Returns: `path` (scored, explainable), `visited`, `discovered`, `evidence`, `excluded` (with per-edge rejection reasons), `uncertainty`, `suggestions`. This is already a bounded, explainable context package.

### Proposed additions

1. **`--participant <id>` flag** → restricts traversal to the participant's known subgraph (§3). An agent querying as a character sees only what the character knows; secrets outside the knows-set appear as `excluded: [{reason: "not known to participant"}]` — discoverable-but-hidden, exactly the mission's requirement, and it prevents agents from receiving privileged world truth.
2. **`context package` output mode** → `traverse --format package` emits a single JSON document: `{anchor, world_slice, evidence, exclusions, budget_used}` suitable for injection into an agent prompt or a story context. This is `materialize_context`'s job generalized to arbitrary addresses (it currently takes explicit entity_ids).
3. **Context budget** → reuse `compile_context`'s existing `max_entities`/`max_assertions` limits as the budget mechanism; traversal results ranked by existing scoring, truncated with explicit `dropped` accounting (already implemented).
4. **MCP/tool exposure (later)** → wrap `locate`/`traverse`/`focus`/`simulate` as MCP tools so any agent runtime (Hermes, Cursor, storygen playtesters) gets the same bounded traversal. Worldgen stays "not an agent framework"; it just speaks a standard protocol.

### Dependency invalidation

Already solved: compiled contexts are fingerprinted on world state (`assess_registered_context`), and the Context Registry tracks staleness. Graph-backed contexts should carry the same fingerprint; when underlying records change, the context is marked stale, not silently served.

---

## 6. Narrative architecture (Twine and beyond)

Largely shipped via storygen; the mission's layer separation holds:

- **World simulation:** worldgen records (entities, assertions, evidence) — canonical.
- **Participant experience:** Playthrough records (shipped) + Participant/knowledge overlay (new, §3). Salt Marsh's trust scores currently live in SugarCube `$relationships` at compile time; the epistemic layer would move the *world-meaningful* part (what a character knows/believes) into worldgen records while SugarCube keeps runtime state.
- **Interfaces:** Twee 3 emitter + SugarCube preamble (storygen, shipped); agent interface = navigation CLI → MCP (proposed); the data model mentions Twine only via `target_format`.

Recipe mapping (mission §4) — current reality:

| Mission recipe | Status |
|---|---|
| World discovery/init | `seed-foundation`, `discover-domains`, `characterize-world` — shipped |
| Story concept/characters/outline/passages | storygen recipes — shipped downstream |
| Branch/dependency validation | `story.validate` (storygen) + `worldgen validate` referential integrity — shipped |
| Continuity checking | storygen `continuity.py` (unestablished_noun, convergent_choice) + `lint.py` — shipped |
| Story compilation | `story.compile` → Twee → HTML — shipped |
| Simulated playtesting | storygen `playtest.py` deterministic personalities + coverage reports — shipped |

The one genuinely new narrative capability is **world-grounded participant knowledge**: passages' `world_refs` already ground story content in world assertions; the epistemic layer would let a story ask "what does Maren actually know about the fire, per world records?" instead of hand-authoring it per passage.

---## 7. AI participation model

Salt Marsh's playtest reports are the only empirical data we have, and they're instructive:

- The **thoughtful-explorer** run (10 steps, wren trust=5, unique ending) shows self-directed behavior producing richer outcomes than the goal-mining runs.
- The **archivist** run (6 steps, straight to The Filed) is exactly the reward-exploitation pattern the mission warns about: shortest path to a terminal state, zero relationships, middle act skipped.
- Coverage was 11–23% per run — the world is much bigger than any single run experiences. That's a feature for participation (replay value, unresolved content) and a bug for completionism.

Proposed mechanics, in increasing order of build cost:

1. **Open-ended record contribution (cheap, mostly shipped).** Participants can create Proposals (theories, discovered connections, archived records) governed by the same accept/reject machinery. An agent's "archivist" identity = a real role: it writes records the world persists. No win condition; contribution is the reward.
2. **Self-directed objectives (cheap).** Objectives are records (`goals/<id>.json` on a Participant): created, revised, abandoned, with rationale — mirroring Playthrough's per-choice `rationale` pattern. The world doesn't validate them; the participant's history does.
3. **Unresolved mysteries (medium).** Secrets as world records with `status: hidden` + discoverable-by-traversal predicates. `--participant` filtering (§5) makes discovery asymmetric between participants. Mystery resolution = a Proposal that a human accepts into `accepted` — world truth changes only through governance.
4. **Behavioral engagement indicators (medium, deterministic).** From playthrough/session event logs: voluntary exploration beyond required path, goal creation/revision events, hypothesis records, artifact creation, revisits. These are observable metrics, explicitly *not* claims about subjective enjoyment (mission's framing, kept).
5. **Multi-participant worlds (later).** Multiple Participants (human + agents) on one world package; metagit claims already prevent write collisions on shared files. Only worth building after 1–4 work for a single participant.

The anti-victory design falls out of the existing architecture: worlds have no score because records have no score. What an agent accumulates is **history and contribution** — which is exactly what the filesystem-native model is good at preserving.

---

## 8. Incremental roadmap

Dependencies flow downward; each milestone is independently shippable and testable.

| # | Milestone | Effort | Depends on | Notes |
|---|---|---|---|---|
| G1 | **Graph abstraction seam**: `GraphBackend` protocol + `FilesystemGraph`; add `relationships` table to SQLite index; `traverse` refactored onto the backend (no behavior change) | 1–2 d | — | Pure refactor + index extension; existing tests are the safety net |
| G2 | **Participant + epistemic records**: `Participant` kind, `knows`/`believes` edge records, `known_subgraph()` derivation, `traverse --participant` | 2–3 d | G1 | Additive contract (new kind, `additionalProperties` discipline per PR #42 pattern) |
| G3 | **Context package mode**: `traverse --format package`, budget accounting, staleness fingerprinting | 1–2 d | G1 | Generalizes `materialize_context` |
| G4 | **MCP exposure**: locate/traverse/focus/simulate as MCP tools | 1 d | G3 | Thin wrapper; unlocks agent runtimes without CLI coupling |
| G5 | **The Last Observatory PoC** (§9) | 3–5 d | G2, G3 + storygen | Second world, first with participant epistemics |
| G6 | **LadybugDB backend** (optional extra) | 2–3 d | G1 | Only when G1's in-process limits are felt; probably never soon |
| G7 | Engagement indicators + self-directed goals | 2–3 d | G5 | Built on playthrough/session event logs |

Tradeoff note: G1–G4 are worldgen-repo work following its branch+PR workflow; G5 splits across worldgen (world records), storygen (story + compile), and zachs-assistant (the participant harness). Keep the split clean: worldgen owns records and traversal, storygen owns interfaces.

---

## 9. Proof-of-concept proposal: The Last Observatory

Salt Marsh proved the narrative pipeline. The Observatory tests what it hasn't: **perspective, asymmetric knowledge, and agent participation**.

**World** (`observatory/` scratch world package, built by a `scripts/build_observatory_world.py` mirroring storygen's Salt Marsh builder):

- 1 central location (the observatory) + 4 explorable locations (array field, flood tunnel, radio mast, keeper's quarters).
- 4 characters: the night director (dead or missing — ambiguous), two surviving staff with conflicting accounts, one outsider with private motives.
- 1 catastrophic event with a persistent event history; 3–4 interconnected secrets (what failed, who knew, what was moved, what was buried) modeled as `status: hidden` records with discovery predicates.
- 3 Participants registered up front: a human player identity + 2 agent identities with different starting knowledge overlays.

**Demonstrated end-to-end:**

1. World ingested/seeded with existing machinery; secrets as hidden records.
2. `story.context`-style compilation per participant — each agent gets a *different* bounded context package from the same world (G3 + `--participant`).
3. Branching story (~25–40 passages) compiled to Twee/HTML via storygen for the human interface.
4. Agent interface: the same world through navigation MCP tools (G4) — agents traverse, form hypotheses as Proposals, contribute records.
5. Two agent runs compared: goal-oriented ("find out what happened, fastest") vs. self-directed (free exploration with goal records). Behavioral indicators from event logs: voluntary exploration, hypothesis creation/revisal, artifact contribution, revisits.
6. Belief mechanics: characters believe conflicting things about the catastrophe; `believes` edges with `contradicted_by` point at world assertions; a participant's accepted theory changes world truth only through human review.

**Success criteria:**

- Two participants traversing the same address receive different context packages (proven by `excluded` reasons).
- An agent creates at least one goal record, revises it, and contributes at least one Proposal that survives to human review.
- The human plays the HTML and reaches a different ending than the goal-oriented agent run, with the playtest coverage report explaining the divergence.
- No canonical world record is mutated by any participant action.

---

## 10. Risks, open questions, assumptions

| Risk / question | Assessment |
|---|---|
| **Graph DB fashion trap** | Mitigated: filesystem stays canonical; LadybugDB is optional and deferred until felt need. The mission's constraint #3 holds. |
| **Epistemic layer complexity** | The `knows`/`believes` overlay is the riskiest new concept. Mitigation: smallest version is two edge types + one derivation function; if it doesn't earn its keep in the Observatory PoC, drop it before it spreads. |
| **Temporal relationships** | Open question: validity intervals on edges vs. today's status/conflicts model. Not needed for PoC; Salt Marsh and Observatory both work without it. Defer until a world actually needs "as-of" queries. |
| **Participant identity across worlds** | Open question: is a Participant world-scoped or global? World-scoped is simpler and matches the package model; global identity is a federation problem for later. |
| **Scale** | In-process adjacency handles 87k-file worlds fine today. SQLite relationships table buys headroom; LadybugDB buys more. No current pressure. |
| **home-network messiness** | Fiction worlds curated from day one (Salt Marsh precedent). The 42%-conflict corpus is a warning for any world ingested from transcript debris, not a blocker. |
| **si-009 coupling** | G3's context-package mode should reuse whatever consumption path si-009 lands on (`navigate locate` as recall) rather than forking a second path. |
| **Assumption: storygen stays downstream** | If storygen's record handling diverges from worldgen's schemas, the observatory PoC will expose it. Contract tests between the two repos would be the fix if needed. |

---

## Recommended next steps

1. **G1 (graph seam)** — smallest, unblocks everything, pure refactor with existing test coverage.
2. **G2 (participant epistemics)** — the mission's central new concept; validate it in the Observatory PoC before investing further.
3. Decide repo split for G5 explicitly (worldgen: records+traversal; storygen: story+interfaces; zachs-assistant: participant harness) before building, to avoid the fork-the-contracts failure mode.