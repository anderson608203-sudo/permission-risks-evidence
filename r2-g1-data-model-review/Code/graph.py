"""M2. One causal source graph with an explicit query projection."""
from collections import defaultdict
from core import require
from contracts_v2 import NODES, GROUPS, record, validate
from facts_v2 import state_id

def forward(facts):
    validate(facts, "ProgramFactsV2")
    nodes = sorted((n for k in ("functions", "states", "accesses", "conditions", "operations", "values")
                    for n in facts[k]), key=lambda n: n["node_id"])
    ids = {n["node_id"] for n in nodes}
    require(len(ids) == len(nodes) and {n["kind"] for n in nodes} <= set(NODES), "node_type_or_identity")
    edges = []
    for edge in facts["dependency_facts"]:
        require(edge["start"] in ids and edge["end"] in ids, "unbound_edge")
        edges.append(dict(edge, group=GROUPS[edge["rel"]]))
    return record("SharedGraphV2", facts["build_id"], facts["target_id"], [facts["artifact_id"]],
        anchors=facts["source_anchors"], gaps=facts["typed_gaps"], program_facts_id=facts["artifact_id"],
        underlying_facts_id=facts["parents"][0], source_pins=facts["source_pins"], tools=facts["tools"],
        nodes=nodes, typed_edges=edges, features="structural_v2.0",
        path_context=facts["path_facts"], observations=facts["observations"], runtime_writers=facts["runtime_writers"])

class QueryView:
    """No synthetic reverse messages. Path membership is checked using the actual graph edges."""
    def __init__(self, graph, facts=None):
        validate(graph, "SharedGraphV2")
        if facts is not None:
            validate(facts, "ProgramFactsV2", build=graph["build_id"], target=graph["target_id"])
            require(facts["artifact_id"] == graph["program_facts_id"], "shared_graph_program_identity")
        self.graph = graph
        self.n = {n["node_id"]: n for n in graph["nodes"]}
        self.out = defaultdict(list)
        self.inc = defaultdict(list)
        self.applied = defaultdict(list)
        for e in graph["typed_edges"]:
            require(e["rel"] in GROUPS and e["group"] == GROUPS[e["rel"]], "invalid_source_relation")
            require(e["start"] in self.n and e["end"] in self.n, "unbound_edge")
            self.out[e["start"], e["rel"]].append(e)
            self.inc[e["end"], e["rel"]].append(e)
            if e["rel"] == "contains" and e.get("scope") == "applied":
                self.applied[e["path"]].append(e)
        w = graph["runtime_writers"]
        # Adapter for the hash-pinned G/R1 verification helpers. No R1 graph is constructed.
        self.g = dict(build=graph["build_id"], target=graph["target_id"],
                      source_hashes=graph["source_pins"], source_facts=graph["underlying_facts_id"],
                      compiler=graph["tools"]["compiler"], runtime_writer_sites=w["sites"],
                      opaque_storage_writes=w["opaque_storage_writes"], unresolved_calls=w["unresolved_calls"],
                      extraction_gaps=graph["typed_gaps"], supply_states=graph["observations"].get("totalSupply()", []))

    def linked(self, node, rel):
        return [self.n[e["end"]] for e in sorted(self.out[node, rel], key=lambda e: e.get("order", 0))]

    def context_nodes(self, pid, kind):
        return [self.n[e["end"]] for e in sorted(self.applied[pid], key=lambda e:e.get("order",0))
                if self.n[e["end"]]["kind"] == kind]

    def paths(self, phase="runtime"):
        for pid, context in self.graph["path_context"].items():
            if context["phase"] == phase:
                require(context["function"] in self.n and self.n[context["function"]]["kind"] == "Function",
                        "path_function_missing")
                yield context["entry"], context

    def guards(self, path):
        return [c["term"] for c in self.context_nodes(path, "Condition")]

    def effects(self, path):
        return [o for o in self.context_nodes(path, "Operation") if o["effect_kind"] != "storage_write"]

    def writes(self, path):
        for op in self.context_nodes(path, "Operation"):
            if op["effect_kind"] != "storage_write":
                continue
            a, = self.linked(op["id"], "writes")
            s, = self.linked(a["id"], "access_of")
            yield dict(op, cell=a["term"], cell_type=a["type"], state=s["id"], access=a["id"],
                       unit_basis=None, grant=None)

    def dest(self, node, relation):
        if node == "app" and relation == "initialized_by":
            return [dict(c, guards=self.guards(c["id"]),
                         writes=[dict(path=w["cell"], source=w["anchor"], value=w["value"])
                                 for w in self.writes(c["id"])]) for _, c in self.paths("deployment")]
        return self.linked(node, relation)
