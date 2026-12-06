"""Opt-in initial tuner-protocol-v1 graph drafting for native Codex.

Inputs are explicit Conductor-owned plan facts, not model approvals. The
caller must independently verify the inventories and source revision. This
helper performs structural checks only; it neither verifies semantic reviews
nor creates contracts, authenticates authority, dispatches, or advances gates.
"""
from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
import json
import re

ID = re.compile(r"[a-z0-9][a-z0-9_.:-]*")
SEQUENCE = frozenset({
    "REQUIRES_BEFORE", "VALIDATES_AFTER", "IMPLEMENTS_AFTER",
    "DOCUMENTS_AFTER", "VISUALIZES_AFTER", "GOVERNANCE_GATES",
})
TRIGGERS = frozenset({
    "CONTRACT_CHANGE", "INTERFACE_CHANGE", "POLICY_CHANGE",
    "SCHEMA_CHANGE", "USER_FLOW_CHANGE", "INITIALIZATION_ORDER_CHANGE",
    "GENERATED_ARTIFACT_CHANGE", "VALIDATION_REQUIREMENT_CHANGE",
    "AUTHORITY_CHANGE", "SOURCE_REVISION_CHANGE",
})


def digest(value):
    return sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")).hexdigest()


def exact(record, fields):
    if type(record) is not dict or set(record) != set(fields):
        raise ValueError("Unexpected or missing fields")


def nonempty(value):
    if type(value) is not str or not value.strip() or value != value.strip():
        raise ValueError("Expected nonempty normalized text")
    return value


def identifier(value):
    if not ID.fullmatch(nonempty(value)):
        raise ValueError("Invalid identifier")
    return value


def unique_strings(values):
    if type(values) is not list:
        raise ValueError("Expected list")
    result = [nonempty(value) for value in values]
    if not result or len(set(result)) != len(result):
        raise ValueError("Empty or duplicate list values")
    return sorted(result)


def compile_graph(plan, *, permitted_roles, required_roles, known_sources):
    """Serialize an initial draft using caller-verified role and source inventories."""
    exact(plan, ("session_id", "steps", "sequence_edges", "invalidation_edges"))
    session = identifier(plan["session_id"])
    # These sets must come from the trusted harness, not the model response.
    for values in (permitted_roles, required_roles, known_sources):
        if type(values) not in (set, frozenset) or not values:
            raise ValueError("Expected a nonempty set of trusted references")
        for value in values:
            nonempty(value)
    for role in permitted_roles | required_roles:
        identifier(role)
    if not required_roles <= permitted_roles:
        raise ValueError("Missing or unauthorized required roles")
    if "dagger" in permitted_roles:
        raise ValueError("Dagger excluded from this diagnostic")
    if type(plan["steps"]) is not list or not plan["steps"]:
        raise ValueError("Missing steps")
    nodes = {}
    outputs = set()
    for item in plan["steps"]:
        exact(item, ("id", "specialist", "domain", "ownership_scope",
                     "output_contract_type", "source_references"))
        node_id = identifier(item["id"])
        role = identifier(item["specialist"])
        domain = identifier(item["domain"])
        owner = nonempty(item["ownership_scope"])
        output = identifier(item["output_contract_type"])
        refs = unique_strings(item["source_references"])
        if role not in permitted_roles or node_id in nodes:
            raise ValueError("Unauthorized role or duplicate node")
        if not set(refs) <= known_sources:
            raise ValueError("Unknown source reference")
        # Multiple stages for a role are valid, duplicate owned outputs are not.
        if (domain, output) in outputs:
            raise ValueError("Duplicate output owner")
        outputs.add((domain, output))
        nodes[node_id] = {
            "node_id": node_id, "specialist": role, "domain": domain,
            "required": True, "ownership_scope": owner,
            "input_contracts": [], "output_contract_type": output,
            "status": "NOT_REQUESTED", "source_references": refs,
        }
    if not required_roles <= {node["specialist"] for node in nodes.values()}:
        raise ValueError("Missing required owner")
    sequence = {}
    if type(plan["sequence_edges"]) is not list:
        raise ValueError("Expected sequence edges")
    for edge in plan["sequence_edges"]:
        exact(edge, ("from_node", "to_node", "relation", "reason"))
        source, target = identifier(edge["from_node"]), identifier(edge["to_node"])
        relation = nonempty(edge["relation"])
        key = (source, target, relation)
        if (source not in nodes or target not in nodes or source == target
                or relation not in SEQUENCE or key in sequence):
            raise ValueError("Invalid sequence edge")
        sequence[key] = {"from_node": source, "to_node": target,
                         "relation": relation, "reason": nonempty(edge["reason"])}
    predecessor = {node: set() for node in nodes}
    for source, target, _ in sequence:
        predecessor[target].add(source)
    try:
        tuple(TopologicalSorter(predecessor).static_order())
    except CycleError as exc:
        raise ValueError("Sequence cycle") from exc
    connected = {endpoint for source, target, _ in sequence for endpoint in (source, target)}
    if len(nodes) > 1 and connected != set(nodes):
        raise ValueError("Isolated sequence node")
    invalidation = {}
    used_triggers = set()
    if type(plan["invalidation_edges"]) is not list:
        raise ValueError("Expected invalidation edges")
    for edge in plan["invalidation_edges"]:
        exact(edge, ("source_node", "target_node", "trigger_categories",
                     "invalidated_outputs", "required_reentry", "reason"))
        source, target = identifier(edge["source_node"]), identifier(edge["target_node"])
        triggers = unique_strings(edge["trigger_categories"])
        affected = unique_strings(edge["invalidated_outputs"])
        key = (source, target, tuple(triggers))
        trigger_keys = {(source, target, trigger) for trigger in triggers}
        if (source not in nodes or target not in nodes or source == target
                or not set(triggers) <= TRIGGERS or key in invalidation
                or used_triggers.intersection(trigger_keys)
                or type(edge["required_reentry"]) is not bool
                or affected != [nodes[target]["output_contract_type"]]):
            raise ValueError("Invalid invalidation edge")
        used_triggers.update(trigger_keys)
        invalidation[key] = {
            "source_node": source, "target_node": target,
            "trigger_categories": triggers, "invalidated_outputs": affected,
            "required_reentry": edge["required_reentry"],
            "reason": nonempty(edge["reason"]),
        }
    return {
        "schema_version": "tuner-protocol-v1",
        "graph_id": f"{session}.graph",
        "session_id": session, "graph_revision": 1,
        "nodes": [nodes[key] for key in sorted(nodes)],
        "sequence_edges": [sequence[key] for key in sorted(sequence)],
        "invalidation_edges": [invalidation[key] for key in sorted(invalidation)],
    }
