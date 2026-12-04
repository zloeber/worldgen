from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from .utils import normalize_text

_CONVERSATION_FILE = re.compile(r"conversations(?:-\d+)?\.json$", re.IGNORECASE)
_MISSING_EXPORT = "could not locate conversations.json or conversations-*.json in ChatGPT export"

# Fenced code block pattern: ```language\ncode\n``` or ```\ncode\n```
_CODE_BLOCK_PATTERN = re.compile(r"```(\w*)\n([\s\S]*?)\n```", re.MULTILINE)


@dataclass(slots=True)
class ExtractedObservation:
    source_reference: str
    observed_at: str
    content: str
    author_role: str | None = None
    conversation_title: str | None = None
    code_blocks: list[dict[str, str]] = field(default_factory=list)


def _extract_code_blocks(text: str) -> tuple[str, list[dict[str, str]]]:
    """Extract fenced code blocks from text, return (cleaned_text, code_blocks).

    Each code_block dict has: language, code, char_start, char_end
    """
    code_blocks: list[dict[str, str]] = []
    cleaned_parts: list[str] = []
    last_end = 0

    for match in _CODE_BLOCK_PATTERN.finditer(text):
        start, end = match.span()
        language = match.group(1).strip().lower()
        code = match.group(2)

        # Add text before this code block
        if start > last_end:
            cleaned_parts.append(text[last_end:start])

        # Record the code block
        code_blocks.append(
            {
                "language": language or "unknown",
                "code": code,
                "char_start": str(start),
                "char_end": str(end),
            }
        )

        # Replace with placeholder
        cleaned_parts.append(f"\n[code block: {language or 'unknown'}]\n")
        last_end = end

    # Add remaining text
    if last_end < len(text):
        cleaned_parts.append(text[last_end:])

    cleaned_text = "".join(cleaned_parts)
    return cleaned_text, code_blocks


def _to_observed_at(value: object) -> str:
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("+00:00"):
            text = f"{text[:-6]}Z"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", text):
            return text
        try:
            value = float(text)
        except ValueError:
            return "1970-01-01T00:00:00Z"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        timestamp = float(value)
        if timestamp > 10_000_000_000:
            timestamp = timestamp / 1000.0
        if timestamp < 0:
            timestamp = 0
        moment = datetime.fromtimestamp(timestamp, UTC).replace(microsecond=0)
        return moment.isoformat().replace("+00:00", "Z")
    return "1970-01-01T00:00:00Z"


def _is_conversation_name(name: str) -> bool:
    path = PurePosixPath(name)
    if any(part == "__MACOSX" or part.startswith("._") for part in path.parts):
        return False
    if _CONVERSATION_FILE.fullmatch(path.name):
        return True
    return len(path.parts) >= 2 and path.parts[-2] == "conversations" and path.suffix.lower() == ".json"


def _coerce_conversations(payload: object, origin: str) -> list[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        conversations = payload.get("conversations")
        if isinstance(conversations, list):
            return [item for item in conversations if isinstance(item, dict)]
        if "mapping" in payload:
            return [payload]
    raise ValueError(f"unrecognized ChatGPT export JSON in {origin}")


def _load_conversation_text(text: str, origin: str) -> list[dict]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in ChatGPT export {origin}: {exc}") from exc
    return _coerce_conversations(payload, origin)


def _iter_conversation_documents(export_path: Path) -> list[tuple[str, str]]:
    if export_path.is_file() and export_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(export_path) as archive:
            names = sorted(
                name for name in archive.namelist() if _is_conversation_name(name) and not name.endswith("/")
            )
            if not names:
                raise FileNotFoundError(_MISSING_EXPORT)
            return [(name, archive.read(name).decode("utf-8")) for name in names]
    if export_path.is_file() and export_path.suffix.lower() == ".json":
        return [(export_path.name, export_path.read_text(encoding="utf-8"))]
    if export_path.is_dir():
        files = sorted(
            path
            for path in export_path.rglob("*.json")
            if path.is_file() and _is_conversation_name(path.relative_to(export_path).as_posix())
        )
        if not files:
            raise FileNotFoundError(_MISSING_EXPORT)
        return [(path.relative_to(export_path).as_posix(), path.read_text(encoding="utf-8")) for path in files]
    raise FileNotFoundError(_MISSING_EXPORT)


def _text_from_part(part: object) -> str:
    if isinstance(part, str):
        return part.strip()
    if isinstance(part, dict):
        for key in ("text", "content", "result"):
            value = part.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _text_from_content(content: object) -> str:
    if not isinstance(content, dict):
        return ""
    chunks: list[str] = []
    parts = content.get("parts")
    if isinstance(parts, list):
        for part in parts:
            text = _text_from_part(part)
            if text and text not in chunks:
                chunks.append(text)
    for key in ("text", "result", "user_instructions", "user_profile", "thoughts"):
        value = content.get(key)
        if isinstance(value, str):
            text = value.strip()
            if text and text not in chunks:
                chunks.append(text)
    return " ".join(chunks).strip()


def _observations_from_conversation(convo: dict) -> list[ExtractedObservation]:
    convo_id = convo.get("id") or convo.get("conversation_id") or "unknown-conversation"
    title = convo.get("title")
    conversation_title = title.strip() if isinstance(title, str) and title.strip() else None
    mapping = convo.get("mapping") or {}
    if not isinstance(mapping, dict):
        return []
    observations: list[ExtractedObservation] = []
    for message_id, node in mapping.items():
        if not isinstance(node, dict):
            continue
        message = node.get("message") or {}
        if not isinstance(message, dict):
            continue
        content = _text_from_content(message.get("content"))
        if not content:
            continue
        # Extract code blocks to avoid polluting entity extraction
        cleaned_content, code_blocks = _extract_code_blocks(content)
        author = message.get("author") if isinstance(message.get("author"), dict) else {}
        role = author.get("role") if isinstance(author, dict) else None
        author_role = role.strip() if isinstance(role, str) and role.strip() else None
        observations.append(
            ExtractedObservation(
                source_reference=f"conversation:{convo_id}:message:{message_id}",
                observed_at=_to_observed_at(
                    message.get("create_time") if message.get("create_time") is not None else convo.get("create_time")
                ),
                content=cleaned_content,
                author_role=author_role,
                conversation_title=conversation_title,
                code_blocks=code_blocks,
            )
        )
    return observations


def extract_chatgpt_observations(export_path: Path) -> list[ExtractedObservation]:
    observations: list[ExtractedObservation] = []
    for origin, text in _iter_conversation_documents(export_path):
        for convo in _load_conversation_text(text, origin):
            observations.extend(_observations_from_conversation(convo))
    return observations


def extract_markdown_repo_observations(repo_path: Path) -> list[ExtractedObservation]:
    observations: list[ExtractedObservation] = []
    for md_file in sorted(repo_path.rglob("*.md")):
        rel = md_file.relative_to(repo_path)
        for line_no, line in enumerate(md_file.read_text(encoding="utf-8").splitlines(), start=1):
            text = line.strip()
            if not text:
                continue
            observations.append(
                ExtractedObservation(
                    source_reference=f"{rel}:L{line_no}",
                    observed_at="1970-01-01T00:00:00Z",
                    content=text,
                )
            )
    return observations


def _extract_kubernetes_items(payload: object) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        items = payload.get("items")
        if isinstance(items, list):
            return [item for item in items if isinstance(item, dict)]
        if "kind" in payload:
            return [payload]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def _kubernetes_observations(items: list[dict[str, Any]], *, prefix: str = "") -> list[ExtractedObservation]:
    observations: list[ExtractedObservation] = []
    ref_prefix = f"{prefix.strip('/')}/" if prefix else ""
    for item in items:
        kind = str(item.get("kind") or "").lower()
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        status = item.get("status") if isinstance(item.get("status"), dict) else {}
        spec = item.get("spec") if isinstance(item.get("spec"), dict) else {}
        name = str(metadata.get("name") or "").strip()
        if not name:
            continue
        namespace = str(metadata.get("namespace") or "").strip()
        ns_text = f" in namespace {namespace}" if namespace else ""
        if kind == "node":
            ready = "Unknown"
            for condition in status.get("conditions") or []:
                if isinstance(condition, dict) and condition.get("type") == "Ready":
                    ready = "Ready" if str(condition.get("status")) == "True" else "NotReady"
                    break
            observations.append(
                ExtractedObservation(
                    source_reference=f"{ref_prefix}nodes/{name}",
                    observed_at="1970-01-01T00:00:00Z",
                    content=f"{name} is {ready}",
                )
            )
        elif kind == "persistentvolumeclaim":
            phase = str(status.get("phase") or "Unknown")
            observations.append(
                ExtractedObservation(
                    source_reference=f"{ref_prefix}pvc/{name}",
                    observed_at="1970-01-01T00:00:00Z",
                    content=f"{name} is {phase}{ns_text}",
                )
            )
        elif kind == "pod":
            phase = str(status.get("phase") or "Unknown")
            observations.append(
                ExtractedObservation(
                    source_reference=f"{ref_prefix}pods/{name}",
                    observed_at="1970-01-01T00:00:00Z",
                    content=f"{name} is {phase}{ns_text}",
                )
            )
        elif kind == "service":
            endpoint = str(spec.get("clusterIP") or "none")
            observations.append(
                ExtractedObservation(
                    source_reference=f"{ref_prefix}services/{name}",
                    observed_at="1970-01-01T00:00:00Z",
                    content=f"{name} endpoint is {endpoint}{ns_text}",
                )
            )
        elif kind == "ingress":
            rules = spec.get("rules") if isinstance(spec.get("rules"), list) else []
            if not rules:
                observations.append(
                    ExtractedObservation(
                        source_reference=f"{ref_prefix}ingresses/{name}",
                        observed_at="1970-01-01T00:00:00Z",
                        content=f"{name} is active{ns_text}",
                    )
                )
                continue
            for idx, rule in enumerate(rules):
                if not isinstance(rule, dict):
                    continue
                host = str(rule.get("host") or "*")
                paths = []
                http = rule.get("http") if isinstance(rule.get("http"), dict) else {}
                for path_item in http.get("paths") or []:
                    if isinstance(path_item, dict):
                        paths.append(str(path_item.get("path") or "/"))
                path_text = ",".join(paths) if paths else "/"
                observations.append(
                    ExtractedObservation(
                        source_reference=f"{ref_prefix}ingresses/{name}/{idx}",
                        observed_at="1970-01-01T00:00:00Z",
                        content=f"{name} routes {host}{path_text}{ns_text}",
                    )
                )
    return observations


def extract_kubernetes_observations(source_path: Path) -> list[ExtractedObservation]:
    payload = json.loads(source_path.read_text(encoding="utf-8"))
    return _kubernetes_observations(_extract_kubernetes_items(payload))


def _extract_argocd_apps(payload: object) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        apps = payload.get("items")
        if isinstance(apps, list):
            return [item for item in apps if isinstance(item, dict)]
        if payload.get("metadata") or payload.get("name"):
            return [payload]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def _argocd_observations(apps: list[dict[str, Any]], *, prefix: str = "applications") -> list[ExtractedObservation]:
    observations: list[ExtractedObservation] = []
    deduped: dict[str, dict[str, Any]] = {}
    for app in apps:
        metadata = app.get("metadata") if isinstance(app.get("metadata"), dict) else {}
        name = str(metadata.get("name") or app.get("name") or "").strip()
        if name:
            deduped[name] = app
    for name in sorted(deduped):
        app = deduped[name]
        status = app.get("status") if isinstance(app.get("status"), dict) else {}
        sync = status.get("sync") if isinstance(status.get("sync"), dict) else {}
        health = status.get("health") if isinstance(status.get("health"), dict) else {}
        spec = app.get("spec") if isinstance(app.get("spec"), dict) else {}
        source = spec.get("source") if isinstance(spec.get("source"), dict) else {}
        sync_status = str(sync.get("status") or app.get("syncStatus") or "").strip()
        health_status = str(health.get("status") or app.get("healthStatus") or "").strip()
        repo = str(source.get("repoURL") or app.get("repoURL") or "").strip()
        revision = str(source.get("targetRevision") or app.get("targetRevision") or "").strip()
        if sync_status:
            observations.append(
                ExtractedObservation(
                    source_reference=f"{prefix}/{name}",
                    observed_at="1970-01-01T00:00:00Z",
                    content=f"{name} is {sync_status}",
                )
            )
        if health_status:
            observations.append(
                ExtractedObservation(
                    source_reference=f"{prefix}/{name}/health",
                    observed_at="1970-01-01T00:00:00Z",
                    content=f"{name} health is {health_status}",
                )
            )
        if repo:
            version = revision or "unknown"
            observations.append(
                ExtractedObservation(
                    source_reference=f"{prefix}/{name}/repository",
                    observed_at="1970-01-01T00:00:00Z",
                    content=f"{name} tracks {repo}@{version}",
                )
            )
    return observations


def extract_argocd_observations(source_path: Path) -> list[ExtractedObservation]:
    documents: list[object] = []
    if source_path.is_file():
        documents.append(json.loads(source_path.read_text(encoding="utf-8")))
    else:
        for path in sorted(source_path.rglob("*.json")):
            documents.append(json.loads(path.read_text(encoding="utf-8")))
    apps: list[dict[str, Any]] = []
    for document in documents:
        apps.extend(_extract_argocd_apps(document))
    return _argocd_observations(apps)


def _decode_json_documents(text: str) -> list[object]:
    stripped = text.strip()
    if not stripped:
        return []
    decoder = json.JSONDecoder()
    docs: list[object] = []
    idx = 0
    while idx < len(stripped):
        while idx < len(stripped) and stripped[idx].isspace():
            idx += 1
        if idx >= len(stripped):
            break
        obj, end = decoder.raw_decode(stripped, idx)
        docs.append(obj)
        idx = end
    return docs


def _ansible_json_payload(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        return raw
    return {"stdout": json.dumps(raw)}


def _ansible_host_and_tier(source_path: Path, file_path: Path) -> tuple[str, str]:
    rel = file_path.relative_to(source_path)
    if len(rel.parts) == 1:
        return rel.stem, "setup"
    host = rel.parts[0]
    for part in rel.parts[1:-1]:
        if part in {"setup", "k8s", "nfs", "argocd"}:
            return host, part
    stem = Path(rel.name).stem
    if stem in {"setup", "k8s", "nfs", "argocd"}:
        return host, stem
    return host, "setup"


def extract_ansible_facts_observations(source_path: Path) -> list[ExtractedObservation]:
    observations: list[ExtractedObservation] = []
    files = (
        [source_path] if source_path.is_file() else sorted(path for path in source_path.rglob("*") if path.is_file())
    )
    for path in files:
        host, tier = _ansible_host_and_tier(source_path, path) if source_path.is_dir() else (source_path.stem, "setup")
        payload = _ansible_json_payload(path)
        if tier == "setup":
            facts = payload.get("ansible_facts")
            if not isinstance(facts, dict):
                continue
            hostname = str(facts.get("ansible_hostname") or host).strip() or host
            observations.append(
                ExtractedObservation(
                    source_reference=f"setup/hostname/{hostname}",
                    observed_at="1970-01-01T00:00:00Z",
                    content=f"{hostname} is host",
                )
            )
            for fact_key in ("ansible_distribution", "ansible_kernel", "ansible_processor_vcpus"):
                if fact_key in facts:
                    observations.append(
                        ExtractedObservation(
                            source_reference=f"setup/{fact_key}",
                            observed_at="1970-01-01T00:00:00Z",
                            content=f"{hostname} is {fact_key}={facts[fact_key]}",
                        )
                    )
        elif tier == "k8s":
            stdout = str(payload.get("stdout") or "").strip()
            for document in _decode_json_documents(stdout):
                observations.extend(_kubernetes_observations(_extract_kubernetes_items(document), prefix="k8s"))
        elif tier == "nfs":
            stdout = str(payload.get("stdout") or "")
            lines = [line.strip() for line in stdout.splitlines() if line.strip()]
            export_paths = {line.split()[0] for line in lines if line.startswith("/")}
            for export_path in sorted(export_paths):
                observations.append(
                    ExtractedObservation(
                        source_reference=f"nfs/exports/{host}",
                        observed_at="1970-01-01T00:00:00Z",
                        content=f"{export_path} is active",
                    )
                )
            for line in lines:
                if " type nfs" in line and " on " in line:
                    mount_target = line.split(" on ", 1)[1].split(" type ", 1)[0].strip()
                    observations.append(
                        ExtractedObservation(
                            source_reference=f"nfs/mounts/{host}",
                            observed_at="1970-01-01T00:00:00Z",
                            content=f"{mount_target} is mounted",
                        )
                    )
        elif tier == "argocd":
            stdout = str(payload.get("stdout") or "").strip()
            for document in _decode_json_documents(stdout):
                observations.extend(_argocd_observations(_extract_argocd_apps(document), prefix="argocd/applications"))
    return observations


ENTITY_PATTERN = re.compile(r"\b([A-Z][a-zA-Z0-9]+(?:\s+[A-Z][a-zA-Z0-9]+)*)\b")
ALIAS_PATTERN = re.compile(r"(?P<main>[A-Z][\w ]+?)\s+(?:aka|AKA)\s+(?P<alias>[A-Z][\w ]+)")
IS_PATTERN = re.compile(r"(?P<subject>[A-Za-z0-9][\w\-./: ]+?)\s+is\s+(?P<object>[^.]+)", re.IGNORECASE)

# Common sentence starters / pronouns / filler words that the regex catches but aren't entities
_STOPWORDS: set[str] = {
    "This",
    "That",
    "These",
    "Those",
    "Here",
    "There",
    "Where",
    "When",
    "Why",
    "How",
    "What",
    "Which",
    "Who",
    "Whose",
    "Whom",
    "I",
    "We",
    "You",
    "He",
    "She",
    "They",
    "It",
    "Me",
    "Us",
    "Him",
    "Her",
    "Them",
    "My",
    "Our",
    "Your",
    "His",
    "Her",
    "Its",
    "Their",
    "Mine",
    "Yours",
    "Ours",
    "Theirs",
    "A",
    "An",
    "The",
    "And",
    "But",
    "Or",
    "Nor",
    "So",
    "Yet",
    "For",
    "Can",
    "Could",
    "Will",
    "Would",
    "Should",
    "Must",
    "May",
    "Might",
    "Shall",
    "Do",
    "Does",
    "Did",
    "Is",
    "Are",
    "Was",
    "Were",
    "Has",
    "Have",
    "Had",
    "Be",
    "Been",
    "Being",
    "All",
    "Any",
    "Some",
    "No",
    "Not",
    "None",
    "Each",
    "Every",
    "Either",
    "Neither",
    "Both",
    "One",
    "Two",
    "First",
    "Last",
    "Next",
    "Previous",
    "New",
    "Old",
    "Good",
    "Bad",
    "Big",
    "Small",
    "Large",
    "Little",
    "Long",
    "Short",
    "High",
    "Low",
    "Right",
    "Wrong",
    "True",
    "False",
    "Yes",
    "No",
    "Maybe",
    "Perhaps",
    "Probably",
    "Certainly",
    "Definitely",
    "Just",
    "Only",
    "Also",
    "Even",
    "Still",
    "Yet",
    "Already",
    "Never",
    "Always",
    "Often",
    "Sometimes",
    "Usually",
    "Most",
    "More",
    "Less",
    "Much",
    "Many",
    "Few",
    "Several",
    "Above",
    "Below",
    "Under",
    "Over",
    "After",
    "Before",
    "During",
    "Since",
    "Until",
    "While",
    "Because",
    "Although",
    "Though",
    "If",
    "Unless",
    "Whether",
    "As",
    "Like",
    "Unlike",
    "Such",
    "Same",
    "Different",
    "Other",
    "Another",
    "Between",
    "Among",
    "Around",
    "Here",
    "There",
    "Where",
    "Everywhere",
    "Somewhere",
    "Anywhere",
    "Nowhere",
    "Now",
    "Then",
    "Today",
    "Tomorrow",
    "Yesterday",
    "Later",
    "Soon",
    "Recently",
    "Early",
    "Late",
    "Very",
    "Too",
    "Quite",
    "Rather",
    "Pretty",
    "Fairly",
    "Really",
    "Actually",
    "Basically",
    "Essentially",
    "Simply",
    "Totally",
    "Completely",
    "Entirely",
    "Partially",
    "Partly",
    "Mostly",
    "Mainly",
    "Primarily",
    "Generally",
    "Typically",
    "Normally",
    "Usually",
    "Frequently",
    "Occasionally",
    "Regularly",
    "Constantly",
    "Continuously",
    "Intermittently",
    "Periodically",
    "Randomly",
    "Deliberately",
    "Intentionally",
    "Accidentally",
    "Purposely",
    "Knowingly",
    "Unknowingly",
    "Consciously",
    "Unconsciously",
    "Voluntarily",
    "Involuntarily",
    "Freely",
    "Willingly",
    "Reluctantly",
    "Happily",
    "Sadly",
    "Angrily",
    "Calmly",
    "Quickly",
    "Slowly",
    "Carefully",
    "Carelessly",
    "Easily",
    "Successfully",
    "Correctly",
    "Properly",
    "Adequately",
    "Sufficiently",
    "Appropriately",
    "Effectively",
    "Efficiently",
    "Productively",
    "Creatively",
    "Innovatively",
    "Conventionally",
    "Traditionally",
    "Modernly",
    "Progressively",
    "Conservatively",
    "Liberally",
    "Radically",
    "Moderately",
    "Extremely",
    "Mildly",
    "Severely",
    "Slightly",
    "Significantly",
    "Substantially",
    "Considerably",
    "Noticeably",
    "Remarkably",
    "Extraordinarily",
    "Unusually",
    "Surprisingly",
    "Unexpectedly",
    "Predictably",
    "Naturally",
    "Obviously",
    "Clearly",
    "Evidently",
    "Manifestly",
    "Apparently",
    "Seemingly",
    "Presumably",
    "Supposedly",
    "Allegedly",
    "Reportedly",
    "Theoretically",
    "Practically",
    "Ideally",
    "Realistically",
    "Optimistically",
    "Pessimistically",
    "Hopefully",
    "Despairingly",
    "Confidently",
    "Doubtfully",
    "Positively",
    "Negatively",
    "Affirmatively",
    "Actively",
    "Passively",
    "Proactively",
    "Reactively",
    "Spontaneously",
    "Systematically",
    "Methodically",
    "Haphazardly",
    "Chaotically",
    "Orderly",
    "Neatly",
    "Cleanly",
    "Purely",
    "Simply",
    "Complexly",
    "Fundamentally",
    "Superficially",
    "Elementarily",
    "Thoroughly",
    "Wholly",
    "Fragmentarily",
    "Holistically",
    "Reductionistically",
    "Analytically",
    "Synthetically",
    "Deductively",
    "Inductively",
    "Abductively",
    "Logically",
    "Rationally",
    "Reasonably",
    "Sensibly",
    "Wisely",
    "Intelligently",
    "Cleverly",
    "Insightfully",
    "Perceptively",
    "Discerningly",
    "Judiciously",
    "Prudently",
    "Cautiously",
    "Attentively",
    "Mindfully",
    "Consciously",
    "Deliberately",
    "Intentionally",
    "Purposely",
    "Goal-orientedly",
    "Focusedly",
    "Concentratedly",
    "Single-mindedly",
    "Efficiently",
    "Productively",
    "Effectively",
    "Successfully",
    "Fruitfully",
    "Profitably",
    "Beneficially",
    "Advantageously",
    "Constructively",
    "Creatively",
    "Innovatively",
    "Originall",
    "Uniquely",
    "Novelly",
    "Revolutionarily",
    "Evolutionarily",
    "Incrementally",
    "Disruptively",
    "Sustainingly",
    "Breakthroughly",
    "Iteratively",
    "Agilely",
    "Flexibly",
    "Adaptively",
    "Responsively",
    "Proactively",
    "Preemptively",
    "Preventively",
    "Curatively",
    "Diagnostically",
    "Systemically",
    "Locally",
    "Globally",
    "Centralizedly",
    "Decentralizedly",
    "Distributedly",
    "Microservicely",
    "Serverlessly",
    "Containerizedly",
    "Virtualizedly",
    "Cloud-natively",
    "Hybridly",
    "Multi-cloud",
    "On-prem",
    "Off-prem",
    "Edge-ly",
    "IoT-ly",
    "AI-ly",
    "ML-ly",
    "DL-ly",
    "NLP-ly",
    "CV-ly",
    "RL-ly",
    "GenAI-ly",
    "LLM-ly",
    "RAG-ly",
    "Agentic-ly",
    "Autonomous-ly",
}

# Technical patterns that indicate real entities (version numbers, model names, part numbers, etc.)
_TECH_PATTERN = re.compile(r"[A-Z][a-zA-Z0-9]*[-_][A-Z0-9]+|[A-Z]{2,}\d+|\d+\.\d+(\.\d+)?|\b[A-Z]{3,}\b")


def extract_entity_candidates(text: str) -> list[str]:
    values = {match.group(1).strip() for match in ENTITY_PATTERN.finditer(text)}
    filtered = []
    for v in values:
        norm = normalize_text(v)
        if len(norm) <= 2:
            continue
        if v in _STOPWORDS:
            continue
        # Keep if it looks like a technical entity (has hyphen/underscore, version, acronym, etc.)
        # or if it's not a pure common word
        if _TECH_PATTERN.search(v) or any(c.isdigit() for c in v) or "-" in v or "_" in v:
            filtered.append(v)
        elif (
            v[0].isupper()
            and len(v) > 3
            and v.lower()
            not in {
                "this",
                "that",
                "with",
                "from",
                "have",
                "been",
                "were",
                "when",
                "then",
                "than",
                "them",
                "they",
                "there",
                "here",
                "what",
                "which",
                "who",
                "will",
                "would",
                "could",
                "should",
                "about",
                "after",
                "before",
                "because",
                "through",
                "between",
                "under",
                "over",
                "again",
                "where",
                "while",
                "during",
                "since",
                "until",
                "unless",
                "within",
                "without",
                "against",
                "among",
                "around",
                "behind",
                "beyond",
                "inside",
                "outside",
                "underneath",
                "throughout",
                "upward",
                "downward",
                "outward",
                "inward",
                "onward",
                "forward",
                "backward",
                "homeward",
                "skyward",
                "seaward",
                "landward",
                "eastward",
                "westward",
                "northward",
                "southward",
            }
        ):
            filtered.append(v)
    return sorted(filtered)


def extract_alias_pairs(text: str) -> list[tuple[str, str]]:
    return [(m.group("main").strip(), m.group("alias").strip()) for m in ALIAS_PATTERN.finditer(text)]


def extract_is_assertions(text: str) -> Iterable[tuple[str, str]]:
    for match in IS_PATTERN.finditer(text):
        yield (match.group("subject").strip(), match.group("object").strip())
