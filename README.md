# Worldgen

Milestone 1 now includes a functioning local-first prototype that can initialize a World Package, ingest synthetic sources, preserve provenance, extract candidate knowledge, build a deterministic SQLite index, and generate emergent organizational proposals.

## Core docs

- `docs/charter.md`
- `docs/architecture/personal-world-poc.md`
- `docs/development/adr-0001-world-foundation-decisions.md`
- `docs/development/adr-0002-development-context-scaffold.md`
- `docs/development/adr-0004-ci-and-semantic-release.md`
- `docs/development/adr-0005-characterization-constructs-and-context-contracts.md`
- `docs/data-contract-v1.md`
- `docs/world-development-recipes.md`
- `docs/characterization-and-context.md` (characterize, templates, constructs, context compilation)
- `docs/context-registry.md`
- `docs/navigation.md` (addresses, traversal, sessions; ADR 0007)
- `docs/examples/agent-prompts.md` (copy-paste prompts for agents operating Worlds / consuming Contexts)
- `docs/world-explorer.md` (local World Explorer UI: `worldgen explore-ui`)
- `docs/superpowers/specs/2026-11-29-world-explorer-design.md` (World Explorer UI design)

## Development orientation

Local checks before push: `task setup` (once) then `task prepush` (lint + tests). Git and Cursor hooks enforce this.

Worldgen now includes a lightweight repository-native development scaffold:

- Root entrypoint: `AGENTS.md`
- Project router: `.pattern/ROUTER.md`
- Focused context and decision index: `.pattern/context/`
- Evidence-backed patterns: `.pattern/patterns/`
- Development continuity: `.pattern/continuity/`
- Skills: `.agents/skills/worldgen-development/SKILL.md` (repo development), `.agents/skills/worldgen-operate/SKILL.md` (operate a World / agent Contexts)

This scaffold is inspired by Patternmaker concepts and adapted for Worldgen's existing architecture without introducing external runtime dependencies.

## Implementation highlights

- Canonical, versioned JSON contract for: World, Source, Observation, Entity, Relationship, Assertion, Evidence, Context, Proposal.
- World package initializer with local raw-source gitignore defaults.
- Idempotent ingestion with source content hashing and deterministic IDs.
- Source adapters:
  - ChatGPT export adapter for a directory, `conversations.json`, split `conversations-*.json` files, or a data-export zip
  - Markdown repository adapter (for Hermes-style source repositories)
  - Kubernetes cluster adapter for `kubectl get ... -o json` output (single object, List, or a directory of JSON files); extracts nodes (Ready condition), pods and PVCs (phase), services (clusterIP), and ingresses (host + paths)
  - Ansible facts adapter for a gathered-facts tree (`<host>/setup/facts.json`, optional `k8s/`, `nfs/`, `argocd/` tier directories); extracts hostname, distribution, kernel, vCPU count, plus embedded k8s/NFS/ArgoCD observations from captured command output
  - ArgoCD applications adapter for `argocd app list -o json` or a directory of Application JSON; extracts sync status, health, and tracked repository@revision per app
- Provenance-preserving observation/evidence/assertion pipeline.
- SQLite index rebuild from canonical files (`indexes/sqlite/world.db`).
- Two independent organizational proposal approaches:
  - token-frequency conceptual domains
  - relationship connected components
- Click CLI commands for init, ingest, validate, index, propose, explore, explore-ui, review, characterize, template, constructs, context, registry, and navigate.
- Optional LiteLLM interpretation during ingest, including an Ollama server on the network. Ingestion stays deterministic when no model is configured.
- First-class filesystem-native recipe definitions and execution history (`recipes/definitions`, `recipes/executions`).
- Recipe CLI for discovery, composition, execution, and history inspection.
- World characterization (`world.json` `definition`), optional templates, semantic construct discovery, typed proposal accept/reject, and deterministic purpose-driven Context compilation for agents. See `docs/characterization-and-context.md` and `docs/examples/agent-prompts.md`.
- World Explorer local web UI (`worldgen explore-ui`, optional `explorer` extra): browse knowledge, bounded graph neighborhoods, constructs, sources, proposals (accept/reject), Contexts (compile), read-only navigation, and read-only recipe history. See `docs/world-explorer.md` and `docs/navigation.md`.

## Quickstart

Open the checked-in demo World (synthetic home lab) in the Explorer with no build step:

```bash
uv sync --extra explorer
task explore-ui WORLD=examples/demo-world OPEN=1
```

Regenerate it from the fixture with `task demo:rebuild`. `task demo:check` fails if it drifts.

To build your own World from scratch:

```bash
uv sync
uv run worldgen init ./demo-world --name "Demo World" --description "Synthetic demo"
uv run worldgen ingest ./demo-world chatgpt_export ./tests/fixtures/chatgpt_export --source-name "chatgpt fixture" --origin "fixture://chatgpt"
uv run worldgen ingest ./demo-world markdown_repo ./tests/fixtures/hermes_repo --source-name "hermes fixture" --origin "fixture://hermes"
uv run worldgen validate ./demo-world
uv run worldgen index ./demo-world
uv run worldgen propose ./demo-world
uv run worldgen explore ./demo-world summary
uv run worldgen explore ./demo-world assertions
uv run worldgen explore ./demo-world proposals
uv sync --extra explorer && uv run worldgen explore-ui ./demo-world --open   # local web UI
uv run worldgen review ./demo-world conflicts
uv run worldgen recipe list ./demo-world
uv run worldgen recipe compose ./demo-world discover-domains
uv run worldgen recipe run ./demo-world seed-foundation --inputs-json '{"perspective":"personal","purpose":"Build a traceable world","boundaries":["fixtures"],"principles":["evidence always"],"discovery_agenda":["ingest and reconcile"]}'
uv run worldgen recipe run ./demo-world ingest-source --inputs-json '{"source_type":"chatgpt_export","source_name":"chatgpt fixture","source_path":"./tests/fixtures/chatgpt_export","origin":"fixture://chatgpt"}'
uv run worldgen recipe history ./demo-world
```

### Characterize, discover constructs, and compile context

Characterization, template applications, and constructs are proposals. Nothing is accepted until you run `review accept`.

```bash
uv run worldgen characterize ./demo-world --answers-json ./answers.json
uv run worldgen review accept ./demo-world <proposal-id>
uv run worldgen definition show ./demo-world
uv run worldgen template list ./demo-world
uv run worldgen template apply ./demo-world home-infrastructure
uv run worldgen review accept ./demo-world <template-proposal-id>
uv run worldgen constructs discover ./demo-world
uv run worldgen constructs list ./demo-world --status proposed
uv run worldgen review accept ./demo-world <construct-id>
uv run worldgen context compile ./demo-world "Plex is down: restore media from the NAS backup"
uv run worldgen context show ./demo-world <context-id> --format markdown
```

The matching recipes are `characterize-world`, `apply-template`, `discover-constructs`, and `compile-context`. The offline home-infrastructure fixture and end-to-end test are `tests/home_infra.py` and `tests/test_home_infra_e2e.py`.

`worldgen registry` is a separate index of prepared model contexts (`context_registry/<id>.json`). It references compiled Contexts and other World records, fingerprints them, and records whether an inference backend currently has a reusable KV cache. The default backend stores no cache. See `docs/context-registry.md`.

A ChatGPT data export can be a directory, a `conversations.json` file, split `conversations-*.json` files, or the original `.zip`. Text is kept from message parts, code, and user context. Image-only parts are skipped. Unix timestamps are stored as UTC date-times.

### Infrastructure sources

Worldgen ingests live infrastructure state alongside conversation and notes sources. All five source types: `chatgpt_export`, `markdown_repo`, `kubernetes_cluster`, `ansible_facts`, `argocd_applications`.

```bash
# Kubernetes: any `kubectl get <kind> -o json` output (object, List, or directory of JSON files)
uv run worldgen ingest ./worlds/home-lab kubernetes_cluster ./cluster-dump \
  --source-name "home-cluster" --origin "kubectl://home-cluster"

# ArgoCD: `argocd app list -o json` or a directory of Application JSON files
uv run worldgen ingest ./worlds/home-lab argocd_applications ./argocd-apps.json \
  --source-name "argocd" --origin "argocd://home-cluster"

# Ansible gathered facts: a directory tree shaped <host>/<tier>/*.json
#   <host>/setup/facts.json   -> hostname, distribution, kernel, vcpus
#   <host>/k8s/*.json         -> embedded kubectl JSON output (captured stdout)
#   <host>/nfs/*.json         -> captured `showmount -e` / mount output
#   <host>/argocd/*.json      -> captured ArgoCD JSON output
uv run worldgen ingest ./worlds/home-lab ansible_facts ./facts \
  --source-name "ansible-facts" --origin "ansible://home-lab"
```

Observations are extracted deterministically (no model required); `--model` can be added for interpretation. Example fixtures for each type live in `tests/fixtures/ansible_facts/` and the adapter behavior is covered by `tests/test_infra_adapters.py`.

## Packaging

```bash
uv sync
uv build
```

`uv build` writes an sdist and wheel under `dist/`. The package version comes from git tags via hatch-vcs. A tagged commit builds as that version, and later commits build as the next development version. If git metadata is unavailable, the version falls back to `0.1.0`. The `worldgen` console script points at the Click command group.

## CI and releases

GitHub Actions runs unit tests, ruff, pip-audit, bandit, and `uv build` on pushes and pull requests. Pushes to `main` read commit subjects and create a semver tag when one of these prefixes is present:

| Subject prefix | Version bump |
| --- | --- |
| `feat!:`, `fix!:`, or `BREAKING CHANGE` | major |
| `feat:` or `feat(scope):` | minor |
| `fix:`, `refactor:`, `perf:`, with an optional scope | patch |

Other subjects, including `docs:`, `ci:`, and `chore:`, do not publish a release. A tag push builds the distributions, publishes them to TestPyPI and PyPI, and attaches them to the GitHub release. Publishing expects the `testpypi` and `production` GitHub environments with PyPI trusted publishing. Set `PAT_TOKEN` so the tag push can start that publish workflow.

```bash
uv run pytest
uv run ruff check src/worldgen tests
uv run ruff format --check src/worldgen tests
uv run pip-audit
uv run bandit -r src/worldgen -ll -c pyproject.toml
```

## Optional model interpretation

Parsing a ChatGPT export does not require a model. To ask LiteLLM for additional candidate entities and assertions, pass a model and, when needed, the server URL. For Ollama on another machine:

```bash
uv run worldgen ingest ./demo-world chatgpt_export ./chatgpt-export.zip \
  --source-name "ChatGPT export" \
  --origin "export://chatgpt" \
  --model ollama/llama3.1 \
  --model-api-base http://192.168.1.20:11434
```

`WORLDGEN_MODEL` and `WORLDGEN_MODEL_API_BASE` provide the same values. When the API base flag is omitted, `OLLAMA_API_BASE` is used. Interpretations are stored as candidate or conflicting assertions with `interpretation_level` set to `interpretation`. They are not accepted automatically. The same model and server are not called again while the source bytes are unchanged.

## Testing

The test suite uses synthetic fixtures only:

```bash
uv run pytest
```

Coverage includes:

- Duplicate entity detection
- Alias handling
- Cross-source identity reconciliation
- Conflicting assertions
- Provenance preservation
- Repeated ingestion and idempotence
- Index rebuilding
- Organizational proposal generation
- Validation of malformed records
- Characterization, templates, constructs, and context compilation, including an offline home-infrastructure end-to-end workflow