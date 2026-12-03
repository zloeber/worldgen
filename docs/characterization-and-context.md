# Characterization, Constructs, and Context

This guide covers the workflow that turns a World into something an agent can use for a specific task:

```text
init -> characterize -> (template) -> ingest/records -> discover constructs -> review -> compile context -> agent
```

Everything here is local, filesystem-native, and deterministic by default. A model (LiteLLM, for example an Ollama server) is optional for characterization wording and construct discovery. It is never required, and `compile-context` never calls one. Nothing is accepted automatically: characterization, template applications, and constructs are all **proposals** that a human accepts or rejects.

Status: **implemented** for characterization, templates, construct discovery, review accept/reject, and context compilation. The World Explorer web UI is also implemented (section 8). **Deferred:** model-assisted context refinement, `reconcile-claims`, and transactional multi-file recipe writes.

## 1. Workflows

All commands accept a world path first. Use `uv run worldgen ...` from a checkout.

```bash
# 1. Create a world
worldgen init ./lab --name "Home Lab" --description "Home infrastructure"

# 2. Characterize: answers -> proposal -> human accept
worldgen characterize ./lab --answers-json ./answers.json       # prints {"proposal_id", "status": "proposed"}
worldgen review accept ./lab <proposal-id> --note "reviewed"    # writes world.json "definition"
worldgen definition show ./lab

# 3. Optionally apply a template (also a proposal)
worldgen template list ./lab
worldgen template show ./lab home-infrastructure
worldgen template apply ./lab home-infrastructure               # add --accept to accept immediately
worldgen review accept ./lab <template-proposal-id>

# 4. Bring in knowledge (unchanged commands)
worldgen ingest ./lab markdown_repo ./notes --source-name notes --origin file://notes
worldgen validate ./lab

# 5. Discover constructs and review them
worldgen constructs discover ./lab                              # proposals only; never accepted
worldgen constructs list ./lab --status proposed
worldgen constructs show ./lab <construct-id>
worldgen review accept ./lab <construct-id>                     # or: review reject

# 6. Compile a task-specific Context
worldgen context compile ./lab "Plex is down: restore media from the NAS backup"
worldgen context show ./lab <context-id> --format markdown
```

`--accept` on `characterize` and `template apply` is a convenience for the same typed accept path that `review accept` uses.

The same steps exist as recipes with execution history: `characterize-world`, `apply-template`, `discover-constructs`, and `compile-context` (`worldgen recipe run ./lab <recipe-id> --inputs-json '{...}'`). Recipes only propose or compile. They do not accept anything. The services work without the recipe runner, so direct CLI calls do not create execution records.

`seed-foundation` is unchanged and remains the minimal deterministic recipe. Characterization is separate and is never a prerequisite for ingestion.

## 2. Contracts

All contracts are additive. `contract_version` stays `1.0.0`; existing records remain valid. See `docs/development/adr-0005-characterization-constructs-and-context-contracts.md`.

### World `definition` (on `world.json`)

Written only when a `world_characterization` proposal is accepted. Keys:

| Key | Meaning |
| --- | --- |
| `version` | Definition version (`1.0.0`) |
| `purpose`, `scope` | Strings |
| `boundaries`, `intended_uses`, `source_expectations`, `agent_constraints`, `assumptions`, `open_questions` | Lists of strings |
| `terminology` | `[{term, aliases?, definition?}]`. Aliases widen task matching during context compilation |
| `template_applications` | Accepted template history (see below). Owned by template proposals and never dropped by a re-characterization |
| `provenance` | `method`, `answered_fields`, `proposal_id`, and `model_error` if an optional model failed |
| `updated_at` | Timestamp |

Answers are the user's own statements, not verified facts. They do not create Entity or Assertion records. `agent_constraints` flow into every compiled Context.

### Proposal types (additive enum values)

| `proposal_type` | Body | Accept side effect |
| --- | --- | --- |
| `world_characterization` | A definition body (sparse follow-ups allowed) | Merges into `world.json.definition`: blank fields keep previously accepted values, non-blank fields replace, `template_applications` is always preserved |
| `template_application` | `template` (id, version, source, content hash), `proposed_contributions`, `accepted_contributions` | Appends an entry to `definition.template_applications` |
| `semantic_construct` | `kind`, `label`, `description`, `member_entity_ids`, `supporting_evidence_ids`, `caveats`, `alternatives`, `overlaps`, `discovery_method`, `basis`, optional `model`, `supersedes`, `supersedes_accepted` | Marks the construct accepted and retires any accepted construct it replaces. No new entities, relationships, or assertions are created |

Accept and reject are typed per proposal type through `worldgen review accept|reject`. Rejected proposals apply no side effects. Types with no registered handler (for example `organizational_structure`) only change status. For `world_characterization`, `template_application`, and `semantic_construct`, accept lazily imports the owning module so the handler is always registered, and raises a clear error otherwise.

### Context (additive fields)

A compiled Context stays a `Context` record with its required fields. Optional fields added: `purpose`, `task_terms`, `relationship_ids`, `evidence_ids`, `construct_ids`, `compilation` (world id, state fingerprint, limits, input entity ids), `world_definition`, `agent_constraints`, expanded `entities` / `assertions` / `relationships` / `constructs` / `evidence`, `conflicts`, `selection_reasons`, `excluded`, `missing_knowledge`, `epistemic_notes`, `markdown_path`. Output is `contexts/<id>.json` plus a sibling `contexts/<id>.md`.

## 3. Templates

Templates are optional, additive suggestions for a kind of World. They are not schemas and enforce no ontology or layout.

- **Locations:** bundled at `src/worldgen/bundled_templates/<id>/<version>/template.json`; world-local at `<world>/templates/<id>/<version>/template.json`. A local template with the same `(id, version)` overrides the bundled one, and the resolution metadata (`source`, `path`, `content_hash`, `overrides_bundled`) says so.
- **Contributions:** `concepts`, `relationship_types`, `characterization_questions`, `source_types`, `operational_concerns`, `example_agent_tasks`, `context_hints`, `related_recipes`.
- **Application:** `template apply` writes a `template_application` proposal with proposed and accepted contribution snapshots. Use `--contribution-key` (repeatable) to accept only some fields. On accept, the applied template's id, version, content hash, and source are recorded in `definition.template_applications`. If no characterization exists yet, a template-only definition is created and marked `method: template_only`.
- **No sync:** editing a template later never rewrites an accepted application. Apply again to review the change.
- **Bundled example:** `home-infrastructure` (home lab / sysadmin) with concepts such as hosts, services, storage, DNS, certificates, and backups, plus relationship types like `runs_on`, `depends_on`, `backed_up_by`, and `exposed_via`.

## 4. Constructs

A semantic construct is a reviewable grouping over existing entities: a capability, system, concern, process, responsibility, or generic group. Constructs are interpretations, not new environment facts.

- **Deterministic stage (always):** candidates come from explicit relationship neighborhoods, shared assertions, repeated co-occurrence, and shared label terms. Explicit relationships are preferred. A member without supporting evidence is dropped.
- **Overlap is allowed.** An entity can belong to several constructs. `overlaps` lists the other active constructs that share members.
- **Optional model stage:** with `--model`, a bounded prompt (candidates plus existing constructs, not the whole World) may propose higher-level groupings. Output is schema-validated and rejected if it names unknown or unrelated records. A model failure falls back to the deterministic candidates and records `model_error`.
- **Incremental:** rerunning skips duplicates and rejected constructs, and a construct whose membership changed materially supersedes the earlier *proposed* one immediately. An earlier *accepted* construct stays accepted: the replacement records `supersedes` / `supersedes_accepted`, and the old construct becomes `superseded` only when the replacement is accepted.
- `discover-domains` (`worldgen propose`) is unchanged and independent.

Compiled Contexts and the Context Registry are different. `context compile` writes the task view described below. `worldgen registry` stores preparation metadata and cache status for that view or for other World inputs, and it does not replace this document. See `docs/context-registry.md`.

## 5. Context compilation and how an agent consumes it

`compile-context` assembles a bounded, purpose-driven view from existing records. It reads the filesystem only (no index, no vector database, no model) and does not modify canonical records.

Selection is by explicit `--entity-id` seeds, label/alias matches against the task, assertion text, terminology aliases from the definition, accepted construct matches, and graph proximity (explicit relationships first, up to two hops, then co-occurrence). Every included record has a reason in `selection_reasons`. Unrelated records, rejected or superseded records, and unaccepted constructs are excluded. `--max-entities` and `--max-assertions` bound the output, and anything cut is listed in `excluded` and `missing_knowledge`.

The result is deterministic: stable ordering and sorted-key JSON, with the id derived from the purpose, entity refs, limits, and a world-state fingerprint. Recompiling unchanged state is byte-identical.

**Consumption:** an agent does not need a Worldgen runtime. Give it `contexts/<id>.md` (or the JSON) as task context. The Markdown leads with world orientation and **agent constraints** from the definition, then lists entities, assertions, relationships, constructs, conflicts, evidence excerpts, and missing knowledge. Agents should:

1. Obey the listed agent constraints.
2. Treat assertions as claims with the status, interpretation level, confidence, and validity window shown, not as verified facts.
3. Treat conflicting assertions as unresolved. Both sides are shown and neither is picked.
4. Prefer explicit relationships over co-occurrence, and cite evidence ids and sources.
5. Treat constructs as interpretations with caveats.
6. Read `missing_knowledge` and ask or investigate rather than guess.

## 6. Provenance and epistemic preservation

Compilation keeps `status`, `interpretation_level`, `confidence`, `source_id`, `valid_from` / `valid_until`, evidence excerpts, `observed_at`, and `conflicts_with` as recorded. Nothing is promoted to accepted fact. Construct acceptance and context compilation never change the status of entities, relationships, assertions, or evidence.

## 7. Limitations

- Identity resolution is still conservative, so one real-world thing can appear as several candidate entities.
- Task matching is lexical (labels, aliases, terminology, assertion text) plus graph proximity. There is no semantic search.
- Template and characterization answers are not verified against the environment.
- Conflicts are surfaced, not resolved. `reconcile-claims` is still planned.
- Multi-file recipe writes are not transactional.
- Model-assisted steps (characterization wording, construct discovery) depend on the model's quality, are validated, and stay proposals. There is no model-assisted context refinement.
- A compiled Context is a snapshot. Changing the World produces a new id, and old Contexts are not deleted.

## 8. World Explorer

Run `uv sync --extra explorer` then `worldgen explore-ui PATH [--host 127.0.0.1] [--port 8765] [--open]`. The Explorer browses knowledge, a bounded graph neighborhood, constructs, sources, proposals, Contexts, and read-only recipe history, and it can accept/reject proposals and compile Contexts through the same services as the CLI. Browsing never writes. Full guide: **`docs/world-explorer.md`**. Design and plan: `docs/superpowers/specs/2026-11-29-world-explorer-design.md`, `docs/superpowers/plans/2026-11-29-world-explorer.md`.

## 9. Agent prompts

Copy-paste prompts for characterizing Worlds, compiling Contexts, and handing Context Markdown to another agent: **`docs/examples/agent-prompts.md`**. Operating skill: `.agents/skills/worldgen-operate/SKILL.md`.

## 10. Worked example (no network)

The test fixture `tests/home_infra.py` (data in `tests/fixtures/home_infra_world/seed.json` and `answers.json`) builds a synthetic home lab with Proxmox, Plex, a NAS, a backup job, DNS, a proxy, and a UPS, including explicit and co-occurrence relationships and conflicting backup-schedule claims. `tests/test_home_infra_e2e.py` runs the full flow above through the CLI with model calls disabled. For the task "Plex is down: restore the media library from the NAS backup", the compiled Context includes Plex, the NAS, Proxmox, the backup job, and the accepted "Plex group" construct. It excludes the router, shows both conflicting backup schedules, and carries the "never reboot the NAS" constraint.
