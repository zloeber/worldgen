# Worldgen Sources

Worldgen ingests information from diverse sources into a unified World Package. Every source produces **Observations** with provenance, which feed the entity extraction, assertion reconciliation, and context compilation pipeline.

This document covers all supported source types, how to prepare them, and how to add new ones.

---

## Source types

Worldgen currently supports five source adapters:

| Source Type | Description | Input Format |
|-------------|-------------|--------------|
| `chatgpt_export` | ChatGPT conversation history | Directory, JSON file, or zip export |
| `markdown_repo` | Markdown repositories (docs, notes, Hermes-style knowledge bases) | Directory tree of `.md` files |
| `kubernetes_cluster` | Kubernetes cluster state | `kubectl get ... -o json` output (object, List, or directory) |
| `ansible_facts` | Gathered Ansible facts | Directory tree: `<host>/<tier>/*.json` |
| `argocd_applications` | ArgoCD Application resources | `argocd app list -o json` or Application JSON files |

---

## ChatGPT export

### Getting your export

1. Go to [chat.openai.com](https://chat.openai.com) and sign in.
2. Click your profile icon (bottom-left) → **Settings**.
3. Navigate to **Data controls** → **Export data**.
4. Click **Export** and confirm.
5. OpenAI emails you a download link within 1–24 hours. The link expires after 24 hours, so download promptly.
6. The zip contains `conversations.json` (all your chats), plus optional images and uploaded files.

**Alternative:** If you have the desktop app or mobile app, exports work the same way — they all pull from the same account data.

### Ingesting a ChatGPT export

Worldgen accepts four layouts:

```bash
# Full zip export
worldgen ingest ./my-world chatgpt_export ./chatgpt-export.zip \
  --source-name "My ChatGPT" --origin "export://chatgpt-2026-12"

# Extracted directory with conversations.json
worldgen ingest ./my-world chatgpt_export ./export-dir \
  --source-name "My ChatGPT" --origin "export://chatgpt-2026-12"

# Single conversations.json file
worldgen ingest ./my-world chatgpt_export ./conversations.json \
  --source-name "My ChatGPT" --origin "export://chatgpt-2026-12"

# Split files (conversations-001.json, conversations-002.json, etc.)
worldgen ingest ./my-world chatgpt_export ./split-dir \
  --source-name "My ChatGPT" --origin "export://chatgpt-2026-12"
```

**What gets extracted:**
- Message text from user and assistant turns
- Fenced code blocks (stored separately, not as entity noise)
- Timestamps (converted to UTC)
- Conversation titles as metadata

**What gets skipped:**
- Image-only message parts (no OCR)
- System prompts and hidden metadata

**Idempotence:** Re-ingesting the same export bytes is a no-op. Content hash prevents duplicates.

---

## Markdown repositories

Point Worldgen at any directory tree of Markdown files. Perfect for:
- Hermes-style knowledge repos (`.metagit/` structures, project docs)
- Obsidian vaults
- Static site source (`docs/`, `content/`)
- README collections
- Personal notes

```bash
worldgen ingest ./my-world markdown_repo ./my-notes \
  --source-name "Personal notes" --origin "file://notes"

worldgen ingest ./my-world markdown_repo ../zachs-assistant \
  --source-name "zachs-assistant docs" --origin "git://zachs-assistant"
```

**What gets extracted:**
- Each non-empty line becomes an Observation
- Source reference: `<relative-path>:L<line-number>`
- Full provenance back to the file and line

**Determinism:** No model required. Pure line-by-line extraction.

---

## Infrastructure sources

Worldgen ingests live infrastructure state alongside conversation and notes sources. All three infrastructure adapters extract deterministically from JSON outputs.

### Kubernetes cluster

Any `kubectl get <kind> -o json` output — a single object, a List, or a directory of JSON files. The adapter extracts:

- **Nodes** with Ready condition
- **Pods** and **PVCs** with phase
- **Services** with clusterIP
- **Ingresses** with host + paths

```bash
# Snapshot the cluster
kubectl get nodes,deployments,services,pv,pvc,ingresses -A -o json > /tmp/k8s-snapshot.json

# Or per-kind directories
mkdir -p /tmp/k8s-export
kubectl get nodes -o json > /tmp/k8s-export/nodes.json
kubectl get pods -A -o json > /tmp/k8s-export/pods.json
kubectl get services -A -o json > /tmp/k8s-export/services.json

# Ingest
worldgen ingest ./my-world kubernetes_cluster /tmp/k8s-export \
  --source-name "home-cluster" --origin "kubectl://home-cluster-2026-12-21"
```

**Observation format:**
- `nodes/<name>` → `<name> is Ready`
- `pods/<name>` → `<name> is Running in namespace <ns>`
- `pvc/<name>` → `<name> is Bound in namespace <ns>`
- `services/<name>` → `<name> endpoint is <ip> in namespace <ns>`
- `ingresses/<name>/<idx>` → `<name> routes <host>/ in namespace <ns>`

### ArgoCD applications

`argocd app list -o json` or a directory of Application JSON files. Extracts sync status, health, and tracked repository@revision per app.

```bash
# Via kubectl (if ArgoCD CRDs installed)
kubectl get applications.argoproj.io -A -o json > /tmp/argocd-apps.json

# Or via argocd CLI
argocd app list -o json > /tmp/argocd-apps.json

# Ingest
worldgen ingest ./my-world argocd_applications /tmp/argocd-apps.json \
  --source-name "argocd" --origin "argocd://home-cluster"
```

**Observation format:**
- `applications/<name>` → `<name> is Synced Healthy tracking <repo>@<rev>`

### Ansible gathered facts

A directory tree shaped `<host>/<tier>/*.json`:

```text
<host>/setup/facts.json   → hostname, distribution, kernel, vcpus
<host>/k8s/*.json         → embedded kubectl JSON output (captured stdout)
<host>/nfs/*.json         → captured `showmount -e` / mount output
<host>/argocd/*.json      → captured ArgoCD JSON output
```

Generate facts with Ansible:

```bash
# Gather facts for all hosts
ansible all -m setup --tree /tmp/ansible-facts -i inventory/hosts.yml

# Restructure for Worldgen (one directory per host)
mkdir -p /tmp/facts-clean
for host in linbox4 linbox5 basementbox; do
  mv /tmp/ansible-facts/$host /tmp/facts-clean/$host
  # Optional: add tier subdirectories
  mkdir -p /tmp/facts-clean/$host/k8s
  kubectl get nodes,pods,svc -o json > /tmp/facts-clean/$host/k8s/cluster.json
done

# Ingest
worldgen ingest ./my-world ansible_facts /tmp/facts-clean \
  --source-name "home-lab-facts" --origin "ansible://home-lab"
```

**What gets extracted:**
- Hostname, OS distribution, kernel version, vCPU count from `setup/facts.json`
- Embedded k8s observations from `k8s/` tier
- NFS mount observations from `nfs/` tier
- ArgoCD app observations from `argocd/` tier

---

## Adding a new source type

Worldgen's adapter system is intentionally minimal. To add a new source:

### 1. Write an extractor function

In `src/worldgen/adapters.py`, add a function that takes a `Path` and returns `list[ExtractedObservation]`:

```python
def extract_my_source_observations(source_path: Path) -> list[ExtractedObservation]:
    """Extract observations from <description>."""
    observations = []
    
    # Walk your input (files, directories, zip, API response, etc.)
    for item in discover_items(source_path):
        observations.append(
            ExtractedObservation(
                source_reference=f"<stable-id>",  # e.g. "file.json:key" or "host/service"
                observed_at="<ISO-8601 UTC>",      # or "1970-01-01T00:00:00Z" for static content
                content="<natural language statement>",
                author_role=None,                  # optional: "user", "assistant", "system"
                conversation_title=None,           # optional: conversation/document title
                code_blocks=[],                    # optional: [{"language": "python", "code": "..."}]
            )
        )
    
    return observations
```

**Contract:**
- `source_reference` must be stable and unique within the source. Use `<path>:<qualifier>` or `<category>/<name>` patterns.
- `observed_at` should be the actual timestamp when available. Use epoch (`1970-01-01T00:00:00Z`) for static/undated content.
- `content` is a natural language statement that entity extraction can parse. Keep it factual and concise.

### 2. Register the extractor

In `src/worldgen/ingest.py`, add your extractor to the `extractors` dict in `ingest_source()`:

```python
extractors: dict[str, Callable[[Path], list]] = {
    "chatgpt_export": extract_chatgpt_observations,
    "markdown_repo": extract_markdown_repo_observations,
    "kubernetes_cluster": extract_kubernetes_observations,
    "ansible_facts": extract_ansible_facts_observations,
    "argocd_applications": extract_argocd_observations,
    "my_source": extract_my_source_observations,  # ← add here
}
```

### 3. Add tests

Create `tests/test_my_source.py` with a fixture and assertions:

```python
from pathlib import Path
from worldgen.adapters import extract_my_source_observations

FIXTURES = Path(__file__).parent / "fixtures"

def test_extract_my_source():
    observations = extract_my_source_observations(FIXTURES / "my-source-fixture")
    by_ref = {obs.source_reference: obs.content for obs in observations}
    
    assert by_ref["expected/key"] == "expected content"
    assert len(observations) == 3
```

### 4. Document it

Add a section to this document (`docs/examples/sources.md`) with:
- What the source is
- Input format examples
- Ingest command
- What gets extracted

### 5. Ship it

- Run `task prepush` (lint + tests)
- Commit, push, open PR
- Once merged, the source type is available to all Worldgen users

**That's it.** No plugin system, no registration ceremony, no database migrations. Just a function and a dict entry.

---

## Ingest workflow

Every source follows the same pattern:

```bash
# 1. Prepare the source data (export, snapshot, gather)
kubectl get nodes -o json > /tmp/nodes.json

# 2. Ingest into the world
worldgen ingest ./my-world kubernetes_cluster /tmp/nodes.json \
  --source-name "k8s-nodes" --origin "kubectl://cluster-2026-12"

# 3. Rebuild the index (required after ingest)
worldgen index ./my-world

# 4. Validate (optional but recommended)
worldgen validate ./my-world
```

**Idempotence:** Every ingest is idempotent by content hash. Re-ingesting the same bytes is a no-op. Change the bytes (new snapshot, updated export) and you get new Observations.

**Provenance:** Every Observation traces back to:
- Source manifest (`sources/manifests/<source-id>.json`)
- Source reference (stable ID within the source)
- Original content hash

**Optional model interpretation:** Add `--model ollama/llama3.1 --model-api-base http://localhost:11434` to any ingest command for LiteLLM-powered entity/assertion extraction. Interpretations are stored as candidates, never auto-accepted.

---

## Source organization

Worlds don't prescribe folder structure for sources. The `sources/raw/` directory (gitignored by default in new worlds) is where you stage input files. The `sources/manifests/` directory tracks what's been ingested.

**Recommended pattern:**

```text
my-world/
├── sources/
│   ├── raw/                    # staging area (gitignored)
│   │   ├── chatgpt-export.zip
│   │   ├── k8s-snapshot.json
│   │   └── ansible-facts/
│   ├── manifests/              # ingested source metadata (tracked)
│   │   ├── source-abc123.json
│   │   └── source-def456.json
│   └── ingest-log.jsonl        # append-only ingest history (tracked)
├── entities/
├── observations/
├── assertions/
└── ...
```

The generated `rebuild.sh` in every world knows how to re-ingest everything in `sources/raw/` deterministically. Track `sources/raw/` in git if you want reproducible world rebuilds; gitignore it if sources are large or ephemeral.

---

## Examples

### Home lab world

```bash
worldgen init ./home-lab --name "Home Lab" --description "Infrastructure + knowledge"

# Infrastructure state
kubectl get nodes,pods,services,ingresses -A -o json > /tmp/k8s.json
worldgen ingest ./home-lab kubernetes_cluster /tmp/k8s.json \
  --source-name "home-cluster" --origin "kubectl://home"

argocd app list -o json > /tmp/argocd.json
worldgen ingest ./home-lab argocd_applications /tmp/argocd.json \
  --source-name "argocd" --origin "argocd://home"

ansible all -m setup --tree /tmp/facts -i inventory.yml
worldgen ingest ./home-lab ansible_facts /tmp/facts \
  --source-name "home-hosts" --origin "ansible://home"

# Knowledge sources
worldgen ingest ./home-lab chatgpt_export ./chatgpt-export.zip \
  --source-name "ChatGPT history" --origin "export://chatgpt"

worldgen ingest ./home-lab markdown_repo ./my-notes \
  --source-name "Personal notes" --origin "file://notes"

# Build the world
worldgen index ./home-lab
worldgen validate ./home-lab
worldgen propose ./home-lab
```

### Personal world (multi-system)

```bash
worldgen init ./personal-world --name "Personal World" --description "Everything I know"

# AI conversation histories
worldgen ingest ./personal-world chatgpt_export ./chatgpt.zip \
  --source-name "ChatGPT" --origin "export://chatgpt"
worldgen ingest ./personal-world chatgpt_export ./claude-exports \
  --source-name "Claude" --origin "export://claude"

# Knowledge bases
worldgen ingest ./personal-world markdown_repo ./obsidian-vault \
  --source-name "Obsidian" --origin "file://obsidian"
worldgen ingest ./personal-world markdown_repo ../work-docs \
  --source-name "Work docs" --origin "git://work"

# Infrastructure I manage
worldgen ingest ./personal-world kubernetes_cluster ./prod-cluster.json \
  --source-name "prod-k8s" --origin "kubectl://prod"

worldgen index ./personal-world
```

---

## Troubleshooting

**"unsupported source_type: my_source"**
You forgot to register the extractor in `ingest.py`. See [Adding a new source type](#adding-a-new-source-type).

**"could not locate conversations.json or conversations-*.json in ChatGPT export"**
The zip or directory doesn't contain the expected files. Unzip it and check the structure. Worldgen looks for `conversations.json` or `conversations-001.json` through `conversations-NNN.json` at the root or one level down.

**Duplicate entities after re-ingest**
Ingest is idempotent by content hash. If you changed the source bytes (updated export, new snapshot), you'll get new Observations. Old Observations remain; entity extraction reconciles duplicates deterministically.

**Index is stale after ingest**
Always run `worldgen index <world>` after ingest. The index is derived from canonical files; queries against a stale index miss new records.

---

## See also

- [Data contract v1](../data-contract-v1.md) — canonical record schema
- [Recipes](../world-development-recipes.md) — filesystem-native world operations
- [Agent prompts](agent-prompts.md) — copy-paste prompts for agents operating Worlds
- [Worldgen repo](https://github.com/zloeber/worldgen) — source code and tests