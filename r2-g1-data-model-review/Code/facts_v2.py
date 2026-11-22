"""M1. Extract scoped source facts from authenticated compiler and native SSA material."""
from collections import defaultdict
from pathlib import Path
from core import canonical, require, walk
from contracts_v2 import digest, record
from frontend import facts_for
from d1_atoms import keys
from pr_next_joint.frontend.storage import value_type
from pr_next_joint.investigation import initial_state
from pr_next_joint.investigation.summary import local_delta, holder

FLOW = ("normal", "returned")
TRACE = "downstream_evaluated_expressions_v1"

def state_id(term):
    fields = [str(x["field"]) for x in term.get("segments", []) if "field" in x]
    return "s:" + str(term["root"]) + "".join("." + i for i in fields)

def key_terms(term):
    # Access records preserve every enclosing key including interleaved struct fields.
    return [x["key"] for x in term.get("segments", []) if "key" in x]

def plain_gap(item):
    if isinstance(item, dict):
        return item.get("reason", item.get("kind", "unclassified_source_gap"))
    return str(item)

class ProgramExtractor:
    def __init__(self, compiled, target, limits):
        self.f = facts_for(compiled, target, limits)
        self.lk = self.f.lookups[target]
        self.target = target
        self.compiled = compiled
        self.rows = {k: {} for k in ("Function", "State", "Access", "Value", "Condition", "Operation")}
        self.relations = {}
        self.contexts = {}
        self.read_counts = defaultdict(int)
        self.gaps = list(self.f.gaps)
        self.anchor_index = defaultdict(list)
        for fun in compiled[0]["functions"]:
            a = fun["source_anchor"]
            self.anchor_index[a["file"]].append((a["start"], a["start"] + a["length"], fun["ast_id"]))

    def add(self, kind, key, anchor, **data):
        row = dict(node_id=key, id=key, kind=kind, source_anchor=anchor, anchor=anchor, **data)
        if key not in self.rows[kind]:
            self.rows[kind][key] = row
        return key

    def link(self, start, rel, end, **evidence):
        edge = dict(start=start, rel=rel, end=end, **evidence)
        self.relations[canonical(edge)] = edge

    def state(self, c):
        rid = c["root"]
        fields = [x["field"] for x in c.get("segments", []) if "field" in x]
        declaration = self.lk.nodes.get(fields[-1] if fields else rid)
        require(declaration is not None, "unbound_storage_declaration")
        return self.add("State", state_id(c), self.lk.anchor(declaration), root=rid, fields=fields,
                        type=declaration.get("typeDescriptions", {}).get("typeString", ""),
                        persistent=True, label="state_declaration")

    def value(self, path, term, anchor):
        k = "v:" + digest([path, term])[:24]
        if k in self.rows["Value"]:
            return k
        self.add("Value", k, anchor, term=term, frame=path,
                 binding="compiler_lowered" if term.get("kind") != "unknown" else "unknown")
        for n, child in enumerate(term.get("args", [])):
            if isinstance(child, dict):
                self.link(k, "depends_on", self.value(path, child, anchor), order=n, evidence="expression_operand")
        return k

    def access(self, owner, mode, n, path, term, anchor):
        k = f"{owner}:{mode}:{n}"
        state = self.state(term)
        ks = key_terms(term)
        self.add("Access", k, anchor, term=term, frame=path, mode=mode, state=state, keys=ks,
                 instance=term.get("instance"), type=value_type(term, self.lk))
        self.link(owner, "writes" if mode == "write" else "reads", k, evidence="lowered_access")
        self.link(k, "access_of", state, evidence="declaration_and_field")
        for j, key in enumerate(ks):
            vid = self.value(path, key, anchor)
            self.link(k, "indexed_by", vid, order=j, evidence="ordered_key")
        return k

    def expression(self, owner, path, term, anchor, role):
        if not isinstance(term, dict):
            return
        v = self.value(path, term, anchor)
        self.link(owner, "uses_value", v, role=role, evidence="compiler_lowered")
        seen = set()
        for atom in walk(term):
            if atom.get("kind") != "storage" or atom["root"] not in self.lk.nodes:
                continue
            token = canonical(atom)
            if token in seen:
                continue
            seen.add(token)
            i = self.read_counts[owner]
            self.read_counts[owner] += 1
            self.link(v, "depends_on", self.access(owner, "read", i, path, atom, anchor),
                      evidence="storage_expression")

    def lexical_body(self, anchor):
        items = [(end - start, k) for start, end, k in self.anchor_index[anchor["file"]]
                 if start <= anchor["start"] and anchor["start"] + anchor["length"] <= end]
        return "f:" + str(min(items)[1]) if items else None

    def functions(self):
        for f in self.compiled[0]["functions"]:
            fid = "f:" + str(f["ast_id"])
            kind = f["kind"]
            self.add("Function", fid, f["source_anchor"], declaration=f["ast_id"],
                     signature=f["name"], visibility=f["visibility"], mode=kind,
                     mutability=f["mutability"], entry=False,
                     phase="deployment" if kind == "constructor" else "runtime")
        for f in self.compiled[0]["functions"]:
            a = "f:" + str(f["ast_id"])
            for c in f["calls"]:
                b = "f:" + str(c["target_ast_id"])
                if b in self.rows["Function"]:
                    self.link(a, "calls", b, binding="compiler_reference", source_anchor=c["anchor"])
                else:
                    self.gaps.append(dict(kind="unbound_call_target", anchor=c["anchor"]))
            for d in f["modifiers"]:
                b = "f:" + str(d)
                if b in self.rows["Function"]:
                    self.link(a, "applies_modifier", b, binding="compiler_reference")
        for oid, entry in self.f.operations.items():
            fid = "f:" + str(entry["source"]["ast_id"])
            if fid not in self.rows["Function"]:
                self.add("Function", fid, entry["source"], declaration=entry["source"]["ast_id"],
                         visibility="external", mode="generated_getter", entry=True, phase="runtime")
            node = self.rows["Function"][fid]
            node["entry"] = True
            node.setdefault("applied_signatures", []).append(entry["function"])
            node.setdefault("applied_operations", []).append(oid)

    def syntactic_control(self):
        # True lexical control is limited to an AST branch containing the operation.
        # Flattened symbolic path assumptions are a separate relation.
        ops_by_file = defaultdict(list)
        for x in self.rows["Operation"].values():
            ops_by_file[x["anchor"]["file"]].append(x)
        for item in self.compiled[0]["functions"]:
            body = self.lk.nodes.get(item["ast_id"], {}).get("body")
            function = "f:" + str(item["ast_id"])
            for statement in walk(body):
                if statement.get("nodeType") != "IfStatement":
                    continue
                test = statement.get("condition")
                if not test or "id" not in test:
                    continue
                a = self.lk.anchor(test)
                for pol, field in ((True, "trueBody"), (False, "falseBody")):
                    child = statement.get(field)
                    if not child:
                        continue
                    span = self.lk.anchor(child)
                    for op in ops_by_file[span["file"]]:
                        pos = op["anchor"]
                        if span["start"] <= pos["start"] and pos["start"] < span["start"] + span["length"]:
                            cid = self.add("Condition", "astg:" + str(test["id"]), a,
                                           source_binding="exact_if_statement", term=None)
                            self.link(function, "contains", cid, scope="lexical")
                            self.link(cid, "controls", op["id"], polarity=pol,
                                      evidence="exact_ast_branch_span")

    def add_frame(self, pid, fun, entry, guards, writes, effects, raw, flow, gaps, phase):
        fid = fun
        a = entry["anchor"]
        ctx = dict(id=pid, function=fid, entry=entry, phase=phase, flow=flow,
                   gaps=list(gaps), evaluated=raw.get("evaluated_terms", []),
                   evaluation_kind=raw.get("evaluation_trace_kind"),
                   return_value=raw.get("return_value"), native_effects=raw.get("sensitive_effects", []),
                   read_calls=raw.get("read_calls", []))
        self.contexts[pid] = ctx
        caller = self.value(pid, {"kind": "actual_sender"}, a)
        self.link(fid, "contains", caller, path=pid, scope="applied")
        conds = []
        for i, term in enumerate(guards):
            cid = self.add("Condition", f"{pid}:g{i}", a, term=term, path=pid, index=i,
                           source_binding="lowered_path_entry_span")
            conds.append(cid)
            self.link(fid, "contains", cid, path=pid, order=i, scope="applied")
            self.expression(cid, pid, term, a, "condition")
        previous = None
        for j, w in enumerate(writes):
            c = w["path"]
            pos = w.get("source") or a
            sign, amount = local_delta(w)
            h = holder(c, self.lk)
            ks = keys(c)
            if h is None and len(ks) == 1 and ks[0].get("kind") == "storage" and value_type(ks[0], self.lk).startswith("address"):
                h = ks[0]
            oid = self.add("Operation", f"{pid}:w{j}", pos, effect_kind="storage_write",
                           path=pid, phase=phase, order=j, sign=sign, quantity=amount,
                           holder=h, value=w["value"], operator=w.get("operator"))
            self.link(fid, "contains", oid, path=pid, order=j, scope="applied")
            lexical = self.lexical_body(pos)
            if lexical and lexical != fid:
                self.link(lexical, "contains", oid, scope="lexical")
            if previous is not None:
                self.link(previous, "next", oid, path=pid, phase=phase, evidence="consecutive_storage_writes")
            previous = oid
            self.access(oid, "write", 0, pid, c, pos)
            self.expression(oid, pid, w["value"], pos, "rhs")
            if amount is not None:
                self.expression(oid, pid, amount, pos, "quantity")
            if h is not None:
                self.expression(oid, pid, h, pos, "holder")
            for cond in conds:
                self.link(cond, "path_requires", oid, path=pid, evidence="evaluated_guard")
        for j, eff in enumerate(effects):
            oid = self.add("Operation", f"{pid}:a{j}", eff.get("source") or a,
                           effect_kind=eff["kind"], path=pid, phase=phase, order=j, raw_effect=eff)
            self.link(fid, "contains", oid, path=pid, order=j, scope="applied")
            for k, v in eff.items():
                if k != "source" and isinstance(v, dict) and "kind" in v:
                    self.expression(oid, pid, v, eff.get("source") or a, k)
            for cond in conds:
                self.link(cond, "path_requires", oid, path=pid, evidence="evaluated_guard")

    def build(self):
        b, native, sources, receipt = self.compiled
        self.functions()
        initial = initial_state.model(self.f, self.target)
        for rid in initial["declarations"]:
            self.state(dict(root=rid, segments=[]))
        entry_anchor = next((c["source_anchor"] for c in b["contracts"]
                             if c["file"] + ":" + c["name"] == self.target and "source_anchor" in c), None)
        if entry_anchor is None:
            file, name = self.target.rsplit(":", 1)
            declaration, = [n for n in walk(b["ast_sources"][file])
                            if n.get("nodeType") == "ContractDefinition" and n.get("name") == name]
            entry_anchor = self.lk.anchor(declaration)
        for pid, summary in self.f.summaries.paths.items():
            op = self.f.operations[summary["operation"]]
            ast = op["source"]["ast_id"]
            entry = dict(id="f:" + str(ast), signature=op["function"], anchor=op["source"],
                         mutability=self.lk.nodes.get(ast, {}).get("stateMutability"))
            self.add_frame("p:" + pid, entry["id"], entry, summary["guards"], summary["ordered_writes"],
                           summary["effects"], self.f.paths[pid]["raw"], summary["flow"],
                           [plain_gap(r) for r in summary["residuals"]], "runtime")
        for i, one in enumerate(initial["constructor_paths"]):
            fid = self.add("Function", "f:deployment", entry_anchor, entry=False, phase="deployment",
                           mode="applied_constructor", signature="<deployment>")
            entry = dict(id=fid, signature="<deployment>", anchor=entry_anchor, mutability="nonpayable")
            self.add_frame(f"init:{i}", fid, entry, one["guards"], one["writes"],
                           one.get("sensitive_effects", []), one, one["flow"],
                           [plain_gap(r) for r in one.get("issues", []) + one.get("evaluation_gaps", [])],
                           "deployment")
        self.syntactic_control()
        # ABI anchors are only observation points. M3/M4 must corroborate actual effects.
        observed = defaultdict(list)
        for oid, op in self.f.operations.items():
            if op["function"] not in ("totalSupply()", "balanceOf(address)"):
                continue
            ast = self.lk.nodes.get(op["source"]["ast_id"], {})
            if ast.get("stateVariable"):
                observed[op["function"]].append(self.state(dict(root=ast["id"], segments=[])))
            for _, path in self.f.operation_paths(oid, True):
                t = path.get("return_value")
                if t and t.get("kind") == "storage" and t["root"] in self.lk.nodes:
                    observed[op["function"]].append(self.state(t))
        writers = initial["runtime_writers"]
        return record("ProgramFactsV2", b["build_id"], self.target, [self.f.identity],
            anchors=[entry_anchor], gaps=self.gaps, functions=list(self.rows["Function"].values()),
            states=list(self.rows["State"].values()), accesses=list(self.rows["Access"].values()),
            conditions=list(self.rows["Condition"].values()), operations=list(self.rows["Operation"].values()),
            values=list(self.rows["Value"].values()), path_facts=self.contexts,
            dependency_facts=list(self.relations.values()), source_pins={s["file"]:s["sha256"] for s in sources},
            tools=dict(compiler=receipt["compiler_version"], slither=b["native_ir"].get("slither_version"),
                       compiler_sha256=receipt["compiler_binary_sha256"], native_sha256=b["native_ir"]["sha256"]),
            original_material=dict(program_id=b["program_id"], ast_sha=digest(b["ast_sources"]),
                                   native_ssa_sha=digest(native), standard_input_sha=receipt["standard_input_sha256"],
                                   standard_output_sha=receipt["standard_output_sha256"]),
            phase=("deployment", "runtime"), runtime_writers=writers,
            observations={k: sorted(set(v)) for k, v in observed.items()})
