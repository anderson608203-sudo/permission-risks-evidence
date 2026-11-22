"""Same graph facts for label derivation, capability discovery and proof bindings."""
from collections import defaultdict
from core import canonical, walk
from d1_atoms import atoms, gate_cells, is_role_form, control_form, shape
from facts_v2 import FLOW, key_terms, state_id
from graph import QueryView

def sender(term):
    return bool(term and term.get("kind") == "actual_sender")

def caller_predicate(term, cell):
    if is_role_form(term, cell):
        return True
    keys = key_terms(cell)
    return bool(term == cell and keys and sender(keys[-1])
                and all(x.get("kind") == "literal" for x in keys[:-1]))

def match_slot(a,b):
    return shape(a) == shape(b) and len(key_terms(a)) == len(key_terms(b))

def amount_inputs(value):
    return {v["id"] for v in walk(value) if v.get("kind") == "parameter"}

def paired(writes, debit):
    return [w for w in writes if w["id"] != debit["id"] and w["sign"] == "+"
            and w["holder"] and w["holder"] != debit["holder"] and w["quantity"] == debit["quantity"]
            and match_slot(w["cell"],debit["cell"])]

def allowance_path(view, pid, w):
    """Find the same consumed allowance and amount. Issuer/normal proof belongs to M5."""
    h, amt = w["holder"], w["quantity"]
    if not h or not amt or w["sign"] != "-":
        return None
    for guard in view.guards(pid):
        for pred in atoms(guard):
            op, args = pred.get("op"), pred.get("args",[])
            if op not in (">=","<=") or len(args)!=2:
                continue
            c,value = args if op==">=" else list(reversed(args))
            if c.get("kind")!="storage" or value!=amt:
                continue
            keys=key_terms(c)
            if len(keys)!=2 or not ((keys[0] == h and sender(keys[1])) or (keys[1] == h and sender(keys[0]))):
                continue
            if w["state"]!=state_id(c) and any(z["cell"]==c and z["sign"]=="-" and z["quantity"]==amt for z in view.writes(pid)):
                return c
    return None

class Influence:
    def __init__(self, view):
        self.view=view
        self.data={}
        self.writers=defaultdict(list)
        self.guards=defaultdict(list)
        self.related=defaultdict(list)
        self.flows=defaultdict(list)
        self.supply=defaultdict(list)
        self.delegations=defaultdict(list)
        self.amount_guard=defaultdict(list)
        self.role_grade=defaultdict(list)
        self.alternate_balances=set()
        self.source_units=set()
        self.key_profile=defaultdict(set)
        for entry,p in view.paths():
            pid=p["id"]
            if p["flow"] not in FLOW:
                continue
            wc=list(view.writes(pid))
            gs=view.guards(pid)
            roles=[]
            for cond in view.context_nodes(pid,"Condition"):
                for pred in atoms(cond["term"]):
                    for c in gate_cells(pred):
                        if c.get("kind")!="storage":
                            continue
                        row=(pid,cond["id"],pred,c)
                        self.related[shape(c)].append(row)
                        if caller_predicate(pred,c):
                            roles.append((pred,c))
                            self.role_grade[state_id(c)].append(dict(condition=cond["id"],path=pid,kind="caller_guard"))
                            self.guards[shape(c)].append(row)
                        elif control_form(pred,c):
                            self.guards[shape(c)].append(row)
            for w in wc:
                self.writers[shape(w["cell"])].append((pid,w))
                self.key_profile[w["state"]].add((len(key_terms(w["cell"])), bool(w["holder"])))
                if w["holder"] and w["sign"]=="-":
                    w["grant"]=allowance_path(view,pid,w)
                    if w["grant"]:
                        self.delegations[state_id(w["grant"])].append(dict(effect=w["id"],path=pid,
                                                                         kind="same_ordered_keys_consumed"))
                    if sender(w["holder"]):
                        self.alternate_balances.add(w["state"])
                    for other in paired(wc,w):
                        self.flows[w["state"]].append(dict(debit=w["id"],credit=other["id"],path=pid,
                                                         ordinary=sender(w["holder"]),kind="paired_holder_updates"))
                    for g in gs:
                        for pre in atoms(g):
                            if pre.get("op") not in (">",">=","<","<="):
                                continue
                            a=pre.get("args",[])
                            if w["cell"] in a and w["quantity"] in a:
                                self.amount_guard[w["state"]].append(dict(effect=w["id"],path=pid,kind="amount_availability"))
                for agg in wc:
                    if agg["state"] not in view.g["supply_states"] or agg["cell"].get("segments"):
                        continue
                    if w["holder"] and w["sign"] and w["sign"]==agg["sign"] and w["quantity"]==agg["quantity"] and w["state"]!=agg["state"]:
                        ev=dict(effect=w["id"],peer=agg["id"],path=pid,kind="observed_supply_and_holder_update")
                        self.supply[w["state"]].append(ev)
                        self.supply[agg["state"]].append(ev)
            self.data[pid]=dict(entry=entry,path=p,writes=wc,guards=gs,roles=roles,
                                effects=view.effects(pid))
        balance=set(view.graph["observations"].get("balanceOf(address)",[]))
        for sid in balance|set(view.g["supply_states"]):
            if self.supply[sid] or self.flows[sid]:
                self.source_units.add(sid)
        # Same authored ledger with paired ordinary effects and matched authored supply.
        for sid in set(self.supply)&set(self.flows):
            if self.supply[sid] and any(x["ordinary"] for x in self.flows[sid]):
                self.source_units.add(sid)
        for item in self.data.values():
            for w in item["writes"]:
                if w["state"] in self.source_units:
                    w["unit_basis"]="source"
        self.all_writes={w["id"]:w for item in self.data.values() for w in item["writes"]}

    def inputs(self, pid, operation):
        item=self.data[pid]
        n=self.view.n[operation]
        targets=[operation,*[c["id"] for c in self.view.context_nodes(pid,"Condition")]]
        seen=set()
        out=[]
        for target in targets:
            for v in self.view.linked(target,"uses_value"):
                kinds=sorted({x.get("kind") for x in walk(v["term"])} & 
                            {"actual_sender","parameter","transaction_value","transaction_origin"})
                if kinds and v["id"] not in seen:
                    seen.add(v["id"])
                    out.append(dict(node=v["id"],kinds=kinds,dependent=target))
        for v in self.view.context_nodes(pid,"Value"):
            if sender(v["term"]) and v["id"] not in seen:
                out.append(dict(node=v["id"],kinds=["actual_sender"],dependent=n["id"],binding="open_entry_caller"))
        return out

    def same_state_controls(self, pid, c):
        return [(wr,w) for wr,w in self.writers[shape(c)] if wr != pid and match_slot(c,w["cell"])]

    def observed_control(self):
        """Storage flags affecting an actual financial function, apart from amount checks."""
        out=defaultdict(list)
        for pid,item in self.data.items():
            own=[w for w in item["writes"] if w["state"] in self.source_units and w["sign"]=="-" and sender(w["holder"])]
            if not own:
                continue
            for cond in self.view.context_nodes(pid,"Condition"):
                for p in atoms(cond["term"]):
                    for c in gate_cells(p):
                        if c.get("kind")!="storage" or not control_form(p,c):
                            continue
                        sid=state_id(c)
                        if sid in self.source_units or not self.same_state_controls(pid,c):
                            continue
                        out[sid].append(dict(condition=cond["id"],path=pid,effect=own[0]["id"],kind="qualified_control_of_authored_effect"))
        return out
