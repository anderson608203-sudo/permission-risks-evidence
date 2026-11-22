"""Stable interfaces for the forward graph and its consumers."""
from core import canonical, identity, require

VERSION = "2.0.0"
NODES = ("Function", "State", "Access", "Condition", "Operation", "Value")
GROUPS = {
    "contains": "containment", "calls": "call", "applies_modifier": "call",
    "next": "sequence", "precedes": "sequence", "controls": "control",
    "path_requires": "control", "reads": "read", "writes": "write",
    "access_of": "storage", "indexed_by": "storage", "uses_value": "operand",
    "depends_on": "data",
}
ALIASES = {"SharedGraphV2": "graph_id", "StateSemanticsV2": "semantic_id",
           "PropertyRequestV2": "property_id", "VerificationResultV2": "verification_id",
           "RiskFindingV2": "finding_id"}

def digest(body):
    # Round trip to wire keys before sorting (compiler maps may use integer keys).
    import json
    return identity(json.loads(json.dumps(body, ensure_ascii=False, allow_nan=False)))

def record(kind, build, target, parents, *, anchors=(), status="completed", gaps=(), **data):
    out = dict(schema=kind, schema_version=VERSION, build_id=build, target_id=target,
               parents=list(parents), source_anchors=list(anchors), analysis_status=status,
               typed_gaps=list(gaps), **data)
    key = digest(out)
    out["artifact_id"] = key
    if kind in ALIASES:
        out[ALIASES[kind]] = key
    return out

def validate(obj, kind, *, parent=None, build=None, target=None):
    require(obj["schema"] == kind and obj["schema_version"] == VERSION, "unsupported_schema")
    alias = ALIASES.get(kind)
    src = {k: v for k, v in obj.items() if k not in {"artifact_id", alias}}
    require(obj["artifact_id"] == digest(src), "content_identity_mismatch")
    if alias:
        require(obj[alias] == obj["artifact_id"], "alias_identity_mismatch")
    if parent is not None:
        require(parent in obj["parents"], "parent_identity_mismatch")
    if build is not None:
        require(build == obj["build_id"], "build_identity_mismatch")
    if target is not None:
        require(target == obj["target_id"], "target_identity_mismatch")
    return obj
