import copy
import json
import random
import unittest
from pathlib import Path
from adapters.codex.compile_coordination_draft import compile_graph, digest

FIXTURE = json.loads((Path(__file__).resolve().parents[1] /
    "fixtures/coordination/native-draft.json").read_text(encoding="utf-8"))
PLAN, IDENTITY, GRAPH = FIXTURE["plan"], FIXTURE["inventory"], FIXTURE["graph"]

class GraphCompilerTests(unittest.TestCase):
    def compile(self, plan=None, **kwargs):
        inputs = {"permitted_roles": set(IDENTITY["permitted_roles"]),
                  "required_roles": set(IDENTITY["required_roles"]),
                  "known_sources": set(IDENTITY["known_sources"])}
        inputs.update(kwargs)
        return compile_graph(copy.deepcopy(PLAN) if plan is None else plan, **inputs)

    def setUp(self):
        self.plan = copy.deepcopy(PLAN)

    def rejected(self):
        with self.assertRaises(ValueError):
            self.compile(self.plan)

    def test_exact_graph(self):
        self.assertEqual(self.compile(), GRAPH)
        self.assertEqual(digest(GRAPH), IDENTITY["graph_sha256"])

    def test_deterministic_under_permutation(self):
        rng = random.Random(6)
        for _ in range(20):
            for field in ("steps", "sequence_edges", "invalidation_edges"):
                rng.shuffle(self.plan[field])
            for step in self.plan["steps"]:
                rng.shuffle(step["source_references"])
            for edge in self.plan["invalidation_edges"]:
                rng.shuffle(edge["trigger_categories"])
            self.assertEqual(self.compile(self.plan), GRAPH)

    def test_no_authority_created(self):
        self.assertTrue(all(node["status"] == "NOT_REQUESTED" and
                            node["input_contracts"] == [] for node in self.compile()["nodes"]))
        self.assertNotIn("freeze", self.compile())
        self.assertNotIn("approval", self.compile())

    def test_duplicate_node(self):
        self.plan["steps"].append(copy.deepcopy(self.plan["steps"][0]))
        self.rejected()

    def test_duplicate_output(self):
        step = copy.deepcopy(self.plan["steps"][0])
        step["id"] = "different"
        self.plan["steps"].append(step)
        self.rejected()

    def test_missing_role(self):
        with self.assertRaises(ValueError):
            self.compile(required_roles={"not-a-role"})

    def test_unauthorized_role(self):
        self.plan["steps"][0]["specialist"] = "dagger"
        self.rejected()

    def test_missing_required_role(self):
        for item in self.plan["steps"]:
            if item["specialist"] == "arbiter":
                item["specialist"] = "conductor"
        self.rejected()

    def test_unknown_source(self):
        self.plan["steps"][0]["source_references"] = ["../../secret"]
        self.rejected()

    def test_unknown_endpoint(self):
        self.plan["sequence_edges"][0]["to_node"] = "missing"
        self.rejected()

    def test_self_edge(self):
        self.plan["sequence_edges"][0]["to_node"] = self.plan["sequence_edges"][0]["from_node"]
        self.rejected()

    def test_sequence_cycle(self):
        self.plan["sequence_edges"].append(
            {"from_node": "reconcile", "to_node": "route",
             "relation": "REQUIRES_BEFORE", "reason": "Cycle"})
        self.rejected()

    def test_unknown_sequence_relation(self):
        self.plan["sequence_edges"][0]["relation"] = "APPROVES"
        self.rejected()

    def test_duplicate_sequence_edge(self):
        self.plan["sequence_edges"].append(copy.deepcopy(self.plan["sequence_edges"][0]))
        self.rejected()

    def test_isolated_node(self):
        self.plan["steps"].append({
            "id": "isolated", "specialist": "overseer", "domain": "validation",
            "ownership_scope": "Additional check", "output_contract_type": "isolated-check",
            "source_references": self.plan["steps"][0]["source_references"]})
        self.rejected()

    def test_invalidation_cycle_permitted(self):
        self.plan["invalidation_edges"].append(
            {"source_node": "acceptance", "target_node": "architecture",
             "trigger_categories": ["CONTRACT_CHANGE"],
             "invalidated_outputs": ["architecture-contract"],
             "required_reentry": True, "reason": "Return to architecture owner"})
        self.assertEqual(len(self.compile(self.plan)["invalidation_edges"]),
                         len(GRAPH["invalidation_edges"]) + 1)

    def test_invalidation_bad_reference(self):
        self.plan["invalidation_edges"][0]["invalidated_outputs"] = ["not-owned"]
        self.rejected()

    def test_invalidation_requires_exact_boolean(self):
        self.plan["invalidation_edges"][0]["required_reentry"] = 1
        self.rejected()

    def test_invalidation_unknown_trigger(self):
        self.plan["invalidation_edges"][0]["trigger_categories"] = ["UNKNOWN"]
        self.rejected()

    def test_cannot_insert_status(self):
        self.plan["steps"][0]["status"] = "FROZEN"
        self.rejected()

    def test_overlapping_invalidation_trigger_rejected(self):
        edge = copy.deepcopy(self.plan["invalidation_edges"][0])
        edge["trigger_categories"] = [edge["trigger_categories"][0]]
        edge["required_reentry"] = not edge["required_reentry"]
        self.plan["invalidation_edges"].append(edge)
        self.rejected()

    def test_not_a_review_authentication_api(self):
        from adapters.codex import compile_coordination_draft
        self.assertFalse(hasattr(compile_coordination_draft, "check_semantic_review"))

    def test_invalidation_unknown_endpoint(self):
        self.plan["invalidation_edges"][0]["target_node"] = "missing"
        self.rejected()

    def test_invalidation_self_link(self):
        edge = self.plan["invalidation_edges"][0]
        edge["target_node"] = edge["source_node"]
        self.rejected()

    def test_duplicate_invalidation_key(self):
        self.plan["invalidation_edges"].append(copy.deepcopy(self.plan["invalidation_edges"][0]))
        self.rejected()

    def test_invalid_identifier(self):
        for bad in ("UPPER", "../escape", " space", 1, ""):
            with self.subTest(bad=bad):
                self.plan["steps"][0]["id"] = bad
                self.rejected()

    def test_unnormalized_ownership_text(self):
        self.plan["steps"][0]["ownership_scope"] = " trailing "
        self.rejected()

    def test_reference_sets_reject_malformed_types(self):
        for field in ("permitted_roles", "required_roles", "known_sources"):
            for bad in (None, [], "conductor", set(), {42}, {" "}, {"leading "}):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    self.compile(**{field: bad})

    def test_role_reference_set_rejects_invalid_identifier(self):
        with self.assertRaises(ValueError):
            self.compile(permitted_roles={"Conductor", *IDENTITY["permitted_roles"]})

    def test_fixture_required_workflow_reachability(self):
        graph = self.compile()
        adj = {node["node_id"]: set() for node in graph["nodes"]}
        for edge in graph["sequence_edges"]:
            adj[edge["from_node"]].add(edge["to_node"])
        def reachable(start, target):
            pending, seen = [start], set()
            while pending:
                node = pending.pop()
                if node == target:
                    return True
                if node not in seen:
                    seen.add(node)
                    pending.extend(adj[node])
            return False
        for before, after in (
            ("route", "review-graph"), ("review-graph", "architecture"),
            ("review-graph", "security"), ("architecture", "acceptance"),
            ("security", "acceptance"), ("architecture", "assemble"),
            ("security", "assemble"), ("acceptance", "assemble"),
            ("assemble", "record-freeze"), ("record-freeze", "continuation"),
            ("continuation", "implement"), ("implement", "verify"),
            ("implement", "security-review"), ("verify", "reconcile"),
            ("security-review", "reconcile"),
        ):
            with self.subTest(before=before, after=after):
                self.assertTrue(reachable(before, after))

    def test_fixture_required_invalidation_reentry(self):
        graph = self.compile()
        required = {
            ("architecture", "assemble", "CONTRACT_CHANGE"),
            ("security", "assemble", "CONTRACT_CHANGE"),
            ("acceptance", "assemble", "VALIDATION_REQUIREMENT_CHANGE"),
            ("assemble", "record-freeze", "CONTRACT_CHANGE"),
            ("record-freeze", "continuation", "AUTHORITY_CHANGE"),
            ("continuation", "implement", "AUTHORITY_CHANGE"),
            ("implement", "verify", "SOURCE_REVISION_CHANGE"),
            ("implement", "security-review", "SOURCE_REVISION_CHANGE"),
            ("implement", "architecture", "INTERFACE_CHANGE"),
            ("implement", "security", "POLICY_CHANGE"),
        }
        actual = {(edge["source_node"], edge["target_node"], category)
                  for edge in graph["invalidation_edges"] if edge["required_reentry"]
                  for category in edge["trigger_categories"]}
        self.assertTrue(required <= actual)

if __name__ == "__main__":
    unittest.main()
