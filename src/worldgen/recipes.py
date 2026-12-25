from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from .characterize import propose_characterization  # importing registers the acceptance handler
from .constructs import propose_constructs  # importing registers the acceptance handler
from .context import compile_context
from .context_registry import create_context, prepare_context
from .contracts import validate_world
from .ingest import ingest_source
from .kv_cache import get_backend
from .models import ModelConfig
from .proposals import generate_domain_proposals
from .reconcile import reconcile_claims  # importing registers the acceptance handler
from .staging import restore_snapshot, snapshot_world
from .templates import propose_template_application  # importing registers the acceptance handler
from .utils import read_json, stable_id, utc_now, write_json

RECIPE_CONTRACT_VERSION = "1.0.0"
EXECUTION_CONTRACT_VERSION = "1.0.0"

# Mirrors the Context Registry scope token grammar (context_registry._TOKEN).
_SCOPE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def initial_recipe_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": "seed-foundation",
            "version": "1.0.0",
            "name": "Seed World foundation",
            "purpose": "Establish the World's identity, perspective, purpose, boundaries, principles, and initial discovery agenda.",
            "implementation_status": "implemented",
            "inputs": {
                "required": ["perspective", "purpose", "boundaries", "principles", "discovery_agenda"],
                "optional": ["identity_statement"],
            },
            "prerequisites": ["world.json must exist"],
            "outputs": ["world.foundation metadata updated"],
            "applicable_record_kinds": ["World"],
            "deterministic_operations": [
                "validate required fields",
                "write structured foundation metadata to world.json",
            ],
            "model_assisted_operations": [],
            "validation_requirements": ["all required foundation fields are non-empty strings or non-empty lists"],
            "evidence_and_provenance_requirements": [
                "record execution input snapshot",
                "record changed files list",
            ],
            "side_effects_and_mutations": [
                "updates canonical world.json foundation block",
            ],
            "human_review_requirements": {
                "automatic_acceptance": ["foundation metadata written from explicit user input"],
                "requires_human_review": [],
            },
            "execution_metadata_requirements": [
                "execution id",
                "timestamps",
                "lifecycle step statuses",
                "runtime metadata",
            ],
            "reproducibility": {
                "deterministic": True,
                "notes": "Given identical world.json baseline and identical inputs, output is deterministic.",
            },
            "depends_on": [],
        },
        {
            "id": "characterize-world",
            "version": "1.0.0",
            "name": "Characterize World",
            "purpose": "Capture what this World is for, its scope, boundaries, terminology, and agent constraints as a reviewable proposal.",
            "implementation_status": "implemented",
            "inputs": {
                "required": ["answers"],
                "optional": ["model", "model_api_base"],
            },
            "prerequisites": ["world package initialized"],
            "outputs": ["world_characterization Proposal (status proposed)"],
            "applicable_record_kinds": ["World", "Proposal"],
            "deterministic_operations": [
                "validate and normalize user answers",
                "map answers to a definition body",
                "write a proposal record",
            ],
            "model_assisted_operations": [
                "optional LiteLLM rewording of user-supplied answers (no new facts, terms, or items)",
            ],
            "validation_requirements": ["definition body passes characterization schema validation"],
            "evidence_and_provenance_requirements": [
                "record answered fields and proposal id in definition provenance",
                "record model metadata when a model refined the wording",
            ],
            "side_effects_and_mutations": [
                "writes a proposal under proposals/",
                "does not modify world.json; acceptance is a separate human-governed step",
            ],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["the proposed world definition"],
            },
            "execution_metadata_requirements": ["execution id", "input snapshot", "model metadata when used"],
            "reproducibility": {
                "deterministic": True,
                "notes": "Deterministic for identical answers without a model; optional model refinement is recorded in provenance.",
            },
            "depends_on": [],
        },
        {
            "id": "apply-template",
            "version": "1.0.0",
            "name": "Apply template",
            "purpose": "Propose applying a reusable World template's suggested concepts, relationship types, and characterization questions as a reviewable proposal.",
            "implementation_status": "implemented",
            "inputs": {
                "required": ["template_id"],
                "optional": ["version", "accepted_contribution_keys"],
            },
            "prerequisites": ["world package initialized", "template available in bundled or world templates/"],
            "outputs": ["template_application Proposal (status proposed)"],
            "applicable_record_kinds": ["World", "Proposal"],
            "deterministic_operations": [
                "resolve template by id and version (highest version when omitted)",
                "hash template content for provenance",
                "write a proposal with proposed and selected contributions",
            ],
            "model_assisted_operations": [],
            "validation_requirements": [
                "template passes template validation",
                "contribution keys are known suggestion fields",
            ],
            "evidence_and_provenance_requirements": [
                "record template id, version, source, path, and content hash in the proposal",
            ],
            "side_effects_and_mutations": [
                "writes a proposal under proposals/",
                "does not modify world.json; acceptance is a separate human-governed step",
            ],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["the template application and its selected contributions"],
            },
            "execution_metadata_requirements": ["execution id", "input snapshot"],
            "reproducibility": {
                "deterministic": True,
                "notes": "Deterministic for identical template content and inputs.",
            },
            "depends_on": [],
        },
        {
            "id": "evaluate-foundation",
            "version": "1.0.0",
            "name": "Evaluate World foundation",
            "purpose": "Identify gaps, ambiguities, contradictions, and drift in the World's foundation.",
            "implementation_status": "planned",
            "inputs": {"required": [], "optional": ["criteria"]},
            "prerequisites": ["seed-foundation should have been executed at least once"],
            "outputs": ["proposal(s) for foundation improvements"],
            "applicable_record_kinds": ["World", "Proposal"],
            "deterministic_operations": ["check required foundation fields exist"],
            "model_assisted_operations": ["identify ambiguities and contradictions in narrative foundation text"],
            "validation_requirements": ["all findings reference specific foundation fields"],
            "evidence_and_provenance_requirements": ["cite foundation fields and prior foundation revisions"],
            "side_effects_and_mutations": ["proposal generation only by default"],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["all interpretive findings"],
            },
            "execution_metadata_requirements": ["record inference configuration when used"],
            "reproducibility": {
                "deterministic": False,
                "notes": "Interpretive findings may vary; prompt and model metadata must be recorded.",
            },
            "depends_on": ["seed-foundation"],
        },
        {
            "id": "ingest-source",
            "version": "1.0.0",
            "name": "Ingest source",
            "purpose": "Register and ingest an external source into the World while preserving provenance.",
            "implementation_status": "implemented",
            "inputs": {
                "required": ["source_type", "source_name", "source_path", "origin"],
                "optional": ["model", "model_api_base"],
            },
            "prerequisites": ["world package initialized", "source path exists"],
            "outputs": [
                "Source record",
                "Observation records",
                "Evidence records",
                "candidate Entity/Relationship/Assertion records",
            ],
            "applicable_record_kinds": ["Source", "Observation", "Evidence", "Entity", "Relationship", "Assertion"],
            "deterministic_operations": [
                "content hashing",
                "idempotency check by source hash",
                "stable id generation",
            ],
            "model_assisted_operations": [
                "optional LiteLLM interpretation of ingested observations into candidate assertions",
            ],
            "validation_requirements": ["resulting records pass world contract validation"],
            "evidence_and_provenance_requirements": [
                "preserve source manifest and raw source snapshot",
                "record ingest-log event",
            ],
            "side_effects_and_mutations": [
                "writes canonical Source/Observation/Evidence/Entity/Relationship/Assertion records",
                "does not auto-promote candidate/conflicting records to accepted",
            ],
            "human_review_requirements": {
                "automatic_acceptance": ["source registration and raw preservation"],
                "requires_human_review": ["candidate/conflicting assertions"],
            },
            "execution_metadata_requirements": [
                "input snapshot",
                "output counts",
                "changed files",
                "runtime metadata",
            ],
            "reproducibility": {
                "deterministic": True,
                "notes": "Parsing, hashing, and heuristic extraction are deterministic for identical source content. Optional LiteLLM interpretation is candidate-only, recorded with model metadata, and skipped once completed for that model.",
            },
            "depends_on": ["seed-foundation"],
        },
        {
            "id": "reconcile-source",
            "version": "1.0.0",
            "name": "Reconcile source",
            "purpose": "Compare newly ingested material against existing knowledge and identify novelty, conflicts, and possible supersession.",
            "implementation_status": "planned",
            "inputs": {"required": ["source_id"], "optional": ["scope"]},
            "prerequisites": ["ingest-source executed for source_id"],
            "outputs": ["proposal(s) for novelty/conflict/supersession"],
            "applicable_record_kinds": ["Source", "Assertion", "Proposal"],
            "deterministic_operations": ["compare source assertions with existing assertions"],
            "model_assisted_operations": ["semantic comparison for paraphrased claim overlap"],
            "validation_requirements": ["all proposals reference evidence ids"],
            "evidence_and_provenance_requirements": ["trace each finding to source records"],
            "side_effects_and_mutations": ["proposal generation only by default"],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["claim supersession proposals"],
            },
            "execution_metadata_requirements": ["record deterministic and inference steps separately"],
            "reproducibility": {
                "deterministic": False,
                "notes": "Inference may vary; deterministic comparison remains stable.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "resolve-identities",
            "version": "1.0.0",
            "name": "Resolve identities",
            "purpose": "Identify references that may point to the same entity without silently merging ambiguous identities.",
            "implementation_status": "planned",
            "inputs": {"required": [], "optional": ["entity_scope"]},
            "prerequisites": ["entity records exist from ingestion"],
            "outputs": ["identity resolution proposals"],
            "applicable_record_kinds": ["Entity", "Proposal"],
            "deterministic_operations": ["exact and normalized-label matching"],
            "model_assisted_operations": ["alias similarity interpretation"],
            "validation_requirements": ["no automatic merge without explicit acceptance"],
            "evidence_and_provenance_requirements": ["proposal references source ids and evidence ids"],
            "side_effects_and_mutations": ["proposal generation only by default"],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["all non-exact identity merges"],
            },
            "execution_metadata_requirements": ["record match features and thresholds used"],
            "reproducibility": {
                "deterministic": False,
                "notes": "Heuristic and inference-assisted identity suggestions may vary.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "discover-relationships",
            "version": "1.0.0",
            "name": "Discover relationships",
            "purpose": "Identify explicit, inferred, and co-occurrence relationships.",
            "implementation_status": "planned",
            "inputs": {"required": [], "optional": ["scope"]},
            "prerequisites": ["entity and evidence records exist"],
            "outputs": ["relationship candidates and proposals"],
            "applicable_record_kinds": ["Entity", "Relationship", "Evidence", "Proposal"],
            "deterministic_operations": ["co-occurrence relationship extraction"],
            "model_assisted_operations": ["infer implicit relationship semantics"],
            "validation_requirements": ["all relationships include evidence ids"],
            "evidence_and_provenance_requirements": ["trace relationships to supporting excerpts"],
            "side_effects_and_mutations": ["candidate relationship writes and/or proposals"],
            "human_review_requirements": {
                "automatic_acceptance": ["co-occurrence links with explicit evidence"],
                "requires_human_review": ["inferred semantic relationships"],
            },
            "execution_metadata_requirements": ["record extraction mode and confidence thresholds"],
            "reproducibility": {
                "deterministic": False,
                "notes": "Co-occurrence is deterministic; inference-assisted semantics are not.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "reconcile-claims",
            "version": "1.0.0",
            "name": "Reconcile claims",
            "purpose": "Identify compatible and conflicting claims, changes over time, and unresolved interpretations.",
            "implementation_status": "implemented",
            "inputs": {"required": [], "optional": ["subject_scope", "model"]},
            "prerequisites": ["assertions exist from ingestion"],
            "outputs": ["evidence_review conflict proposals", "evidence_review supersession proposals"],
            "applicable_record_kinds": ["Assertion", "Proposal"],
            "deterministic_operations": [
                "exact predicate/object comparison per subject",
                "temporal supersession detection from valid_from/valid_until",
                "write evidence_review proposals citing all counterparts and evidence",
            ],
            "model_assisted_operations": [
                "optional LiteLLM semantic compatibility analysis for paraphrased claim overlap",
            ],
            "validation_requirements": ["conflicts are linked to counterpart assertion ids"],
            "evidence_and_provenance_requirements": ["all reconciliations include evidence refs"],
            "side_effects_and_mutations": [
                "writes Proposal records only; acceptance is the human-governed step that marks assertions superseded",
            ],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["claim supersession proposals", "interpretive claim compatibility decisions"],
            },
            "execution_metadata_requirements": ["record comparison strategy and model metadata when used"],
            "reproducibility": {
                "deterministic": True,
                "notes": "Deterministic for identical assertion state; optional model analysis is recorded per proposal.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "discover-domains",
            "version": "1.0.0",
            "name": "Discover domains",
            "purpose": "Identify conceptual groupings and overlapping organizational perspectives.",
            "implementation_status": "implemented",
            "inputs": {"required": [], "optional": ["max_domains"]},
            "prerequisites": ["entity and relationship records exist"],
            "outputs": ["organizational_structure proposals"],
            "applicable_record_kinds": ["Entity", "Relationship", "Evidence", "Proposal"],
            "deterministic_operations": [
                "token-frequency domain proposal generation",
                "relationship connected-component proposal generation",
            ],
            "model_assisted_operations": [],
            "validation_requirements": ["proposals include evidence ids and candidate domains"],
            "evidence_and_provenance_requirements": ["proposal evidence ids trace to evidence records"],
            "side_effects_and_mutations": ["writes Proposal records only"],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["organizational structure proposals"],
            },
            "execution_metadata_requirements": ["record generated proposal ids"],
            "reproducibility": {
                "deterministic": True,
                "notes": "Given identical world state, generated proposal ids and bodies are stable.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "discover-constructs",
            "version": "1.0.0",
            "name": "Discover constructs",
            "purpose": "Propose evidence-backed semantic constructs (capabilities, systems, concerns, processes) that group existing entities, with overlapping memberships and explicit uncertainty.",
            "implementation_status": "implemented",
            "inputs": {"required": [], "optional": ["model", "model_api_base", "max_constructs"]},
            "prerequisites": ["entities, relationships, assertions, and evidence exist from ingestion"],
            "outputs": ["semantic_construct Proposals (status proposed)"],
            "applicable_record_kinds": ["Entity", "Relationship", "Assertion", "Evidence", "Proposal"],
            "deterministic_operations": [
                "derive candidate groupings from explicit relationships, shared assertions, co-occurrence, and label terms",
                "drop members that lack supporting evidence",
                "skip duplicates and supersede constructs whose membership materially changed",
            ],
            "model_assisted_operations": [
                "optional LiteLLM proposal of higher-level groupings, schema-validated against existing records",
            ],
            "validation_requirements": [
                "every construct cites existing relationship, assertion, or evidence records",
                "model output naming unknown or unrelated records is rejected",
            ],
            "evidence_and_provenance_requirements": [
                "per-member supporting relationship, assertion, and evidence ids",
                "record discovery method, basis, and model metadata when a model proposed the construct",
            ],
            "side_effects_and_mutations": [
                "writes semantic_construct proposals under proposals/",
                "never creates entities, relationships, or assertions; may mark older construct proposals superseded",
            ],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["semantic construct interpretations"],
            },
            "execution_metadata_requirements": ["execution id", "input snapshot", "model metadata when used"],
            "reproducibility": {
                "deterministic": True,
                "notes": "Deterministic without a model; optional model suggestions are validated and recorded per construct.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "identify-gaps",
            "version": "1.0.0",
            "name": "Identify gaps",
            "purpose": "Identify missing information, unanswered questions, weakly supported assertions, and valuable exploration areas.",
            "implementation_status": "planned",
            "inputs": {"required": [], "optional": ["scope"]},
            "prerequisites": ["baseline assertions and evidence exist"],
            "outputs": ["gap proposals and discovery opportunities"],
            "applicable_record_kinds": ["Assertion", "Evidence", "Proposal"],
            "deterministic_operations": ["find assertions with limited supporting evidence"],
            "model_assisted_operations": ["suggest high-value exploration questions"],
            "validation_requirements": ["every identified gap references supporting records"],
            "evidence_and_provenance_requirements": ["gaps must cite impacted entities/assertions"],
            "side_effects_and_mutations": ["proposal generation only by default"],
            "human_review_requirements": {
                "automatic_acceptance": [],
                "requires_human_review": ["priority/scoring of exploration opportunities"],
            },
            "execution_metadata_requirements": ["record scoring and ranking method"],
            "reproducibility": {
                "deterministic": False,
                "notes": "Discovery prioritization may vary when inference is used.",
            },
            "depends_on": ["ingest-source", "reconcile-claims"],
        },
        {
            "id": "compile-context",
            "version": "1.0.0",
            "name": "Compile context",
            "purpose": "Produce a bounded, purpose-driven context including evidence, uncertainty, and inclusion rationale.",
            "implementation_status": "implemented",
            "inputs": {"required": ["purpose"], "optional": ["entity_ids", "max_entities", "max_assertions"]},
            "prerequisites": ["world package initialized"],
            "outputs": ["Context record (contexts/<id>.json)", "agent-facing Markdown (contexts/<id>.md)"],
            "applicable_record_kinds": ["Context", "Entity", "Assertion", "Relationship", "Evidence"],
            "deterministic_operations": [
                "select entities by explicit refs, task terms, and graph proximity (explicit relationships preferred)",
                "include accepted constructs relevant to the purpose",
                "apply entity and assertion size limits and record what they omitted",
                "render stable JSON and Markdown",
            ],
            "model_assisted_operations": [],
            "validation_requirements": [
                "context passes Context contract validation",
                "context includes referenced entity/assertion ids that exist",
            ],
            "evidence_and_provenance_requirements": [
                "include evidence links, source ids, and a selection reason for every included record",
                "preserve status, interpretation level, confidence, temporal fields, and conflicts",
                "include world definition orientation and agent constraints when accepted",
            ],
            "side_effects_and_mutations": [
                "writes contexts/<id>.json and contexts/<id>.md",
                "does not modify canonical records",
            ],
            "human_review_requirements": {
                "automatic_acceptance": ["deterministic context bundles"],
                "requires_human_review": [],
            },
            "execution_metadata_requirements": ["execution id", "input snapshot", "limits and state fingerprint"],
            "reproducibility": {
                "deterministic": True,
                "notes": "Identical world state, purpose, entity refs, and limits compile to identical JSON and Markdown.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "prepare-context",
            "version": "1.0.0",
            "name": "Prepare context",
            "purpose": "Register a context in the Context Registry and prepare it (render, fingerprint, probe the KV backend), recording a normal recipe execution.",
            "implementation_status": "implemented",
            "inputs": {
                "required": ["name"],
                "optional": [
                    "domain",
                    "project",
                    "agent",
                    "task",
                    "compiled_context_id",
                    "entity_ids",
                    "construct_ids",
                    "include_world_definition",
                    "note",
                    "model",
                    "tokenizer",
                    "inference_config",
                    "kv_backend",
                ],
            },
            "prerequisites": ["world package initialized", "for entity_ids/construct_ids: those records exist"],
            "outputs": [
                "Context Registry manifest (context_registry/<id>.json)",
                "preparation fingerprints and cache report",
            ],
            "applicable_record_kinds": ["Context", "Entity", "Proposal", "World"],
            "deterministic_operations": [
                "register or reuse a context manifest by name and composition",
                "render semantic inputs and compute semantic/rendered/cache-compatibility fingerprints",
                "probe the configured KV backend and record its report",
            ],
            "model_assisted_operations": [],
            "validation_requirements": [
                "registered context passes registry manifest validation",
                "composition references existing records",
            ],
            "evidence_and_provenance_requirements": [
                "record source revisions and fingerprints in the manifest",
                "record the KV backend capabilities and report in the execution outputs",
            ],
            "side_effects_and_mutations": [
                "writes context_registry/<id>.json and context_registry/versions/ snapshots on semantic change",
                "does not modify canonical records",
            ],
            "human_review_requirements": {
                "automatic_acceptance": ["deterministic registry metadata"],
                "requires_human_review": [],
            },
            "execution_metadata_requirements": ["execution id", "input snapshot", "fingerprints and cache report"],
            "reproducibility": {
                "deterministic": True,
                "notes": "Identical world state, composition, and model/tokenizer fingerprints produce identical manifests.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "navigate-context",
            "version": "1.0.0",
            "name": "Navigate context",
            "purpose": "Locate a task or question in the World, walk its neighborhood, and emit a bounded context package with tokenizer-grounded token estimates.",
            "implementation_status": "implemented",
            "inputs": {
                "required": ["query"],
                "optional": ["depth", "max_entities", "max_assertions", "limit"],
            },
            "prerequisites": ["world package initialized", "records exist for the query to resolve against"],
            "outputs": [
                "located address and canonical id",
                "traversal summary (paths, visited, exclusions)",
                "context_package document",
                "token estimate with method and estimated flag",
            ],
            "applicable_record_kinds": ["Entity", "Relationship", "Assertion", "Evidence", "Proposal"],
            "deterministic_operations": [
                "lexical locate against the catalog",
                "bounded traversal with explicit drop accounting",
                "context package assembly",
                "token estimate via the resolved tokenizer (tiktoken or calibrated fallback)",
            ],
            "model_assisted_operations": [],
            "validation_requirements": ["traversal results carry exclusion accounting; nothing is dropped silently"],
            "evidence_and_provenance_requirements": ["package carries state_fingerprint and epistemic notes"],
            "side_effects_and_mutations": ["read-only; writes no records"],
            "human_review_requirements": {
                "automatic_acceptance": ["deterministic navigation output"],
                "requires_human_review": [],
            },
            "execution_metadata_requirements": ["execution id", "input snapshot", "token estimate method"],
            "reproducibility": {
                "deterministic": True,
                "notes": "Identical world state and query produce identical output. Token estimates depend on the installed tokenizer and are reported with their method.",
            },
            "depends_on": ["ingest-source"],
        },
        {
            "id": "evaluate-world",
            "version": "1.0.0",
            "name": "Evaluate world",
            "purpose": "Evaluate completeness, consistency, provenance, temporal integrity, coverage, and usefulness.",
            "implementation_status": "planned",
            "inputs": {"required": [], "optional": ["criteria"]},
            "prerequisites": ["world has foundational and source-derived records"],
            "outputs": ["evaluation report and proposals"],
            "applicable_record_kinds": ["World", "Proposal"],
            "deterministic_operations": ["contract and referential-integrity checks"],
            "model_assisted_operations": ["usefulness and coverage interpretation"],
            "validation_requirements": ["evaluation criteria and scores are explicit"],
            "evidence_and_provenance_requirements": ["all findings reference records and evidence"],
            "side_effects_and_mutations": ["proposal/report generation only"],
            "human_review_requirements": {
                "automatic_acceptance": ["deterministic contract check findings"],
                "requires_human_review": ["interpretive quality assessments"],
            },
            "execution_metadata_requirements": ["record rubric version and model metadata when used"],
            "reproducibility": {
                "deterministic": False,
                "notes": "Deterministic checks are stable; quality interpretation may vary.",
            },
            "depends_on": ["seed-foundation", "ingest-source"],
        },
    ]


def recipe_catalog_by_id(world_path: Path) -> dict[str, dict[str, Any]]:
    ensure_recipe_catalog(world_path)
    catalog: dict[str, dict[str, Any]] = {}
    for path in sorted((world_path / "recipes" / "definitions").glob("*.json")):
        definition = read_json(path)
        catalog[definition["id"]] = definition
    return catalog


def validate_recipe_definition(definition: dict[str, Any]) -> list[str]:
    required_top_level = {
        "id",
        "version",
        "name",
        "purpose",
        "inputs",
        "prerequisites",
        "outputs",
        "applicable_record_kinds",
        "deterministic_operations",
        "model_assisted_operations",
        "validation_requirements",
        "evidence_and_provenance_requirements",
        "side_effects_and_mutations",
        "human_review_requirements",
        "execution_metadata_requirements",
        "reproducibility",
        "depends_on",
        "implementation_status",
    }
    errors: list[str] = []
    missing = sorted(required_top_level - set(definition.keys()))
    errors.extend([f"missing field: {item}" for item in missing])
    if not isinstance(definition.get("id"), str) or not definition.get("id"):
        errors.append("id must be a non-empty string")
    if definition.get("version") != RECIPE_CONTRACT_VERSION:
        errors.append("version must match recipe contract version")
    inputs = definition.get("inputs")
    if not isinstance(inputs, dict):
        errors.append("inputs must be an object")
    else:
        if not isinstance(inputs.get("required"), list):
            errors.append("inputs.required must be a list")
        if not isinstance(inputs.get("optional"), list):
            errors.append("inputs.optional must be a list")
    if definition.get("implementation_status") not in {"implemented", "planned"}:
        errors.append("implementation_status must be implemented or planned")
    return errors


def ensure_recipe_catalog(world_path: Path) -> None:
    definitions_dir = world_path / "recipes" / "definitions"
    definitions_dir.mkdir(parents=True, exist_ok=True)
    for definition in initial_recipe_catalog():
        filename = f"{definition['id']}@{definition['version']}.json"
        path = definitions_dir / filename
        if not path.exists():
            write_json(path, definition)
        elif definition["implementation_status"] == "implemented":
            # Promote recipes that were planned on disk; never clobber implemented definitions.
            if read_json(path).get("implementation_status") == "planned":
                write_json(path, definition)


def validate_recipe_catalog(world_path: Path) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for definition in recipe_catalog_by_id(world_path).values():
        errors.extend(
            [f"{definition.get('id', '<unknown>')}: {message}" for message in validate_recipe_definition(definition)]
        )
        rid = definition.get("id")
        if isinstance(rid, str):
            seen.add(rid)
    for definition in recipe_catalog_by_id(world_path).values():
        for dep in definition.get("depends_on", []):
            if dep not in seen:
                errors.append(f"{definition['id']}: dependency not found: {dep}")
    return errors


def _compose_dependencies(
    recipe_id: str, catalog: dict[str, dict[str, Any]], order: list[str], visited: set[str]
) -> None:
    if recipe_id in visited:
        return
    visited.add(recipe_id)
    if recipe_id not in catalog:
        raise ValueError(f"unknown recipe id: {recipe_id}")
    for dep in catalog[recipe_id].get("depends_on", []):
        _compose_dependencies(dep, catalog, order, visited)
    if recipe_id not in order:
        order.append(recipe_id)


def compose_workflow(world_path: Path, recipe_ids: list[str]) -> list[str]:
    catalog = recipe_catalog_by_id(world_path)
    order: list[str] = []
    visited: set[str] = set()
    for recipe_id in recipe_ids:
        _compose_dependencies(recipe_id, catalog, order, visited)
    return order


def _snapshot_files(world_path: Path) -> set[str]:
    files: set[str] = set()
    for file in world_path.rglob("*.json"):
        rel = file.relative_to(world_path).as_posix()
        files.add(rel)
    return files


def _record_execution(world_path: Path, execution: dict[str, Any]) -> Path:
    executions_dir = world_path / "recipes" / "executions"
    executions_dir.mkdir(parents=True, exist_ok=True)
    path = executions_dir / f"{execution['execution_id']}.json"
    write_json(path, execution)
    return path


def list_execution_history(world_path: Path) -> list[dict[str, Any]]:
    executions = []
    for path in sorted((world_path / "recipes" / "executions").glob("*.json")):
        executions.append(read_json(path))
    return executions


def _validate_required_inputs(definition: dict[str, Any], inputs: dict[str, Any]) -> None:
    required_inputs = definition["inputs"]["required"]
    missing = [name for name in required_inputs if name not in inputs]
    if missing:
        raise ValueError(f"missing required inputs: {', '.join(missing)}")


def _run_seed_foundation(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    world_path_file = world_path / "world.json"
    world_record = read_json(world_path_file)
    foundation = {
        "identity_statement": inputs.get("identity_statement", world_record.get("name", "")),
        "perspective": inputs["perspective"],
        "purpose": inputs["purpose"],
        "boundaries": inputs["boundaries"],
        "principles": inputs["principles"],
        "discovery_agenda": inputs["discovery_agenda"],
        "seeded_at": utc_now(),
    }
    world_record["foundation"] = foundation
    world_record["updated_at"] = utc_now()
    write_json(world_path_file, world_record)
    return {"foundation_seeded": True}


def _run_ingest_source(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    model = None
    if inputs.get("model"):
        api_base = str(inputs.get("model_api_base") or "").strip() or None
        model = ModelConfig(model=str(inputs["model"]), api_base=api_base)
        inputs["model_metadata"] = {
            "provider": "litellm",
            "model": model.model,
            "api_base": model.api_base,
        }
    result = ingest_source(
        world_path=world_path,
        source_type=str(inputs["source_type"]),
        source_name=str(inputs["source_name"]),
        source_path=Path(str(inputs["source_path"])),
        origin=str(inputs["origin"]),
        model=model,
    )
    return {
        "ingest_result": result,
        "source_id": stable_id("source", str(inputs["source_type"]), str(inputs["source_name"]), str(inputs["origin"])),
    }


def _run_discover_domains(world_path: Path, _inputs: dict[str, Any]) -> dict[str, Any]:
    proposal_ids = generate_domain_proposals(world_path)
    return {"proposal_ids": proposal_ids}


def _run_discover_constructs(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    max_constructs = inputs.get("max_constructs", 10)
    if isinstance(max_constructs, bool) or not isinstance(max_constructs, int) or max_constructs < 1:
        raise ValueError("max_constructs must be a positive integer")
    model = None
    if inputs.get("model"):
        api_base = str(inputs.get("model_api_base") or "").strip() or None
        model = ModelConfig(model=str(inputs["model"]), api_base=api_base)
        inputs["model_metadata"] = {"provider": "litellm", "model": model.model, "api_base": model.api_base}
    proposal_ids = propose_constructs(world_path, model=model, max_constructs=max_constructs)
    return {"proposal_ids": proposal_ids}


def _run_characterize_world(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    answers = inputs["answers"]
    if not isinstance(answers, dict):
        raise ValueError("answers must be an object")
    model = None
    if inputs.get("model"):
        api_base = str(inputs.get("model_api_base") or "").strip() or None
        model = ModelConfig(model=str(inputs["model"]), api_base=api_base)
        inputs["model_metadata"] = {"provider": "litellm", "model": model.model, "api_base": model.api_base}
    proposal_id = propose_characterization(world_path, answers, model=model)
    return {"proposal_id": proposal_id}


def _run_apply_template(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    template_id = inputs["template_id"]
    if not isinstance(template_id, str) or not template_id:
        raise ValueError("template_id must be a non-empty string")
    version = inputs.get("version")
    if version is not None and (not isinstance(version, str) or not version):
        raise ValueError("version must be a non-empty string")
    keys = inputs.get("accepted_contribution_keys")
    if keys is not None and (not isinstance(keys, list) or not all(isinstance(key, str) for key in keys)):
        raise ValueError("accepted_contribution_keys must be a list of strings")
    proposal_id = propose_template_application(world_path, template_id, version, accepted_contribution_keys=keys)
    return {"proposal_id": proposal_id}


def _run_compile_context(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    purpose = inputs["purpose"]
    if not isinstance(purpose, str) or not purpose.strip():
        raise ValueError("purpose must be a non-empty string")
    entity_ids = inputs.get("entity_ids")
    if entity_ids is not None and (not isinstance(entity_ids, list) or not all(isinstance(i, str) for i in entity_ids)):
        raise ValueError("entity_ids must be a list of strings")
    limits = {name: inputs[name] for name in ("max_entities", "max_assertions") if name in inputs}
    context = compile_context(world_path, purpose, entity_ids=entity_ids, **limits)
    return {
        "context_id": context["id"],
        "context_path": f"contexts/{context['id']}.json",
        "markdown_path": context["markdown_path"],
        "counts": {
            "entities": len(context["entity_ids"]),
            "assertions": len(context["assertion_ids"]),
            "relationships": len(context["relationship_ids"]),
            "evidence": len(context["evidence_ids"]),
            "constructs": len(context["construct_ids"]),
        },
    }


def _run_prepare_context(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    name = inputs["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    entity_ids = inputs.get("entity_ids")
    if entity_ids is not None and (not isinstance(entity_ids, list) or not all(isinstance(i, str) for i in entity_ids)):
        raise ValueError("entity_ids must be a list of strings")
    construct_ids = inputs.get("construct_ids")
    if construct_ids is not None and (
        not isinstance(construct_ids, list) or not all(isinstance(i, str) for i in construct_ids)
    ):
        raise ValueError("construct_ids must be a list of strings")
    inference_config = inputs.get("inference_config") or {}
    if not isinstance(inference_config, dict):
        raise ValueError("inference_config must be an object")
    backend_name = str(inputs.get("kv_backend") or "metadata-only")
    backend = get_backend(backend_name)
    # Registry scope fields are token-like; free-text task phrasing goes in the note.
    task = inputs.get("task")
    note = inputs.get("note")
    scope_task = None
    if task:
        cleaned = " ".join(str(task).split())
        if _SCOPE_TOKEN.fullmatch(cleaned):
            scope_task = cleaned
        elif not note:
            note = cleaned
    record = create_context(
        world_path,
        name=name,
        domain=inputs.get("domain"),
        project=inputs.get("project"),
        agent=inputs.get("agent"),
        task=scope_task,
        compiled_context_id=inputs.get("compiled_context_id"),
        entity_ids=entity_ids,
        construct_ids=construct_ids,
        include_world_definition=bool(inputs.get("include_world_definition", True)),
        note=note,
    )
    prepared = prepare_context(
        world_path,
        record["id"],
        model=inputs.get("model"),
        tokenizer=inputs.get("tokenizer"),
        inference_config=inference_config,
        backend=backend,
    )
    return {
        "context_id": prepared["id"],
        "registry_path": f"context_registry/{prepared['id']}.json",
        "preparation_status": prepared["preparation_status"],
        "cache_status": prepared["inference"]["cache_status"],
        "cache_backend": prepared["inference"]["cache_backend"],
        "fingerprints": prepared["fingerprints"],
        "backend_capabilities": backend.capabilities(),
    }


def _run_reconcile_claims(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    subject_scope = inputs.get("subject_scope")
    if subject_scope is not None and (
        not isinstance(subject_scope, list) or not all(isinstance(i, str) for i in subject_scope)
    ):
        raise ValueError("subject_scope must be a list of strings")
    proposal_ids = reconcile_claims(world_path, subject_scope=subject_scope)
    conflicts = [pid for pid in proposal_ids if _proposal_approach(world_path, pid) == "exact_object_comparison"]
    supersessions = [pid for pid in proposal_ids if _proposal_approach(world_path, pid) == "temporal_supersession"]
    return {
        "proposal_ids": proposal_ids,
        "conflict_proposal_ids": conflicts,
        "supersession_proposal_ids": supersessions,
        "counts": {"proposals": len(proposal_ids), "conflicts": len(conflicts), "supersessions": len(supersessions)},
    }


def _proposal_approach(world_path: Path, proposal_id: str) -> str | None:
    path = world_path / "proposals" / f"{proposal_id}.json"
    if not path.is_file():
        return None
    return str(read_json(path).get("approach") or "")


def _run_navigate_context(world_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    """Navigation recipe: locate a task, walk its neighborhood, and emit a context package.

    Deterministic: same world state and query produce the same package. Token
    estimates come from the resolved tokenizer (tiktoken when installed,
    calibrated fallback otherwise) and are reported with their method.
    """
    from .navigation.engine import locate, traverse
    from .tokens import estimate

    query = inputs.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    depth = int(inputs.get("depth", 1))
    max_entities = inputs.get("max_entities")
    max_assertions = inputs.get("max_assertions")
    limit = int(inputs.get("limit", 10))
    found = locate(world_path, query, limit=limit)
    destination = found.get("destination") or {}
    canonical = destination.get("canonical") or {}
    address = destination.get("address")
    result: dict[str, Any] = {"query": query, "located": canonical.get("id"), "address": address}
    if address:
        walked = traverse(
            world_path,
            address,
            depth=depth,
            max_entities=int(max_entities) if max_entities is not None else None,
            max_assertions=int(max_assertions) if max_assertions is not None else None,
            format="package",
        )
        # an unresolved address yields an empty traverse result with no package;
        # surface that instead of an empty dict
        package = walked.get("context_package")
        if package is None:
            result["traverse"] = {
                "starting_address": walked.get("starting_address"),
                "paths": 0,
                "visited": [],
                "excluded": walked.get("excluded") or [],
            }
            result["uncertainty"] = list(walked.get("uncertainty") or []) or [
                f"address did not resolve: {walked.get('starting_address')}"
            ]
        else:
            result["traverse"] = {
                "starting_address": walked.get("starting_address"),
                "paths": len(walked.get("path") or []),
                "visited": [item.get("id") for item in walked.get("visited") or []],
                "excluded": walked.get("excluded") or [],
            }
            result["context_package"] = package
            # Token estimate of the rendered package, grounded in the resolved tokenizer.
            import json as _json

            token_estimate = estimate(_json.dumps(package, sort_keys=True))
            result["token_estimate"] = {
                "tokens": token_estimate.tokens,
                "method": token_estimate.method,
                "estimated": token_estimate.estimated,
            }
    else:
        result["uncertainty"] = list(found.get("uncertainty") or []) or [
            f"query did not resolve to an address: {destination.get('resolution_method', 'unresolved')}"
        ]
    return result


def _run_recipe(world_path: Path, recipe_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
    if recipe_id == "compile-context":
        return _run_compile_context(world_path, inputs)
    if recipe_id == "seed-foundation":
        return _run_seed_foundation(world_path, inputs)
    if recipe_id == "ingest-source":
        return _run_ingest_source(world_path, inputs)
    if recipe_id == "characterize-world":
        return _run_characterize_world(world_path, inputs)
    if recipe_id == "apply-template":
        return _run_apply_template(world_path, inputs)
    if recipe_id == "discover-domains":
        return _run_discover_domains(world_path, inputs)
    if recipe_id == "discover-constructs":
        return _run_discover_constructs(world_path, inputs)
    if recipe_id == "prepare-context":
        return _run_prepare_context(world_path, inputs)
    if recipe_id == "reconcile-claims":
        return _run_reconcile_claims(world_path, inputs)
    if recipe_id == "navigate-context":
        return _run_navigate_context(world_path, inputs)
    raise ValueError(f"recipe not implemented: {recipe_id}")


def run_recipe(world_path: Path, recipe_id: str, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    ensure_recipe_catalog(world_path)
    definition = recipe_catalog_by_id(world_path).get(recipe_id)
    if definition is None:
        raise ValueError(f"unknown recipe id: {recipe_id}")
    inputs = inputs or {}
    execution_id = f"recipe-exec-{uuid.uuid4().hex[:12]}"
    started_at = utc_now()
    before_files = _snapshot_files(world_path)
    # Staged-write safety net: snapshot every JSON file so a failed or
    # contract-invalid run rolls the World back to its pre-run state. The
    # execution record itself is written after the rollback decision.
    snapshot = snapshot_world(world_path)
    lifecycle = [
        {"step": "resolve_recipe_version", "status": "completed", "timestamp": started_at},
        {"step": "inspect_prerequisites_and_state", "status": "completed", "timestamp": utc_now()},
        {"step": "gather_inputs", "status": "completed", "timestamp": utc_now()},
    ]
    status = "completed"
    outputs: dict[str, Any] = {}
    error_message: str | None = None
    rolled_back: list[str] = []
    try:
        _validate_required_inputs(definition, inputs)
        lifecycle.append({"step": "execute_operations", "status": "in_progress", "timestamp": utc_now()})
        outputs = _run_recipe(world_path, recipe_id, inputs)
        validation_errors = validate_world(world_path)
        if validation_errors:
            raise ValueError(f"world failed validation after recipe: {validation_errors}")
        lifecycle[-1]["status"] = "completed"
        lifecycle.extend(
            [
                {"step": "validate_outputs", "status": "completed", "timestamp": utc_now()},
                {"step": "record_results_and_provenance", "status": "completed", "timestamp": utc_now()},
                {"step": "generate_proposals_or_changes", "status": "completed", "timestamp": utc_now()},
                {"step": "report_warnings_and_opportunities", "status": "completed", "timestamp": utc_now()},
            ]
        )
    except Exception as exc:  # noqa: BLE001
        status = "failed"
        error_message = str(exc)
        rolled_back = restore_snapshot(world_path, snapshot)
        lifecycle.append(
            {"step": "execute_operations", "status": "failed", "timestamp": utc_now(), "error": error_message}
        )
        lifecycle.extend(
            [
                {"step": "validate_outputs", "status": "skipped", "timestamp": utc_now()},
                {"step": "record_results_and_provenance", "status": "completed", "timestamp": utc_now()},
                {"step": "generate_proposals_or_changes", "status": "skipped", "timestamp": utc_now()},
                {"step": "report_warnings_and_opportunities", "status": "completed", "timestamp": utc_now()},
            ]
        )
    completed_at = utc_now()
    after_files = _snapshot_files(world_path)
    changed_files = sorted(after_files - before_files)
    execution = {
        "execution_id": execution_id,
        "kind": "RecipeExecution",
        "execution_contract_version": EXECUTION_CONTRACT_VERSION,
        "recipe_id": definition["id"],
        "recipe_version": definition["version"],
        "recipe_definition_path": f"recipes/definitions/{definition['id']}@{definition['version']}.json",
        "status": status,
        "started_at": started_at,
        "completed_at": completed_at,
        "inputs": inputs,
        "outputs": outputs,
        "lifecycle": lifecycle,
        "proposed_mutations": changed_files,
        "rolled_back_files": rolled_back,
        "warnings": [],
        "unresolved_questions": [],
        "failure": error_message,
        "runtime": {
            "agent_independent": True,
            "deterministic_operations": definition["deterministic_operations"],
            "model_assisted_operations": definition["model_assisted_operations"],
            "model_metadata": inputs.get("model_metadata"),
        },
        "reproducibility": {
            "recipe_contract_version": RECIPE_CONTRACT_VERSION,
            "execution_contract_version": EXECUTION_CONTRACT_VERSION,
            "deterministic_recipe": bool(definition["reproducibility"].get("deterministic", False)),
            "input_fingerprint": stable_id("recipe-input", definition["id"], str(sorted(inputs.items()))),
        },
    }
    execution_path = _record_execution(world_path, execution)
    execution["execution_path"] = execution_path.as_posix()
    return execution
