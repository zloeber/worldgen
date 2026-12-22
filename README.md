# Worldgen

**A local-first world model for agents and humans — your environment, reconciled into one inspectable corpus.**

Worldgen turns the scattered artifacts of your working life — ChatGPT exports, Markdown repositories, Kubernetes clusters, Ansible facts, ArgoCD applications — into a persistent **World Package**: a filesystem-native, provenance-tracked model of an environment that agents can query and humans can audit. No SaaS, no vector-database lock-in, no black box. Just versioned JSON and JSONL you own, indexable with SQLite, browsable in a local web UI, and portable between machines and runtimes.

## Why Worldgen

Most knowledge tooling forces a choice: a rigid ontology you design up front, or an embedding soup you can't explain. Worldgen takes a third path:

- **Ontology-light, not ontology-less.** Start with minimal universal primitives — Sources, Observations, Entities, Relationships, Assertions, Evidence, Contexts, Proposals — and let useful structure emerge from the data itself.
- **Evidence before assertion.** Every claim carries its origin. The system can tell you what it knows, why it believes it, what remains uncertain, and how its understanding changed.
- **Human-governed acceptance.** Ingestion produces *candidates*. Nothing becomes accepted knowledge until you run `worldgen review accept`. Agents never silently promote their own assumptions into facts.
- **Deterministic where possible.** Ingestion, indexing, and Context compilation are reproducible from source bytes alone. LLM interpretation is optional, offline-capable (Ollama, any LiteLLM provider), and never required.
- **Filesystem-native.** The canonical form is human-readable JSON/YAML/JSONL in a directory tree. Git-friendly, rebuildable via a generated `rebuild.sh`, independent of any vendor, database, or agent runtime.

## Scope

Worldgen is deliberately narrow:

| It is | It is not |
| --- | --- |
| An ingestion + reconciliation pipeline for environments you control | A hosted knowledge service |
| A canonical record format with provenance (World, Source, Observation, Entity, Relationship, Assertion, Evidence, Context, Proposal) | A vector store or embedding database |
| Deterministic indexing (SQLite rebuild from canonical files) | An agent framework or orchestration runtime |
| Purpose-driven Context compilation for feeding agents | A chat UI or RAG endpoint |
| Local governance: proposals, review, conflict detection | A multi-tenant or collaborative server |

Source adapters today:

- `chatgpt_export` — a directory, `conversations.json`, split `conversations-*.json` files, or the original `.zip` data export
- `markdown_repo` — a Markdown repository (for Hermes-style source repositories)
- `kubernetes_cluster` — any `kubectl get <kind> -o json` output (single object, List, or a directory of JSON files); extracts nodes (Ready condition), pods and PVCs (phase), services (clusterIP), and ingresses (host + paths)
- `ansible_facts` — a gathered-facts tree (`<host>/setup/facts.json`, optional `k8s/`, `nfs/`, `argocd/` tier directories); extracts hostname, distribution, kernel, vCPU count, plus embedded k8s/NFS/ArgoCD observations from captured command output
- `argocd_applications` — `argocd app list -o json` or a directory of Application JSON; extracts sync status, health, and tracked repository@revision per app

The adapter interface is open; new sources are adapters, not plugins.

```bash
# Live infrastructure state, ingested deterministically (no model required)
worldgen ingest ./my-world kubernetes_cluster ./cluster-dump --source-name "home-cluster" --origin "kubectl://home-cluster"
worldgen ingest ./my-world argocd_applications ./argocd-apps.json --source-name "argocd" --origin "argocd://home-cluster"
worldgen ingest ./my-world ansible_facts ./facts --source-name "ansible-facts" --origin "ansible://home-lab"
```

## Fast install

Requires Python ≥ 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv tool install worldgen        # CLI on your PATH
# or, from a clone:
uv sync
```

Build your first World in under a minute:

```bash
worldgen init ./my-world --name "My World" --description "Everything I know about my home lab"
worldgen ingest ./my-world chatgpt_export ./chatgpt-export.zip --source-name "ChatGPT" --origin "export://chatgpt"
worldgen ingest ./my-world markdown_repo ./my-notes --source-name "notes" --origin "file://notes"
worldgen validate ./my-world
worldgen index ./my-world
worldgen propose ./my-world
worldgen explore ./my-world summary
```

Want a browser? The World Explorer is an optional extra:

```bash
uv tool install 'worldgen[explorer]'
worldgen explore-ui ./my-world --open
```

Already have a World Package? The generated `rebuild.sh` inside it wipes the regenerable corpus and re-ingests every tracked raw source deterministically — clone the repo, pull, and run it.

## The core loop

```
init → ingest sources → validate → index → propose → review accept → compile contexts
```

1. **Init** scaffolds a World Package with a convention `.gitignore` and `rebuild.sh`.
2. **Ingest** adapters parse sources into Observations with provenance; entity extraction and conflict detection run deterministically. An optional `--model` flag adds LiteLLM interpretation (candidate assertions only).
3. **Validate** checks every record against the versioned data contract.
4. **Index** rebuilds `indexes/sqlite/world.db` from canonical files — the index is derived, never canonical.
5. **Propose** generates organizational proposals (conceptual domains, connected components). Characterization, templates, and constructs are proposals too.
6. **Review** is governance: `worldgen review accept|reject` is the only path to accepted knowledge.
7. **Compile** assembles purpose-driven **Contexts** — bounded, evidence-backed prompt material for agents — and the Context Registry prepares, versions, and resumes them.

## Example use case: narrative universes

Worldgen's record substrate works for fiction as well as infrastructure. A World Package can hold characters, locations, factions, events, and secrets alongside its infrastructure entities — and a companion project, **[storygen](https://github.com/zloeber/storygen)**, consumes that substrate to generate playable interactive fiction:

- Stories live as first-class artifacts nested in the world package (`stories/<story-id>/`), with their own `Story`, `Passage`, and `Playthrough` records.
- Passages carry provenance: every generated scene references the world entities and assertions it was grounded in.
- Canonical world truth stays separate from playthrough state — multiple stories can share one world without contaminating each other.
- Output compiles to standalone playable HTML (Twine 2 / SugarCube 2 / Twee 3), with deterministic graph validation and automated playtesting across five player personalities.

The full architectural exploration — why stories fit Worldgen's model, the record design, the recipe workflow, and the roadmap — lives in [Narrative Universe Engine](docs/development/exploration-narrative-universe-engine.md).

## Documentation

Full site: **https://zloeber.github.io/worldgen/**

- [Charter](docs/charter.md) — mission, philosophy, scope
- [Data contract v1](docs/data-contract-v1.md) — canonical record schema
- [Recipes](docs/world-development-recipes.md) — filesystem-native world operations
- [Characterization & Context](docs/characterization-and-context.md) — definitions, templates, constructs, compilation
- [Navigation](docs/navigation.md) — addressing and walking a World by address (ADR 0007)
- [Context Registry](docs/context-registry.md) — prepared model contexts (ADR 0006)
- [World Explorer](docs/world-explorer.md) — local web UI
- [Agent prompts](docs/examples/agent-prompts.md) — copy-paste prompts for agents operating Worlds
- [Sources](docs/examples/sources.md) — all source types: ChatGPT exports, markdown repos, infrastructure, and adding new adapters
- [Narrative Universe Engine](docs/development/exploration-narrative-universe-engine.md) — storygen: branching interactive fiction on the Worldgen substrate
- [ADRs](docs/development/) — foundation decisions, development scaffold, CI/release, registry, navigation

## Development

```bash
task setup       # once: toolchain via mise + git pre-push hook
task prepush     # lint + tests + demo drift check (required before push)
```

CI runs unit tests, ruff, pip-audit, bandit, and `uv build` on every push and PR. Pushes to `main` cut semver tags from commit-subject prefixes and publish to PyPI via trusted publishing.

## License

See repository for licensing terms.