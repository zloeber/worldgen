# Infrastructure sources

Worldgen ingests live infrastructure state alongside conversation and notes sources. All five source types: `chatgpt_export`, `markdown_repo`, `kubernetes_cluster`, `ansible_facts`, `argocd_applications`.

## Kubernetes cluster

Any `kubectl get <kind> -o json` output — a single object, a List, or a directory of JSON files. The adapter extracts nodes (Ready condition), pods and PVCs (phase), services (clusterIP), and ingresses (host + paths).

```bash
uv run worldgen ingest ./worlds/home-lab kubernetes_cluster ./cluster-dump \
  --source-name "home-cluster" --origin "kubectl://home-cluster"
```

## ArgoCD applications

`argocd app list -o json` or a directory of Application JSON files. Extracts sync status, health, and tracked repository@revision per app.

```bash
uv run worldgen ingest ./worlds/home-lab argocd_applications ./argocd-apps.json \
  --source-name "argocd" --origin "argocd://home-cluster"
```

## Ansible gathered facts

A directory tree shaped `<host>/<tier>/*.json`:

```text
<host>/setup/facts.json   -> hostname, distribution, kernel, vcpus
<host>/k8s/*.json         -> embedded kubectl JSON output (captured stdout)
<host>/nfs/*.json         -> captured `showmount -e` / mount output
<host>/argocd/*.json      -> captured ArgoCD JSON output
```

```bash
uv run worldgen ingest ./worlds/home-lab ansible_facts ./facts \
  --source-name "ansible-facts" --origin "ansible://home-lab"
```

## Determinism

Observations are extracted deterministically (no model required); `--model` can be added for LiteLLM interpretation. Interpretations are stored as candidate or conflicting assertions and are never accepted automatically. Example fixtures for each type live in `tests/fixtures/ansible_facts/` and the adapter behavior is covered by `tests/test_infra_adapters.py`.