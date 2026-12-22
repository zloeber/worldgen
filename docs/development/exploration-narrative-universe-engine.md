# Exploration: Worldgen as a Narrative Universe Engine

Status: exploration report, no implementation. Authored 2026-12-22.
Scope question: could Worldgen become a persistent, reusable knowledge foundation from which agents create coherent, branching, interactive narrative experiences (initial target: Twine 2 / SugarCube 2 / Twee 3)?

Forge's specific ask, answered up front in §2: **yes — the story should be a first-class Worldgen artifact** with its own graph, provenance, state model, and execution history. The existing `Proposal` → review → accept governance machinery is the exact mechanism that makes this work without inventing new governance concepts.

---

## 1. Current-state assessment (what actually exists)

Verified against `src/` and `tests/` on main, not assumed from the mission prompt.

| Capability | State | Relevance to narrative |
|---|---|---|
| Canonical record model (World, Source, Observation, Entity, Relationship, Assertion, Evidence, Context, Proposal) | Implemented, JSON Schema validated (`schemas.py`, `contracts.py`), filesystem-native (`entities/<id>.json` etc.) | Fiction entities are just entities. A character, location, faction, or secret is an Entity; "knows", "located_in", "caused" are Relationship types. Zero schema changes needed. |
| Recipe contract + catalog (`recipes.py`, `recipes/definitions/`, `recipes/executions/`) | Implemented. Definitions are versioned JSON with inputs/outputs/determinism/reproducibility/human-review governance; executions record input fingerprints and proposed mutations. | Story generation recipes drop in natively. The `depends_on` composition (dependency-ordered, no workflow engine) is the right altitude. |
| Context compilation (`compile_context`, `contexts/<id>.{json,md}`) | Implemented, deterministic, fingerprinted on world state. | This is the world-researcher feed: compile a bounded context for "story set in the Salt Marsh region" and hand it to a writer agent. |
| Context Registry (ADR 0006): prepare/restore/branch/extend, semantic vs rendered fingerprints, lineage versions | Implemented (metadata-only backend). | Per-story context = a registered context. Story context = world context + story-local artifacts. `extend` lineage gives story revision history for free. |
| Navigation (`was/1`, ADR 0007): `locate`, `traverse`, `expand`, `focus`, `compare`, `simulate`, `reflect`, sessions with append-only event logs | Implemented. `simulate` creates **hypothetical branches** (`reality: hypothetical`) without touching canonical records. | This is already a playthrough primitive. A playthrough is a hypothetical navigation branch; multiple playthroughs are multiple branches of one story context. |
| Proposals + `review accept` governance | Implemented. Agents propose; humans accept; nothing silently promotes. | Story beats, outlines, and passages are Proposal-typed artifacts. This is the answer to "preserve human creative control" (principle 10). |
| Templates (`bundled_templates`, `template apply`) | Implemented. | A "Twine CYOA world template" or "story structure template" is a template application. |
| `worldgen validate`, SQLite index, explorer UI | Implemented. | Deterministic validation stage for compiled Twee and passage graphs. |
| home-network world (114 entities, 92 assertions, 144 observations/evidence) | Real data. | Not a fiction world, but proves the substrate. A fiction world is just another world package. |

**Known gaps** (from the worldgen verdict, 2026-12-11): the home-network corpus is 42% conflicting assertions and mostly ChatGPT-transcript debris; the pipeline is write-only (si-009: nothing consumes it yet). Narrative work would be the **first consumer** of the context pipeline — that's an argument for, not against, doing it: it forces the consumption loop closed.

**What does not exist:** any story/narrative record kind, any passage/branching concept, any playtest runner, any Twee writer. All of that is new — but the substrate it would sit on is real.

---

## 2. Conceptual architecture — where the story lives

Three options were considered:

**A. Story as records inside a World package.** Story beats are Proposals/Assertions in `proposals/`, passages are Entities in `entities/`. Cheap, but pollutes the world graph: 200 passages from three stories drown the 114 world entities. World and story lifecycles are wrong (worlds are curated and slow; stories are generated and fast).

**B. Story as a sibling directory outside Worldgen.** Fastest, but no provenance link to world records, no recipe executions, no index. Becomes another write-only pile.

**C. Story as a first-class artifact nested in the world package (recommended).**

```text
<world>/
  world.json                    # canonical world truth (unchanged semantics)
  entities/ assertions/ ...     # canonical world records
  stories/
    <story-id>/
      story.json                # Story record: premise, themes, world_refs, status
      outline.json              # beats/arcs (Proposal-governed)
      passages/
        <passage-id>.json       # Passage record: body, choices, conditions, effects
      graph.json                # deterministic derived passage/edge graph (rebuildable)
      context.json              # compiled story context (world slice + story records)
      playthroughs/
        <run-id>.json           # decisions, flags, inventory, ending reached
      executions/               # recipe execution records for THIS story
      build/                    # generated Twee + HTML (derived, rebuildable)
```

Why this fits Worldgen's existing philosophy:

- **Its own graph:** passages are addressable (`story://<world-id>/story/<story-id>/passage/<pid>`), traversable with the existing navigation engine. Story records reference world entities by id — cross-graph edges without merging the graphs.
- **Its own provenance:** every generated passage carries `evidence_ids` / world entity refs it was derived from. "Why does the lighthouse keeper know about the fire?" is answerable by walking passage → world assertion → evidence → source.
- **Its own state model:** playthrough state is a record with a schema, versioned, deterministic to replay (recipe execution fingerprinting already proves input → output reproducibility).
- **Its own execution history:** `recipes/executions/` already works; scoping executions under the story directory gives per-story reproducibility records.

The critical separation (canonical world truth vs. playthrough state) falls out naturally: world records are immutable canonical knowledge with `status: active/superseded`; playthroughs are hypothetical branches — the exact `reality: hypothetical` distinction `navigate simulate` already implements. **Multiple stories share one world without coupling** because stories only *reference* world entity ids; nothing writes back. Two stories set in the same region both compile contexts from the same entities; neither mutates them.

New record kinds (additive, `contract_version` bump or a `story` extension contract):

| Kind | Required fields (sketch) |
|---|---|
| `Story` | `id, kind, contract_version, created_at, status, title, premise, world_entity_ids, themes, target_format` |
| `Passage` | `id, kind, contract_version, story_id, title, body, choices[], conditions, effects, status` |
| `Playthrough` | `id, kind, contract_version, story_id, personality, events[], final_flags, ending_id, completed_at` |
| `Ending` | could be a Passage with `is_ending: true` — don't invent a kind unless playtesting needs it as first-class. |

`status` lifecycles mirror the existing governance: passages are `proposed` → human review → `accepted` → `compiled`. A story never ships unreviewed passages, same rule as assertions.

---

## 3. Data model details

**Passage record** (the core artifact — everything else hangs off it):

```json
{
  "id": "p-arrival", "kind": "Passage", "contract_version": "1.0.0",
  "story_id": "story-saltmarsh", "status": "accepted",
  "title": "Arrival at the Salt Marsh",
  "body_markdown": "The ferryman won't meet your eyes...",
  "tags": ["location:l-keeper-cot"],
  "choices": [
    {
      "text": "Ask about the fire",
      "target": "p-fire-question",
      "conditions": [{"flag": "knows_fire_rumor", "op": "any"}],
      "effects": [{"set_flag": "pressed_keeper", "value": true}],
      "world_refs": ["e-keeper-tomas", "a-keeper-knows-fire"]
    }
  ],
  "evidence_ids": ["ev-..."],
  "provenance": {"recipe_execution_id": "recipe-exec-...", "world_context_id": "ctx-..."}
}
```

- `conditions`/`effects` are a tiny deterministic DSL (flag set/unset/test, item add/remove, relationship delta) — SugarCube compiles these to `$flags`/`$inventory` directly. No Turing-complete scripting in the data model; complexity lives in SugarCube where it belongs.
- `world_refs` are the provenance spine: passage content is *grounded* in canonical world assertions. This is what makes it not-a-RAG-system: the grounding is explicit, inspectable, and reviewable, not an embedding similarity.
- `tags` with `location:`/`character:` prefixes bind passages to world entities, enabling `navigate traverse` across the story↔world boundary.

**Playthrough record:** append-only event list (`{passage_id, choice_index, timestamp}`) + derived snapshot. Replay is deterministic: same events + same passage conditions ⇒ same state. This makes automated playtesting cheap — a playtest is a recorded traversal, and coverage analysis is graph reachability over `graph.json`.

---

## 4. Recipe design

The mission's proposed recipe list mostly survives contact with the existing catalog, but reorganized into two groups — **story-independent** (reusable across stories, worldgen-native) and **story-local** (executions scoped to a story directory):

| Recipe | Group | Deterministic? | Notes |
|---|---|---|---|
| `story.init` | story-local | yes | Creates story.json, seeds premise from user input. Mirrors `seed-foundation`. |
| `story.concept` | story-local | model-assisted | Premise + themes → story.json. Optional LiteLLM, same pattern as `characterize-world`. |
| `story.context` | story-local | yes | Compiles the story's world context: `compile_context` restricted to referenced entity neighborhoods. Reuses existing machinery wholesale. |
| `story.characters` | story-local | model-assisted | Cast sheet grounded in world characters; proposes new story-local characters as Proposals. |
| `story.outline` | story-local | model-assisted | Beats/arcs → outline.json as a Proposal. Human review gate. |
| `story.passage` | story-local | model-assisted | **Incremental**: generates one passage (or a batch) given outline position + compiled context + neighbor passages. Content-hash fingerprinting means regenerating one passage doesn't touch others — this is the existing idempotent-by-hash pattern applied per-passage. |
| `story.validate` | story-local | **yes** | Deterministic: dangling choice targets, unreachable passages, orphan endings, condition/effect schema violations, world_refs that don't resolve. Pure graph check over `graph.json`. |
| `story.compile` | story-local | **yes** | Passages → Twee 3 → standalone HTML. Deterministic given accepted passages + template version. |
| `story.playtest` | story-local | **yes** (runner) / model (evaluator) | Deterministic traversal engine records playthroughs; an optional independent model pass judges choice meaningfulness and prose quality. |
| `world.discover` | story-independent | model-assisted | Maps to existing planned `identify-gaps` / `discover-relationships` recipes — don't build a parallel one. |

Composition via existing `recipe compose` / `--include-dependencies`: the happy path is `story.init → story.concept → story.context → story.outline → story.passage(×N) → story.validate → story.compile → story.playtest`.

**Decomposition check:** the mission's `story.branch` is not a recipe — branching is a property of the passage graph (a choice with conditions *is* a branch). Making it a recipe would fragment the graph. `story.reviewer` (continuity) is a review pass over accepted passages against the world context — implement as a `story.validate` extension or a review recipe later, not in the PoC.

---

## 5. Twine adapter design

Twine is an output adapter, per the mission. Concretely:

- **Twee 3 generation:** a deterministic Python emitter (`story.compile`) walks `graph.json`, emits `:: passage-name [tags]` blocks with SugarCube markup. Passage body markdown → SugarCube-compatible text; choices → `[[target->passage-name|display]]` with `<<if>>` conditions compiled from the condition DSL.
- **State mechanics:** a small SugarCube runtime preamble (shipped as a template asset, versioned) implements `$flags`, `$inventory`, `$relationships` and the `effects` DSL semantics. The preamble is Twine-specific; the data model is not.
- **Standalone HTML:** Twee 3 source + SugarCube 2 → `tweego` (or the Twine.js CLI) produces one self-contained `.html`. This is a build step, cached by content hash like everything else.
- **Saves:** SugarCube's built-in save system persists `$state`; since state is derived deterministically from the choice event list, saves are just serialized event lists. Multiple playthroughs = multiple save slots, or replayed from recorded events.
- **Validation:** `story.validate` runs *before* compile, so a broken graph never reaches Twee. Post-compile, a deterministic check that every Twee passage name resolves back to a Passage id closes the loop.
- **Format independence:** the adapter boundary is `Passage → (target format emitter)`. Twee first; a Visual Novel emitter (Ren'Py script), a text-adventure emitter (ZIL/Infocom-ish), or an RPG-quest JSON emitter are the same shape of work later. Nothing in `story.json`/`Passage` mentions Twine except `target_format`.

External dependency to verify before PoC: `tweego` (Twee compiler, Go binary or npm) availability on this machine. Fallback: hand-roll the minimal Twee→HTML path since our subset of SugarCube is small.

---

## 6. Agent orchestration

The mission lists eight roles. Recommendation: **do not build eight agents.** Worldgen's own stance (README: "not an agent framework") is correct — the recipes are the orchestration; agents are optional executors of model-assisted recipe steps.

- **Today (PoC):** one agent (Ares or a dispatched repo-implementer) runs the recipe chain. The model-assisted steps (`story.concept`, `story.outline`, `story.passage`) are LiteLLM calls inside recipes or agent-driven CLI invocations — exactly how `characterize-world` and `discover-constructs` already work.
- **Later, if real:** split into *recipes with different prompts/personas*, not processes. "Continuity reviewer" = a deterministic `story.validate` + a model pass with the world context compiled; "playtester" = the deterministic traversal runner + optional model judge. The persona lives in the recipe definition's prompt, versioned and inspectable.
- The one genuine multi-agent case: a **story campaign** where several stories share a world and a human wants them developed in parallel. That's metagit territory (campaigns, worktrees, claims) — each story directory is claimable/isolatable, and metagit's existing advisory claims prevent two agents writing the same story. Worldgen shouldn't absorb that; it should just be claim-friendly (file-per-record already is).

---

## 7. Validation strategy

Two layers, both mostly deterministic — this is where Worldgen's philosophy pays off:

**Technical (deterministic, `story.validate`):**
- Passage graph: every choice target resolves; every non-start passage is reachable; every ending is reachable from start; no dead ends except declared terminals.
- Condition/effect schema: flags referenced by conditions are set by some effect (or declared initial); no effect on undeclared flags.
- Provenance: every `world_refs` entry resolves to an existing world record; every accepted passage has a recipe execution record.
- Compile integrity: Twee output passage set ≡ accepted passage set.

**Narrative (model-assisted, explicitly labeled, never auto-accepted):**
- Continuity pass: accepted passages vs. world context — contradictions with canonical assertions ("the keeper is dead" in world vs. alive in passage) are surfaced as Proposals for human review, never auto-fixed.
- Choice meaningfulness: independent model judge scores each choice on consequence delta (does the condition/effect set actually change anything downstream?). Cheap deterministic proxy: a choice whose effects and conditions are both empty and whose target converges with a sibling is flagged.
- Coverage report from playthroughs: ending coverage, flag coverage, never-taken choices — deterministic, from recorded events.

---

## 8. Implementation roadmap

**Phase 0 — Spike (½ day):** hand-write the tiny PoC world (3 locations, 3 characters, 1 event, 3 secrets, 1 protagonist, 3 endings) as raw JSON records in a scratch world package using existing kinds. Verify `tweego` compiles a hand-written Twee file to playable HTML on this machine. De-risks the only external dependency.

**Phase 1 — Story records (1–2 days):** add `Story`, `Passage`, `Playthrough` schemas to `schemas.py` (additive, `additionalProperties: true` keeps it backward-compatible); `stories/` directory layout; `worldgen story init/show/list` CLI. Validation via existing `worldgen validate`.

**Phase 2 — Compile + playtest (2–3 days):** `story.compile` (Twee emitter + SugarCube preamble template), `story.validate` (graph checks), deterministic playtest runner producing Playthrough records + coverage report. **This is the first end-to-end milestone: hand-authored passages → playable HTML → automated playtest.**

**Phase 3 — Generation recipes (2–3 days):** `story.concept`, `story.context` (wraps `compile_context`), `story.outline`, `story.passage` with per-passage fingerprinting. Model-assisted, proposal-governed.

**Phase 4 — Playtest personalities + judge (1–2 days):** scripted personality runners (cautious/exploratory/etc. = choice-selection strategies over the same deterministic engine), optional model quality judge.

**Phase 5 — Shared universes (later):** multiple stories in one world, cross-story `navigate compare`, story-lineage recipes. Only worth doing after one story works end-to-end.

Dependencies: Phase 2 needs Phase 1; Phase 3 needs Phase 1 (not Phase 2 — generation can precede compilation); Phase 4 needs Phase 2. Phase 0 gates everything.

Total PoC effort: roughly 6–10 focused days, mostly schema + emitter + graph-checker code that mirrors existing patterns.

---

## 9. Risks and tradeoffs

| Risk | Assessment |
|---|---|
| **Scope creep into a game engine** | The real risk. Mitigation: the condition/effect DSL stays tiny; anything richer lives in the SugarCube preamble. Worldgen owns *knowledge about* the story, not story execution. |
| **Context consumption** | Story passage generation with full world context is expensive. Mitigation: `story.context` compiles a *bounded* slice (existing `max_entities`/`max_assertions` limits); passages reference neighbors, not the whole story. The Context Registry's semantic fingerprinting already tracks when a story context goes stale as the world changes. |
| **Consistency drift** | Generated passages can contradict each other or the world. Mitigation: proposal governance (human accepts), deterministic validate, continuity pass as Proposal not auto-fix. Worldgen's 42%-conflict-assertion problem in home-network is a warning: if the *world* is messy, stories inherit the mess. Fiction worlds should be curated from day one, unlike the transcript-debris home world. |
| **Record sprawl** | A medium story = ~30–60 passage files + playthroughs. Filesystem-native handles this fine (home-network already has 400+ files); the SQLite index must learn the story kinds or story queries stay directory-scoped. |
| **Twine lock-in** | Managed by the adapter boundary (§5). Real cost: SugarCube's JS state model leaks into the effects DSL design. Accept it; revisit if a second format materializes. |
| **si-009 collision** | Narrative would be worldgen's first real *consumer* of the context pipeline. This is synergistic: it validates the consumption loop. But don't let narrative features block the si-009 bootstrap work — `story.context` should reuse whatever `navigate locate`/`compile-context` consumption path si-009 lands on. |
| **Quality of generated prose** | Model-assisted steps are only as good as the local model. Worldgen's design already treats this correctly: deterministic core, optional model, human acceptance. No new risk, just no free lunch. |

---

## 10. Proof of concept

**"The Salt Marsh" — one evening, one world, one playable story.**

World package `storytest/` (scratch, not home-network):
- 3 locations: Keeper's Cot, the Drowned Chapel, the Salt Flats
- 3 characters: Tomas the keeper, Maren the smuggler, the Archivist (dead, but present)
- 1 historical event: the fire that drowned the chapel road
- 3 interconnected secrets: what burned, who fired the match, what the Archivist buried
- 1 protagonist: a census worker arriving to count the evacuated
- 3 endings: leave, stay, uncover

Pipeline demonstrated end-to-end:
1. `worldgen ingest`/hand-seed the world records (existing machinery).
2. `story.context` compiles the world slice (existing `compile_context`).
3. `story.outline` generates beats (model-assisted, proposed).
4. `story.passage` generates ~12 branching passages (model-assisted, per-passage).
5. Human accepts passages via existing `review accept`.
6. `story.compile` emits Twee 3 → standalone HTML (deterministic).
7. `story.playtest` runs 3 personality playthroughs (cautious/exploratory/chaotic), records events, reports ending coverage (deterministic).
8. Open the HTML, play it, verify state changes from decisions.

Success criterion: a human plays the exported HTML in a browser, makes at least one decision that changes a later condition, reaches a different ending on replay, and the playtest coverage report matches what the human experienced.

---

## Recommended next steps

1. **Phase 0 spike** — verify `tweego` + hand-written Twee → HTML on this machine. Half a day, kills the only external unknown.
2. Decide whether this becomes a worldgen repo feature (PR against `.metagit/worldgen/worldgen`, following its AGENTS.md branch+PR workflow) or a downstream `storygen` project consuming worldgen as a library. My recommendation: **worldgen feature** — the story records, recipes, and navigation integration are substrate-level, and a separate project would fork the record contracts.
3. If greenlit, open it as a metagit objective + task graph (`story.init` → ... → PoC), and wire it into the si-NNN registry as a proposed capability.