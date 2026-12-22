"""World Addressing Scheme (WAS) version 1.

An address names a canonical record and, separately, the perspective used to
approach it. The perspective (``via``, ``focus``) is not part of the record's
identity. Organizational changes do not mint a new identity.

Grammar ``was/1``::

    world://<world-id>/<type>/<ident>[?via=<type>/<ident>][&focus=<token>]
    <type>/<ident>[?...]

Relative addresses inherit the opened World's id. They do not inherit the
current record as a parent, and they cannot leave that World.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlencode

from ..utils import normalize_text
from .catalog import Catalog, load_catalog, load_registry, load_session_events, names_for, terminology

GRAMMAR = "was/1"
SCHEME = "world"

ADDRESS_TYPES = (
    "world",
    "domain",
    "construct",
    "entity",
    "relationship",
    "assertion",
    "evidence",
    "source",
    "observation",
    "context",
    "proposal",
    "story",
    "passage",
    "playthrough",
    "participant",
    "knowledge",
    "path",
    "scenario",
    "query",
)

TYPE_KIND = {
    "world": "World",
    "entity": "Entity",
    "relationship": "Relationship",
    "assertion": "Assertion",
    "evidence": "Evidence",
    "source": "Source",
    "observation": "Observation",
    "context": "Context",
    "proposal": "Proposal",
    "construct": "Proposal",
    "story": "Story",
    "passage": "Passage",
    "playthrough": "Playthrough",
    "participant": "Participant",
    "knowledge": "Knowledge",
}

KIND_TYPE = {
    "World": "world",
    "Entity": "entity",
    "Relationship": "relationship",
    "Assertion": "assertion",
    "Evidence": "evidence",
    "Source": "source",
    "Observation": "observation",
    "Context": "context",
    "Story": "story",
    "Passage": "passage",
    "Playthrough": "playthrough",
    "Participant": "participant",
    "Knowledge": "knowledge",
}

_IDENT_RAW = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._:%~+- ")
_FOCUS_OK = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._:- ")
RESOLVED = frozenset({"exact", "alias", "scoped"})
UNRESOLVED = frozenset({"ambiguous", "unresolved", "cross_world"})


class AddressError(ValueError):
    """The text is not a valid WAS/1 address."""


@dataclass
class Address:
    world_id: str | None
    type: str
    ident: str
    via: tuple[str, str] | None = None
    focus: str | None = None
    relative: bool = False

    def text(self, *, world_id: str | None = None) -> str:
        wid = world_id or self.world_id
        if not wid:
            raise AddressError("relative address has no world scope")
        base = f"world://{wid}/{self.type}/{_encode(self.ident)}"
        params: list[tuple[str, str]] = []
        if self.via:
            params.append(("via", f"{self.via[0]}/{_encode(self.via[1])}"))
        if self.focus:
            params.append(("focus", self.focus))
        if params:
            base += "?" + urlencode(params, quote_via=quote)
        return base


@dataclass
class Resolution:
    input: str
    method: str
    address: Address | None
    canonical: dict[str, str] | None
    record: dict[str, Any] | None
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    uncertainty: list[str] = field(default_factory=list)
    perspective: dict[str, Any] = field(default_factory=dict)
    coordinates: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, catalog: Catalog | None = None) -> dict[str, Any]:
        world_id = catalog.world_id if catalog is not None else (self.address.world_id if self.address else None)
        text = None
        if self.address is not None and (self.address.world_id or world_id):
            text = self.address.text(world_id=world_id)
        context = dict(self.perspective)
        if self.address and self.address.relative:
            context["scoped"] = True
        return {
            "grammar": GRAMMAR,
            "input": self.input,
            "address": text,
            "world_id": world_id,
            "type": self.address.type if self.address else None,
            "ident": self.address.ident if self.address else None,
            "resolution_method": self.method,
            "canonical": self.canonical,
            "record_status": None if self.record is None else self.record.get("status"),
            "epistemic": _epistemic(self.record, self.method),
            "navigational_context": context,
            "alternatives": self.alternatives,
            "uncertainty": self.uncertainty,
            "coordinates": self.coordinates,
        }


def format_address(
    world_id: str,
    address_type: str,
    ident: str,
    *,
    via: str | None = None,
    focus: str | None = None,
) -> str:
    parsed_via = _parse_via(via) if via else None
    return Address(world_id, address_type, ident, parsed_via, focus).text()


def address_for_record(world_id: str, record: dict[str, Any]) -> str:
    kind = str(record.get("kind") or "")
    if kind == "Proposal" and record.get("proposal_type") == "semantic_construct":
        address_type = "construct"
    else:
        address_type = KIND_TYPE.get(kind, "proposal" if kind == "Proposal" else "")
    if not address_type:
        raise AddressError(f"record {record.get('id')} has no address type")
    return format_address(world_id, address_type, str(record["id"]))


def parse_address(text: str, *, default_world_id: str | None = None) -> Address:
    raw = str(text).strip()
    if not raw or any(ch in raw for ch in "\\\n\r") or ".." in raw:
        raise AddressError(f"invalid address: {text}")
    path, _, query = raw.partition("?")
    via, focus = _query(query) if query else (None, None)
    if path.startswith("world://"):
        body = path[len("world://") :]
        world_id, sep, rest = body.partition("/")
        if not _ident_ok(world_id):
            raise AddressError(f"invalid world id in address: {text}")
        if not sep:
            return Address(world_id, "world", world_id, via, focus, relative=False)
        address_type, sep, ident = rest.partition("/")
        address_type = address_type.lower()
        if not sep or address_type not in ADDRESS_TYPES or not ident or "/" in ident:
            raise AddressError(f"invalid address: {text}")
        ident = _decode_ident(ident)
        return Address(world_id, address_type, ident, via, focus, relative=False)
    address_type, sep, ident = path.partition("/")
    address_type = address_type.lower()
    if not sep or address_type not in ADDRESS_TYPES or not ident or "/" in ident:
        raise AddressError(f"invalid address: {text}")
    return Address(default_world_id, address_type, _decode_ident(ident), via, focus, relative=True)


def resolve_address(
    world_path: Path,
    text: str,
    *,
    current: str | None = None,
    allow_cross_world: bool = False,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    catalog = catalog or load_catalog(world_path)
    try:
        current_address = parse_address(current, default_world_id=catalog.world_id) if current else None
    except AddressError as exc:
        raise AddressError(str(exc)) from exc
    if current_address and current_address.world_id and current_address.world_id != catalog.world_id:
        resolution = Resolution(
            input=text,
            method="cross_world",
            address=current_address,
            canonical=None,
            record=None,
            uncertainty=["current location belongs to a different World"],
        )
        return resolution.to_dict(catalog)
    try:
        address = parse_address(text, default_world_id=catalog.world_id)
    except AddressError:
        raise
    if address.world_id and address.world_id != catalog.world_id and not allow_cross_world:
        resolution = Resolution(
            input=text,
            method="cross_world",
            address=address,
            canonical=None,
            record=None,
            uncertainty=[f"address names World {address.world_id}, opened World is {catalog.world_id}"],
        )
        return resolution.to_dict(catalog)
    address.world_id = catalog.world_id
    if address.type == "query":
        return _resolve_query(catalog, text, address)
    method = "scoped" if address.relative else None
    matches, method = _match(catalog, address, inherited=method)
    if len(matches) == 1:
        record = matches[0]
        chosen = method or "exact"
        canonical = {
            "kind": str(record.get("kind") or record.get("record_type") or address.type),
            "id": str(record["id"]),
        }
        if address.type == "domain" and record.get("kind") == "Proposal":
            canonical = {"kind": "Proposal", "id": record["id"]}
        if address.type == "query":
            address = Address(
                catalog.world_id,
                _type_of(record),
                str(record["id"]),
                address.via,
                address.focus,
                relative=False,
            )
        resolution = Resolution(
            input=text,
            method=chosen,
            address=address,
            canonical=canonical,
            record=record,
            alternatives=_alternates(catalog, address, record),
            perspective=_perspective(catalog, address),
            coordinates=_coordinates(catalog, record, address),
        )
        return resolution.to_dict(catalog)
    if len(matches) > 1:
        resolution = Resolution(
            input=text,
            method="ambiguous",
            address=address,
            canonical=None,
            record=None,
            alternatives=[_alt(catalog, address.type, record, "alias") for record in matches],
            uncertainty=[f"{len(matches)} records match {address.type}/{address.ident}"],
            perspective=_perspective(catalog, address),
        )
        return resolution.to_dict(catalog)
    resolution = Resolution(
        input=text,
        method="unresolved",
        address=address,
        canonical=None,
        record=None,
        uncertainty=[f"no {address.type} matches {address.ident!r}"],
        perspective=_perspective(catalog, address),
    )
    return resolution.to_dict(catalog)


def describe(resolution: dict[str, Any]) -> str:
    method = resolution.get("resolution_method")
    address = resolution.get("address") or resolution.get("input")
    canonical = resolution.get("canonical") or {}
    lines = [f"{address} ({method})"]
    if canonical:
        lines.append(f"canonical {canonical.get('kind')} {canonical.get('id')}")
    status = resolution.get("record_status")
    if status:
        lines.append(f"status {status} / {resolution.get('epistemic')}")
    context = resolution.get("navigational_context") or {}
    if context.get("via"):
        lines.append(f"via {context['via'].get('address') or context['via'].get('resolution_method')}")
    if context.get("focus"):
        lines.append(f"focus {context['focus']}")
    for note in resolution.get("uncertainty") or []:
        lines.append(f"uncertainty: {note}")
    for alt in resolution.get("alternatives") or []:
        lines.append(f"alternative: {alt.get('address')} ({alt.get('resolution_method')})")
    return "\n".join(lines)


def _resolve_query(catalog: Catalog, text: str, address: Address) -> dict[str, Any]:
    from .engine import locate

    located = locate(catalog.world_path, address.ident.replace("-", " "), catalog=catalog, limit=5)
    destination = located.get("destination") or {}
    method = destination.get("resolution_method") or "unresolved"
    record = None
    canonical = destination.get("canonical")
    if isinstance(canonical, dict) and canonical.get("id") in catalog.records:
        record = catalog.records[canonical["id"]]
        address = Address(
            catalog.world_id,
            _type_of(record),
            str(record["id"]),
            address.via,
            address.focus,
            relative=False,
        )
    else:
        canonical = None
        method = "ambiguous" if method == "ambiguous" else "unresolved"
    notes = list(destination.get("uncertainty") or [])
    notes.extend(located.get("uncertainty") or [])
    resolution = Resolution(
        input=text,
        method=method if method in RESOLVED or method in UNRESOLVED else "semantic",
        address=address,
        canonical=canonical if record is not None else None,
        record=record,
        alternatives=list(destination.get("alternatives") or []),
        uncertainty=list(dict.fromkeys(notes)),
        perspective=_perspective(catalog, address),
        coordinates=_coordinates(catalog, record, address) if record is not None else {},
    )
    if resolution.method not in RESOLVED | UNRESOLVED:
        resolution.method = "semantic"
    return resolution.to_dict(catalog)


def _method(address: Address, matches: list[dict[str, Any]], inherited: str | None) -> str:
    del inherited
    if len(matches) == 1 and matches[0].get("id") == address.ident:
        return "exact"
    return "alias"


def _match(catalog: Catalog, address: Address, *, inherited: str | None) -> tuple[list[dict[str, Any]], str]:
    if address.type == "world":
        if address.ident == catalog.world_id:
            return [catalog.world], _method(address, [catalog.world], inherited)
        return [], "unresolved"
    if address.type == "path":
        found = [
            event
            for event in load_session_events(catalog.world_path)
            if event.get("path_id") == address.ident or event.get("id") == address.ident
        ]
        return found, inherited or "exact"
    if address.type == "scenario":
        matches = _scenarios(catalog, address.ident)
        return matches, _method(address, matches, inherited)
    if address.type == "domain":
        matches = _domains(catalog, address.ident)
        return matches, _method(address, matches, inherited)
    if address.type == "construct":
        matches = _constructs(catalog, address.ident)
        return matches, _method(address, matches, inherited)
    kind = TYPE_KIND.get(address.type)
    if kind is None:
        return [], "unresolved"
    pool = list(catalog.of_kind(kind).values())
    exact = [record for record in pool if record.get("id") == address.ident]
    if exact:
        return exact, _method(address, exact, inherited)
    wanted = normalize_text(address.ident)
    alias = [record for record in pool if wanted and wanted in names_for(record)]
    return alias, _method(address, alias, inherited)


def _constructs(catalog: Catalog, ident: str) -> list[dict[str, Any]]:
    wanted = normalize_text(ident)
    exact = []
    labels = []
    for record in catalog.constructs():
        if record["id"] == ident:
            exact.append(record)
        elif wanted and wanted in names_for(record):
            labels.append(record)
    if exact:
        return exact
    accepted = [record for record in labels if record.get("status") == "accepted"]
    return accepted or labels


def _domains(catalog: Catalog, ident: str) -> list[dict[str, Any]]:
    wanted = normalize_text(ident)
    constructs = []
    for record in catalog.constructs(accepted_only=True):
        if record["id"] == ident or (wanted and wanted in names_for(record)):
            constructs.append(record)
    terms = []
    for entry in terminology(catalog.world):
        names = [entry.get("term"), *(entry.get("aliases") or [])]
        if any(isinstance(name, str) and normalize_text(name) == wanted for name in names):
            terms.append(
                {
                    "id": normalize_text(str(entry["term"])).replace(" ", "-") or ident,
                    "kind": "terminology",
                    "record_type": "terminology",
                    "status": "declared",
                    "label": entry["term"],
                    "body": entry,
                }
            )
    if constructs and terms:
        return constructs + terms
    return constructs or terms


def _scenarios(catalog: Catalog, ident: str) -> list[dict[str, Any]]:
    wanted = normalize_text(ident)
    found = []
    for record in load_registry(catalog.world_path):
        if record.get("reality") != "hypothetical":
            continue
        scenario = str((record.get("lineage") or {}).get("scenario") or "")
        if record.get("id") == ident or (wanted and normalize_text(scenario) == wanted):
            found.append(record)
    return found


def _alternates(catalog: Catalog, address: Address, chosen: dict[str, Any]) -> list[dict[str, Any]]:
    if address.type != "construct":
        return []
    wanted = normalize_text(address.ident)
    alts = []
    for record in catalog.constructs():
        if record["id"] == chosen.get("id"):
            continue
        if record["id"] == address.ident or (wanted and wanted in names_for(record)):
            alts.append(_alt(catalog, "construct", record, "alias"))
    return alts


def _alt(catalog: Catalog, address_type: str, record: dict[str, Any], method: str) -> dict[str, Any]:
    actual = _type_of(record) if address_type == "query" else address_type
    if record.get("kind") == "terminology":
        actual = "domain"
    return {
        "address": format_address(catalog.world_id, actual, str(record["id"])),
        "id": record.get("id"),
        "kind": record.get("kind") or record.get("record_type"),
        "status": record.get("status"),
        "resolution_method": method,
    }


def _type_of(record: dict[str, Any]) -> str:
    if record.get("kind") == "Proposal" and record.get("proposal_type") == "semantic_construct":
        return "construct"
    if record.get("record_type") == "context_registry" and record.get("reality") == "hypothetical":
        return "scenario"
    if record.get("record_type") == "navigation_event":
        return "path"
    return KIND_TYPE.get(str(record.get("kind")), "proposal")


def _perspective(catalog: Catalog, address: Address) -> dict[str, Any]:
    context: dict[str, Any] = {}
    if address.focus:
        context["focus"] = address.focus
    if address.via:
        via_text = f"{address.via[0]}/{address.via[1]}"
        try:
            resolved = resolve_address(catalog.world_path, via_text, catalog=catalog)
        except AddressError as exc:
            resolved = {"resolution_method": "unresolved", "uncertainty": [str(exc)]}
        context["via"] = {
            "input": via_text,
            "address": resolved.get("address"),
            "resolution_method": resolved.get("resolution_method"),
            "canonical": resolved.get("canonical"),
            "uncertainty": resolved.get("uncertainty") or [],
        }
    return context


def _coordinates(catalog: Catalog, record: dict[str, Any], address: Address) -> dict[str, Any]:
    structural: list[dict[str, str]] = []
    semantic: list[str] = []
    if record.get("kind") == "Entity":
        for construct in catalog.constructs_for_entity(record["id"]):
            structural.append({"type": "construct", "id": construct["id"]})
            semantic.extend(member for member in catalog.construct_members(construct) if member != record["id"])
    temporal = None
    if record.get("kind") == "Evidence":
        temporal = record.get("observed_at")
    elif record.get("kind") == "Assertion":
        temporal = record.get("valid_until") or record.get("valid_from")
    return {
        "identity": {"type": _type_of(record), "id": record.get("id")},
        "structural": structural,
        "semantic": sorted(set(semantic))[:8],
        "temporal": temporal,
        "context": {"via": address.via[0] + "/" + address.via[1] if address.via else None, "focus": address.focus},
    }


def _epistemic(record: dict[str, Any] | None, method: str) -> str:
    if method in UNRESOLVED or record is None:
        return "unresolved"
    if record.get("reality") == "hypothetical":
        return "hypothetical"
    if record.get("kind") == "Assertion":
        level = record.get("interpretation_level")
        if level == "accepted" or record.get("status") == "accepted":
            return "accepted"
        if level == "inference" or record.get("status") == "conflicting":
            return "inferred" if level == "inference" else "asserted"
        return "asserted"
    if record.get("kind") == "Relationship":
        basis = record.get("relationship_basis")
        if basis == "inferred":
            return "inferred"
        if basis == "explicit":
            return "asserted"
        return "observed"
    if record.get("kind") == "Proposal":
        return "accepted" if record.get("status") == "accepted" else "unresolved"
    if record.get("status") == "accepted":
        return "accepted"
    if record.get("kind") in {"Observation", "Evidence", "Source"}:
        return "observed"
    return "observed"


def _encode(ident: str) -> str:
    return quote(ident, safe="._:-~")


def _decode_ident(ident: str) -> str:
    if any(ch not in _IDENT_RAW for ch in ident):
        raise AddressError(f"invalid address identifier: {ident}")
    decoded = unquote(ident).strip()
    if not decoded or "/" in decoded or "\\" in decoded or ".." in decoded:
        raise AddressError(f"invalid address identifier: {ident}")
    return decoded


def _ident_ok(value: str) -> bool:
    return bool(value) and " " not in value and all(ch in _IDENT_RAW for ch in value) and ".." not in value


def _parse_via(value: str) -> tuple[str, str]:
    address_type, sep, ident = unquote(value).partition("/")
    address_type = address_type.lower()
    if not sep or address_type not in ADDRESS_TYPES or not ident or "/" in ident:
        raise AddressError(f"invalid via: {value}")
    return address_type, _decode_ident(ident)


def _query(query: str) -> tuple[tuple[str, str] | None, str | None]:
    via = None
    focus = None
    for part in query.split("&"):
        if not part:
            continue
        key, sep, value = part.partition("=")
        if not sep:
            raise AddressError(f"invalid address query: {query}")
        key = unquote(key)
        if key == "via":
            via = _parse_via(value)
        elif key == "focus":
            focus = unquote(value).strip()
            if not focus or any(ch not in _FOCUS_OK for ch in focus):
                raise AddressError(f"invalid focus: {value}")
        else:
            raise AddressError(f"unknown address parameter: {key}")
    return via, focus
