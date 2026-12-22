# Worldgen Agent Entry Point

Worldgen builds a **local-first, filesystem-native** world model with deterministic ingestion, explicit provenance, and human-governed acceptance of knowledge.

## Which skill?

| Goal | Skill |
| --- | --- |
| Change Worldgen itself (`src/`, tests, contracts, CI) | `.agents/skills/worldgen-development/SKILL.md` |
| Operate a World / compile Contexts / agent handoff | `.agents/skills/worldgen-operate/SKILL.md` |
| Add a new source type adapter | `.agents/skills/worldgen-add-source/SKILL.md` |
| Copy-paste agent prompts | `docs/examples/agent-prompts.md` |

## Before any repository change

1. Read `.pattern/ROUTER.md`.
2. Read `.pattern/continuity/CURRENT.md`.
3. Inspect relevant implementation and tests directly.

## Delivery workflow (required)

All substantive Worldgen development lands through a **feature branch and pull request to `main`**. Do not commit implementation work directly on `main`.

1. Start from an up-to-date `main`.
2. Create a focused branch (for example `feat/…`, `fix/…`, `docs/…`).
3. Implement, test, and update continuity/docs as needed on that branch.
4. Run `task prepush` (lint + tests) before every push; `task setup` installs the git pre-push hook.
5. Push the branch and open a PR targeting `main`.
6. Merge only via the PR (after checks/review as applicable).

Trivial exception: the human may explicitly ask for a docs-only or meta commit on `main`; otherwise prefer a PR. See `.pattern/context/conventions.md` and `.agents/skills/worldgen-development/SKILL.md`.

Working rules:
- Treat implemented behavior in `src/` and `tests/` as authoritative over proposals.
- Distinguish clearly between implemented behavior, accepted decisions, and future proposals.
- Document meaningful architectural or workflow changes in `.pattern/context/*`, continuity files, and ADRs when needed.
- Do not rewrite durable decisions silently; surface conflicts explicitly.
- Never silently promote inference or characterization answers to accepted knowledge.

Project context, patterns, decisions, and development continuity live under `.pattern/`.
