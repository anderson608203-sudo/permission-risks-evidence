"""Automatic P/F supervision. Positive and negative evidence remain inspectable and conflicts abstain."""
import argparse
from collections import Counter
from core import ROOT, load, save
from contracts_v2 import digest, record
from graph import QueryView
from relations_v2 import Influence
POLICY_VERSION="pf_weak_supervision_v2.1"

def label_graph(g):
    view=QueryView(g)
    source=Influence(view)
    gates=source.observed_control()
    labels=[]
    for sid,n in view.n.items():
        if n["kind"]!="State":
            continue
        def vote(y,answer,family,source_refs,confidence):
            item=dict(sign=answer,rule=family,confidence=confidence,evidence=source_refs[:6])
            votes[y].append(item)
        votes={"P":[],"F":[]}
        if source.role_grade[sid]:
            vote("P",1,"caller_bound_predicate",source.role_grade[sid],.98)
        if source.delegations[sid]:
            vote("P",1,"structural_delegation_consumption",source.delegations[sid],.94)
        if gates[sid]:
            vote("P",1,"eligibility_control_of_observed_asset_action",gates[sid],.91)
        if sid in source.source_units:
            if source.flows[sid]:
                vote("F",1,"authored_paired_ledger_and_observation",source.flows[sid],.95)
            if source.supply[sid]:
                vote("F",1,"authored_aggregate_and_holder_update",source.supply[sid],.96)
        t=n.get("type","")
        singleton=[w for w in source.all_writes.values() if w["state"]==sid]
        effects=[dict(effect=w["id"],access=w["access"],kind="write_type") for w in singleton]
        # Typed booleans/addresses proven to mediate control are not fungible quantities.
        if (t in ("bool","address","address payable") or
                (t.startswith("mapping(") and t.endswith(("=> bool)", "=> address)")))) and (source.role_grade[sid] or gates[sid]):
            vote("F",0,"authorization_or_control_non_quantity",source.role_grade[sid]+gates[sid],.97)
        if source.delegations[sid] and sid not in source.source_units:
            vote("F",0,"consumable_delegation_without_value_effect",source.delegations[sid],.89)
        if source.amount_guard[sid] and sid in source.source_units and not source.role_grade[sid]:
            vote("P",0,"only_amount_capacity_guard_in_authored_ledger",source.amount_guard[sid],.91)
        if singleton and not n["fields"] and t in ("string","bytes") and all(w["cell_type"] in ("string","bytes") for w in singleton):
            # The storage type itself excludes the numeric asset roles under this label ontology.
            vote("F",0,"non_quantity_metadata_storage",effects,.76)
        dyn={k:n["fields"] if k=="fields" else n["root"] for k in ("root","fields")}
        row=dict(state=sid,anchor=n["anchor"],declaration=dyn,labels={})
        for task, evidence in votes.items():
            signs={o["sign"] for o in evidence}
            answer=next(iter(signs)) if len(signs)==1 else None
            row["labels"][task]=dict(value=answer, confidence=max((e["confidence"] for e in evidence),default=0) if answer is not None else 0,
                                      status="resolved_weakly" if answer is not None else "conflict" if signs else "abstained",votes=evidence)
        labels.append(row)
    return record("WeakStateLabelsV2",g["build_id"],g["target_id"],[g["graph_id"]],anchors=g["source_anchors"],
                  graph_id=g["graph_id"],policy=POLICY_VERSION,rows=labels)

def main():
    args=argparse.ArgumentParser()
    args.add_argument("--output",default="dataset")
    a=args.parse_args()
    prep=load(ROOT/"protocol/corpus_plan.json")
    builds=load(ROOT/"evidence/corpus_build.json")
    rows={r["id"]:r for r in prep["schedule"]}
    results=[];counts=Counter();by_status=Counter()
    for b in builds["results"]:
        if b["status"]!="completed":
            continue
        rr=rows[b["id"]]
        graph=load(ROOT/rr["graph_path"])
        lab=label_graph(graph)
        f=f"{a.output}/labels/{rr['id']}.json.gz"
        save(ROOT/f,lab)
        for row in lab["rows"]:
            for k,q in row["labels"].items():
                counts[f"{rr['split']}:{k}:{q['value'] if q['value'] is not None else '?'}"]+=1
                by_status[f"{k}:{q['status']}"]+=1
        results.append(dict(id=rr["id"],family=rr["family_group"],upstream_family=rr["upstream_family"],split=rr["split"],
                            graph=rr["graph_path"],graph_id=graph["graph_id"],labels=f,labels_id=lab["artifact_id"]))
    save(ROOT/a.output/"index.json", dict(policy=POLICY_VERSION, plan_id=digest(prep), corpus_compile_counts=builds["counts"],
         cases=results,node_label_counts=dict(sorted(counts.items())),status_counts=dict(by_status)))
    print("weak label graphs",len(results),dict(counts),flush=True)

if __name__=="__main__":
    main()
