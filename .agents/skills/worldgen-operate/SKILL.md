---
name: worldgen-operate
description: >-
  Use when operating a Worldgen World Package: initialize or characterize a
  World, apply templates, ingest sources, discover constructs, review proposals,
  compile a task Context, or help an agent answer questions from a compiled
  Context. Trigger for phrases like "characterize this world", "compile context
  for…", "ingest ChatGPT export", "accept construct", or "use Worldgen for my
  agent". Do not use for changing Worldgen's own source code (use
  worldgen-development).
---

# worldgen-operate

Help a human (or their coding agent) build and use a **local World Package** with the `worldgen` CLI. Prefer commands over inventing files by hand.

## Absolute rules

1. **Do not invent accepted facts.** Characterization answers, template suggestions, constructs, and ingest extractions are proposals/candidates until `worldgen review accept`.
2. **Do not silently edit** `world.json` definition, proposals, or accepted records. Use CLI/recipes.
3. **Compiled Contexts are views**, not the World. Prefer `contexts/<id>.md` as agent task input.
4. **Obey `agent_constraints`** in the World definition and in compiled Context Markdown.
5. **No cloud or vector DB required.** Optional models (Ollama via LiteLLM) only when the user configures them.
6. Prefer **deterministic** paths unless the user asks for `--model`.
7. **`worldgen registry` is not `worldgen context`.** Registry manifests are preparation metadata. A missing KV cache is normal. Never copy a hypothetical branch scenario into entities or assertions.

## Orientation

Read only what you need:

- User guide: `docs/characterization-and-context.md`
- Context Registry: `docs/context-registry.md`
- Copy-paste prompts: `docs/examples/agent-prompts.md`
- Recipes: `docs/world-development-recipes.md`
- Quickstart: `README.md`

CLI entry: `uv run worldgen …` from a Worldgen checkout, or `worldgen` if installed.

## Standard workflow

```text
init → seed-foundation (optional) → characterize (+ accept)
  → template apply (+ accept, optional) → ingest → validate → index
  → constructs discover (+ accept selected) → context compile → give .md to agent
```

### Commands (cheat sheet)

```bash
worldgen init <world> --name "…" --description "…"
worldgen recipe run <world> seed-foundation --inputs-json '{…}'
worldgen characterize <world> --answers-json ./answers.json
worldgen review accept <world> <proposal-id>
worldgen definition show <world>
worldgen template list|show|apply <world> [home-infrastructure]
worldgen ingest <world> chatgpt_export|markdown_repo <path> --source-name … --origin …
worldgen validate <world> && worldgen index <world>
worldgen constructs discover <world>
worldgen constructs list <world> --status proposed
worldgen review accept|reject <world> <id>
worldgen context compile <world> "<task purpose>"
worldgen context show <world> <context-id> --format markdown
```

Recipes with execution history: `characterize-world`, `apply-template`, `ingest-source`, `discover-domains`, `discover-constructs`, `compile-context`. Recipes propose/compile; they do **not** accept.

## When helping an agent use a Context

1. Compile (or reuse) a Context for the user's task.
2. Point the agent at `contexts/<id>.md` (or paste it).
3. Instruct the agent to: obey constraints; treat statuses/interpretation levels as epistemic; show both sides of conflicts; cite evidence; not guess missing knowledge.
4. Do not tell the agent to mutate the World unless the human explicitly requests a review/accept flow.

## Explorer UI

Humans can browse and review a World locally: `uv sync --extra explorer && worldgen explore-ui PATH --open` (default `127.0.0.1:8765`). It supports knowledge search, bounded graph neighborhoods, constructs, sources, proposal accept/reject, Context compile, and read-only recipe history. Agents should still hand off compiled Context Markdown, and should not drive accept/reject through the UI on a human's behalf. See `docs/world-explorer.md`.

## Anti-patterns

- Hand-writing accepted assertions into `assertions/` to "save time"
- Treating co-occurrence relationships as proven dependencies
- Sending the entire World to a model instead of a compiled Context
- Accepting every construct without inspection
- Assuming characterization is required before ingest (it is not)
