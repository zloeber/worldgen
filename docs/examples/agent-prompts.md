# Example prompts for agents using Worldgen

Copy-paste these into Cursor, Claude Code, or another agent that can run shell commands in a checkout that has Worldgen installed (`uv sync`). Adjust paths, names, and tasks.

Related: `docs/characterization-and-context.md`, skill `.agents/skills/worldgen-operate/SKILL.md`.

---

## 1. Bootstrap a home-lab World

```text
Use Worldgen to create a local World for my home network.

1. Run: uv run worldgen init ./worlds/home-lab --name "Home Lab" --description "Home network and services"
2. Write answers.json with purpose, scope, boundaries, intended_uses, source_expectations, agent_constraints, assumptions, and open_questions based on this brief: [PASTE BRIEF]
3. Run characterize with --answers-json, then show me the proposal id and wait for my approval before review accept.
4. List templates and apply home-infrastructure as a proposal (do not --accept until I say so).
5. Summarize what was proposed vs what still needs my accept.

Rules: do not invent accepted facts; do not edit world.json by hand; keep agent_constraints explicit (e.g. never change firewall rules without approval).
```

---

## 2. Ingest knowledge safely

```text
Ingest sources into ./worlds/home-lab with Worldgen.

- ChatGPT export at: [PATH]
- Markdown notes at: [PATH]

For each source run worldgen ingest with a clear --source-name and --origin.
Then validate and rebuild the index.
Report observation/entity/assertion counts and any conflicting assertions (worldgen review show conflicts).
Do not accept candidates. Do not call a model unless I pass WORLDGEN_MODEL.
```

---

## 3. Discover and review constructs

```text
In ./worlds/home-lab, run worldgen constructs discover (deterministic only).
List proposed semantic_construct proposals with titles, member labels, and evidence counts.
Recommend which 2–3 I should accept first and why, noting overlaps and caveats.
Do not run review accept until I name the ids.
```

---

## 4. Compile Context for a sysadmin task (give to another agent)

```text
Compile a Worldgen Context for this task against ./worlds/home-lab:

"Plex is buffering. Check whether the media library path, NAS share, and backup job state explain it. Do not reboot the NAS."

Steps:
1. worldgen context compile ./worlds/home-lab "<task>"
2. worldgen context show ./worlds/home-lab <context-id> --format markdown
3. Save or print the path to contexts/<id>.md

Then draft a short handoff prompt for a separate ops agent that:
- must obey agent_constraints in the Context
- must treat assertion statuses and interpretation_level as epistemic, not ground truth
- must present conflicting claims side by side
- must cite evidence ids
- must not mutate the World
```

---

## 5. Handoff prompt: consume a compiled Context (no Worldgen required)

Use after you have `contexts/<id>.md`. Paste into any agent:

```text
You are helping with a local infrastructure task. Your only world knowledge is the attached Worldgen Context Markdown.

Rules:
1. Obey every item under Agent constraints.
2. Treat each assertion as a claim with the given status, interpretation_level, confidence, and validity window—not as verified fact.
3. If conflicts are listed, present both sides; do not pick a winner unless the human decides.
4. Prefer explicit relationships over co-occurrence.
5. Cite evidence ids / source references when you rely on a claim.
6. Constructs are interpretive groupings with caveats—not environment entities themselves.
7. If missing_knowledge is listed, say what is unknown instead of guessing.
8. Do not invent hosts, IPs, credentials, or topology absent from the Context.
9. Do not claim you changed the World; you have no Worldgen write access in this session.

Task: [PASTE USER TASK]

Context:
[PASTE contexts/<id>.md OR attach the file]
```

---

## 6. Re-characterize after learning more

```text
We learned new boundaries for ./worlds/home-lab: [NEW FACTS].
Create a sparse answers.json that only updates the changed fields (e.g. boundaries, open_questions, agent_constraints).
Run worldgen characterize --answers-json … and show the proposal.
After I accept, confirm definition show merged correctly (prior purpose/scope preserved if we left them blank).
```

---

## 7. Recipe-history audit

```text
For ./worlds/home-lab, run worldgen recipe history and summarize the last executions:
recipe id, status, whether model_metadata was set, and whether outputs were proposals vs compiles.
Do not re-run recipes unless I ask.
```

---

## 8. End-to-end dry run with the fixture (no personal data)

The generated, checked-in result of this flow is `examples/demo-world/` (open it with `task explore-ui WORLD=examples/demo-world`). Regenerate it with `task demo:rebuild`.

```text
Using the Worldgen repo tests only (no network, no model):

1. From the repo root, use Python to call tests.home_infra.build_home_infra_world on a temp directory OR follow tests/test_home_infra_e2e.py as a script outline.
2. Characterize with tests/fixtures/home_infra_world/answers.json, accept, apply home-infrastructure, discover constructs, compile context for:
   "Plex is down: restore the media library from the NAS backup"
3. Show that the Context includes Plex/NAS/backup material, surfaces conflicting backup schedules, and carries the never-reboot-NAS style constraint from answers.

Prefer: uv run pytest tests/test_home_infra_e2e.py -q
```

---

## 9. Navigate, then resume without the chat

```text
Using a disposable copy of the home-infrastructure fixture (scripts/demo_navigation.py or tests/test_navigation.py):

1. worldgen navigate locate "Investigate NAS backup failures"
2. Resolve entity/e-nas and the alias "storage box". Do not pick an ambiguous address.
3. Traverse from the NAS along backed_up_by. Read the path reasons.
4. worldgen navigate reflect on the backup-recovery construct. Recommendations are not facts.
5. Expand, then focus onto the construct. The focus result must say what was excluded.
6. Register and prepare the resulting Context with worldgen registry. A metadata-only prepare is not a cache hit.
7. Checkpoint the navigation session, complete it, and resume it in a fresh turn.
8. After a new assertion is ingested, resume should report needs_refresh. An omission is not a conflict.

Do not copy entities into the session. Do not treat a hypothetical simulate branch as observed knowledge.
```

---

## Notes for prompt authors

- Prefer **task-specific Contexts** over dumping `entities/` into the agent.
- Keep **human accept** in the loop for characterization, templates, and constructs.
- Point agents at **Markdown Context** so they need no Worldgen dependency.
- When Explorer UI ships (`worldgen explore-ui`), browsing still must not replace review contracts for acceptance.
