# Worldgen Data Contract v1.0.0

This contract defines the minimum canonical record structure for Milestone 1.

## Shared required fields

All record kinds must include:

- `id` (stable identifier)
- `kind` (one of: World, Source, Observation, Entity, Relationship, Assertion, Evidence, Context, Proposal, Story, Passage, Playthrough, Participant, Knowledge, Goal)
- `contract_version` (`1.0.0` for this milestone)
- `created_at` (ISO-8601 UTC timestamp)
- `status` (lifecycle state, kind-specific but explicit)

## Kind-specific required fields

| Kind | Required fields |
|---|---|
| World | `name`, `description` |
| Source | `source_type`, `display_name`, `origin`, `content_hash` |
| Observation | `source_id`, `source_reference`, `content`, `observed_at` |
| Entity | `label`, `normalized_label`, `aliases` |
| Relationship | `from_entity_id`, `to_entity_id`, `relationship_type`, `evidence_ids` |
| Assertion | `subject_entity_id`, `predicate`, `object_text`, `evidence_ids`, `interpretation_level` |
| Evidence | `source_id`, `source_reference`, `excerpt`, `observed_at` |
| Context | `title`, `entity_ids`, `assertion_ids` |
| Proposal | `title`, `proposal_type`, `approach`, `evidence_ids`, `body` |
| Story | `title`, `premise` |
| Passage | `story_id`, `title`, `body_markdown` |
| Playthrough | `story_id`, `personality`, `events` |
| Participant | `display_name`, `participant_kind` (`human` \| `agent`) |
| Knowledge | `participant_id`, `edge_type` (`knows` \| `believes`), `target_id` |
| Goal | `participant_id`, `title`, `status` (`active` \| `revised` \| `abandoned` \| `completed` \| `archived`) |

## Narrative records (Story, Passage, Playthrough)

Stories are first-class World records nested under `stories/`:

```
stories/
  <story-id>.json          # Story record
  passages/<passage-id>.json
  playthroughs/<playthrough-id>.json
```

- **Story** anchors a narrative to the world via `world_entity_ids` (referential integrity enforced: every referenced entity must exist). `status` lifecycle: `draft → outlining → writing → review → accepted → compiled → archived`.
- **Passage** carries `story_id`, branching `choices` (each with `conditions`, `effects`, and optional `world_refs`), and provenance (`world_refs`, `evidence_ids`, `provenance.recipe_execution_id`). All refs are validated against canonical records.
- **Playthrough** is an append-only event log of one run: per-event `state_snapshot` and `rationale` (strategy, scored choices, reasons). Multiple playthroughs per story model divergent runs without contaminating canonical world truth.

The `stories/` directory is optional — worlds without narrative records validate unchanged. The companion [storygen](https://github.com/zloeber/storygen) engine consumes these records and compiles them to playable Twine 2 / SugarCube 2 HTML. See the [Narrative Universe Engine exploration](development/exploration-narrative-universe-engine.md).

## Participant epistemics (Participant, Knowledge)

World truth, participant knowledge, and participant belief are representable separately (ADR 0008 / graph-aware world engine exploration):

```
participants/
  <participant-id>.json    # Participant record
knowledge/
  <knowledge-id>.json      # Knowledge record (knows/believes edge)
```

- **Participant** identifies an inhabitant of the world: a human or an agent. Required: `display_name`, `participant_kind` (`human` | `agent`). Status lifecycle: `active → retired → archived`.
- **Knowledge** is the epistemic overlay: a participant `knows` or `believes` a target record (typically an Entity or an Assertion). Required: `participant_id`, `edge_type`, `target_id`. Optional fields: `confidence` (0–1), `since`, `via_evidence_ids`, `contradicted_by` (assertion ids — belief disagreement recorded without resolving it).
- Referential integrity enforced: `participant_id`, `target_id`, `via_evidence_ids`, and `contradicted_by` entries must reference existing records.
- **Belief never mutates world truth.** A `believes` edge with `contradicted_by` pointing at a world assertion records disagreement; the assertion stands on its own. World truth changes only through record lifecycle and proposal governance.
- `known_subgraph(world, participant_id)` derives the participant's view: directly known targets plus everything reachable through relationship edges. `traverse --participant <id>` restricts traversal to that view; edges outside it surface as exclusions (`not known to participant <id>`), not as data.
- Both directories are optional — worlds without participants validate unchanged.

## Participant goals and engagement (Goal)

Participant-owned objectives are first-class records (milestone G7):

```
goals/
  <goal-id>.json           # Goal record
```

- **Goal** is a participant's stated objective with a rationale — mirroring the Playthrough per-choice `rationale` pattern. Required: `participant_id`, `title`. Optional: `description`, `rationale`, `target_ids`, `evidence_ids`, `revision_count`, `revised_from`.
- **Revision is append-only**: `revise` marks the original `revised` and writes a successor record linked by `revised_from`. The original is never rewritten except for status/updated_at — goal history persists like navigation sessions.
- Status lifecycle: `active → revised → (active | abandoned | completed) → archived`.
- Referential integrity enforced: `participant_id`, `target_ids`, `evidence_ids`, and `revised_from` must reference existing records.
- The world does not validate goals; the participant's history does. `worldgen navigate engage PATH` derives deterministic behavioral indicators (sessions, playthroughs, goals, hypotheses, overlay growth) from these records — observable metrics, not scores.
- The `goals/` directory is optional — worlds without goals validate unchanged.

## Interpretation levels

Assertions use one of:

- `source_claim`
- `interpretation`
- `inference`
- `accepted`

Milestone 1 does not auto-promote to `accepted`.
