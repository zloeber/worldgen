# Worldgen Agent Entry Point

Worldgen builds a **local-first, filesystem-native** world model with deterministic ingestion, explicit provenance, and human-governed acceptance of knowledge.

## Which skill?

| Goal | Skill |
| --- | --- |
| Change Worldgen itself (`src/`, tests, contracts, CI) | `.agents/skills/worldgen-development/SKILL.md` |
| Operate a World / compile Contexts / agent handoff | `.agents/skills/worldgen-operate/SKILL.md` |
| Copy-paste agent prompts | `docs/examples/agent-prompts.md` |

## Before any repository change

1. Read `.pattern/ROUTER.md`.
2. Read `.pattern/continuity/CURRENT.md`.
3. Inspect relevant implementation and tests directly.

Working rules:
- Treat implemented behavior in `src/` and `tests/` as authoritative over proposals.
- Distinguish clearly between implemented behavior, accepted decisions, and future proposals.
- Document meaningful architectural or workflow changes in `.pattern/context/*`, continuity files, and ADRs when needed.
- Do not rewrite durable decisions silently; surface conflicts explicitly.
- Never silently promote inference or characterization answers to accepted knowledge.

Project context, patterns, decisions, and development continuity live under `.pattern/`.
