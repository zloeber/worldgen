# Worldgen Decisions Index

## Accepted ADRs

- `docs/development/adr-0001-world-foundation-decisions.md`  
  Milestone 1 foundation decisions: canonical format, contract versioning, raw-source handling, idempotent ingestion, derived SQLite index, proposal methods, claim-state separation.

- `docs/development/adr-0002-development-context-scaffold.md`  
  Development guidance scaffold decision: lightweight `.pattern/` context + continuity + patterns and `worldgen-development` skill; no Patternmaker runtime dependency; no development-bootstrap world recipe.

- `docs/development/adr-0003-click-uv-and-optional-litellm.md`  
  Click CLI, uv/hatchling packaging, real ChatGPT export layouts, and optional LiteLLM interpretation aimed at a network Ollama server. Default ingestion stays deterministic.

- `docs/development/adr-0004-ci-and-semantic-release.md`  
  GitHub Actions for tests, lint, and security scans. Package versions come from git tags, and commit-subject prefixes choose the next semver tag.

- `docs/development/adr-0005-characterization-constructs-and-context-contracts.md`  
  Additive contracts: `world_characterization`, `template_application`, and `semantic_construct` proposal types, an optional `world.json` `definition` block, typed acceptance handlers, and deterministic Context compilation.

- `docs/development/adr-0006-context-registry.md`  
  Context Registry manifests are operational metadata under `context_registry/`, not canonical `Context` records. KV cache status comes only from a backend. The default backend is metadata-only.

- `docs/development/adr-0007-world-navigation.md`  
  Navigation addresses and walks existing records. Sessions under `navigation/` store references, paths, and decisions. They are not a second knowledge graph. Domain is a name for a construct or terminology entry, not a new record kind.

## Decision status notes

- **Established implementation:** what is in `src/worldgen/` + tests.
- **Accepted architecture decisions:** ADRs in `docs/development/`.
- **Future/proposed direction:** `docs/architecture/personal-world-poc.md` and roadmap items not yet implemented.

## Attribution

The scaffold approach was adapted from concepts in `zloeber/patternmaker` (MIT License) and tailored to Worldgen's existing architecture and constraints.
