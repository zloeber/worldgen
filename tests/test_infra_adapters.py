from __future__ import annotations

import json
from pathlib import Path

from worldgen.adapters import (
    extract_ansible_facts_observations,
    extract_argocd_observations,
    extract_kubernetes_observations,
)
from worldgen.ingest import ingest_source
from worldgen.world import init_world

FIXTURES = Path(__file__).parent / "fixtures"


def test_extract_kubernetes_cluster_observations() -> None:
    observations = extract_kubernetes_observations(FIXTURES / "kubernetes_cluster.json")
    by_ref = {item.source_reference: item.content for item in observations}

    assert by_ref["nodes/linbox5"] == "linbox5 is Ready"
    assert by_ref["pvc/data-pvc"] == "data-pvc is Bound in namespace default"
    assert by_ref["pods/web-0"] == "web-0 is Running in namespace default"
    assert by_ref["services/web"] == "web endpoint is 10.43.0.10 in namespace default"
    assert by_ref["ingresses/web-ing/0"] == "web-ing routes example.local/ in namespace default"


def test_extract_argocd_applications_observations() -> None:
    observations = extract_argocd_observations(FIXTURES / "argocd_applications")
    by_ref = {item.source_reference: item.content for item in observations}

    assert by_ref["applications/my-app"] == "my-app is Synced"
    assert by_ref["applications/my-app/health"] == "my-app health is Healthy"
    assert by_ref["applications/my-app/repository"] == "my-app tracks https://github.com/acme/app@main"


def test_extract_ansible_facts_layered_observations() -> None:
    observations = extract_ansible_facts_observations(FIXTURES / "ansible_facts")
    refs = {item.source_reference for item in observations}
    contents = {item.content for item in observations}

    assert "setup/ansible_distribution" in refs
    assert "k8s/nodes/linbox5" in refs
    assert "k8s/pvc/data-pvc" in refs
    assert "nfs/exports/basementbox" in refs
    assert "argocd/applications/my-app" in refs

    assert "linbox5 is Ready" in contents
    assert "data-pvc is Bound in namespace default" in contents
    assert "/srv/nfs is active" in contents
    assert "my-app is Synced" in contents


def test_ingest_ansible_kubernetes_and_argocd_sources_are_idempotent(tmp_path: Path) -> None:
    world_path = tmp_path / "world"
    init_world(world_path, name="Infra World", description="Infrastructure facts")

    first = ingest_source(
        world_path,
        source_type="ansible_facts",
        source_name="ansible-baseline",
        source_path=FIXTURES / "ansible_facts",
        origin="ansible://inventory",
    )
    second = ingest_source(
        world_path,
        source_type="ansible_facts",
        source_name="ansible-baseline",
        source_path=FIXTURES / "ansible_facts",
        origin="ansible://inventory",
    )
    assert first is not None
    assert second is None

    kube = ingest_source(
        world_path,
        source_type="kubernetes_cluster",
        source_name="k8s-direct",
        source_path=FIXTURES / "kubernetes_cluster.json",
        origin="kubectl://cluster",
    )
    argo = ingest_source(
        world_path,
        source_type="argocd_applications",
        source_name="argocd-direct",
        source_path=FIXTURES / "argocd_applications",
        origin="argocd://cluster",
    )
    assert kube is not None
    assert argo is not None

    entities = [
        json.loads(path.read_text(encoding="utf-8"))["label"] for path in (world_path / "entities").glob("*.json")
    ]
    assert "linbox5" in entities
    assert "data-pvc" in entities
    assert "my-app" in entities
