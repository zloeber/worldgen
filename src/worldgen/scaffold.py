"""World scaffolding: track what is not idempotently regenerable.

Every World follows one contract: sources under ``sources/raw/`` are tracked in git because
they are the ingest input and not idempotently regenerable, while the corpus (entities,
observations, assertions, evidence, relationships, indexes, contexts, proposals) is derived
and regenerable. ``init_world`` scaffolds that contract:

- ``.gitignore`` keeps ``sources/raw/`` tracked and ignores the regenerable corpus dirs.
- ``rebuild.sh`` wipes the regenerable corpus, the source manifests, and the ingest log, then
  re-ingests every raw source deterministically (no LLM), rebuilds the index, and validates.
  Worldgen ingest is idempotent by content hash, so wiping only the corpus would make ingest
  skip everything and leave an empty World; the manifests must go too.

``rebuild.sh`` is world-agnostic: it re-ingests each ``sources/manifests/<source_id>.json``
against its raw copy under ``sources/raw/<source_id>/``, so worlds with any mix of source
types rebuild without world-specific knowledge. Worlds with live exports (cluster snapshots,
fact gathering) extend the ``--refresh`` hook in their own copy of the script.
"""

from __future__ import annotations

import stat
from pathlib import Path

# Regenerable corpus dirs. Everything here is rebuilt from sources/raw/ by rebuild.sh.
REGENERABLE_CORPUS_DIRS = (
    "entities",
    "observations",
    "assertions",
    "evidence",
    "relationships",
    "indexes",
    "contexts",
    "proposals",
)

GITIGNORE_TEMPLATE = """\
# sources/raw/ is TRACKED — it is the ingest input and not idempotently regenerable.

# Regenerable corpus — rebuilt by ./rebuild.sh (re-ingests tracked sources/raw/).
entities/
observations/
assertions/
evidence/
relationships/
indexes/
contexts/
proposals/
__pycache__/
"""

REBUILD_SCRIPT_TEMPLATE = """\
#!/usr/bin/env bash
# rebuild.sh — regenerate this World's corpus from tracked sources/raw/.
#
# Default mode: deterministic re-ingest (no LLM, no cluster access needed).
#   Wipes the regenerable corpus, source manifests, and ingest log, then re-ingests
#   every raw source, rebuilds the index, and validates.
#
#   Worldgen ingest is idempotent by content hash, so wiping only the corpus would
#   make ingest skip everything and leave an empty World; the manifests must go too.
#
# --refresh hook: worlds with live exports (cluster snapshots, fact gathering) should
#   regenerate fresh sources under sources/raw/ here before the wipe runs.
#
# Usage:
#   ./rebuild.sh            # rebuild from tracked raw sources
#   ./rebuild.sh --refresh  # regenerate live exports first (edit this script per world)

set -euo pipefail

WORLD_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORLDGEN_BIN="${WORLDGEN_BIN:-worldgen}"

REFRESH=0
[[ "${1:-}" == "--refresh" ]] && REFRESH=1

cd "$WORLD_DIR"

if [[ "$REFRESH" -eq 1 ]]; then
  echo "==> Refreshing live exports..."
  # TODO per world: regenerate fresh sources under sources/raw/ here, e.g.
  #   kubectl get nodes,deployments,services -A -o json > sources/raw/<source-id>/k8s-export.json
  echo "    (no refresh hook configured; keeping existing sources/raw/)"
fi

# Snapshot manifests before wiping: ingest is idempotent by content hash, so the
# manifests must be removed for re-ingest to happen, but they describe what to re-ingest.
shopt -s nullglob
SNAPSHOT=$(mktemp -d)
for manifest in "$WORLD_DIR"/sources/manifests/*.json; do
  cp "$manifest" "$SNAPSHOT/"
done

# --- Wipe regenerable corpus + manifests (forces re-ingest) ---
echo "==> Wiping regenerable corpus + manifests..."
for d in {corpus}; do
  rm -rf "$WORLD_DIR/$d"
  mkdir -p "$WORLD_DIR/$d"
done
rm -f "$WORLD_DIR"/sources/manifests/*.json
: > "$WORLD_DIR/sources/ingest-log.jsonl"

# --- Re-ingest every tracked source (deterministic, no LLM) ---
echo "==> Re-ingesting sources..."
ingested=0
for manifest in "$SNAPSHOT"/*.json; do
  source_id=$(basename "$manifest" .json)
  raw="$WORLD_DIR/sources/raw/$source_id"
  if [[ ! -e "$raw" ]]; then
    echo "    WARNING: missing raw source for $source_id; skipping" >&2
    continue
  fi
  IFS=$'\t' read -r source_type source_name origin < <(
    python3 - "$manifest" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
print(m["source_type"], m["display_name"], m["origin"], sep="\t")
PY
  )
  echo "    $source_type $source_name"
  "$WORLDGEN_BIN" ingest "$WORLD_DIR" "$source_type" "$raw" --source-name "$source_name" --origin "$origin" | tail -1
  ingested=$((ingested + 1))
done
[[ "$ingested" -eq 0 ]] && echo "    no sources recorded; World stays empty"
rm -rf "$SNAPSHOT"

# --- Rebuild index ---
echo "==> Rebuilding index..."
"$WORLDGEN_BIN" index "$WORLD_DIR"

# --- Validate ---
echo "==> Validating..."
"$WORLDGEN_BIN" validate "$WORLD_DIR"

echo "==> Rebuild complete."
echo "    entities:     $(ls "$WORLD_DIR"/entities/*.json 2>/dev/null | wc -l)"
echo "    observations: $(ls "$WORLD_DIR"/observations/*.json 2>/dev/null | wc -l)"
echo "    assertions:   $(ls "$WORLD_DIR"/assertions/*.json 2>/dev/null | wc -l)"
echo "    evidence:     $(ls "$WORLD_DIR"/evidence/*.json 2>/dev/null | wc -l)"
"""


def scaffold_rebuild(world_path: Path) -> Path:
    """Write ``rebuild.sh`` into the World (executable) and return its path."""
    script = world_path / "rebuild.sh"
    script.write_text(REBUILD_SCRIPT_TEMPLATE.replace("{corpus}", " ".join(REGENERABLE_CORPUS_DIRS)), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


def scaffold_gitignore(world_path: Path) -> Path:
    """Write the world-convention ``.gitignore`` and return its path."""
    gitignore = world_path / ".gitignore"
    gitignore.write_text(GITIGNORE_TEMPLATE, encoding="utf-8")
    return gitignore


def scaffold_world(world_path: Path) -> list[Path]:
    """Scaffold the world rebuild convention. Idempotent: safe to re-run."""
    world_path.mkdir(parents=True, exist_ok=True)
    return [scaffold_gitignore(world_path), scaffold_rebuild(world_path)]
