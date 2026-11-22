"""Independent Solidity source intake. Families are frozen before any label derivation."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import os
import shutil
import sys
import time

from contracts_v2 import digest
from core import ROOT, load, require, save, sha
from facts_v2 import ProgramExtractor
from frontend import compile_input, read_bundle
from graph import forward
from split_corpus import assign

def family_choices(registry, upstream, deny, seed):
    """Block by declared families, exact bytes and normalized compiler/source shapes."""
    require(registry["index_identity"] == digest({k:v for k,v in registry.items() if k != "index_identity"}),
            "independent_registry_digest")
    ids = {(r["source"], r["primary"]): r for r in upstream}
    parents = {}
    entries = []
    exclude = set(deny["source_hashes"])
    previous_families = set(deny["families"]) | set(registry["excluded_panel_families"])
    compound = {}
    def find(key):
        parents.setdefault(key, key)
        while parents[key] != key:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key
    def join(a, b):
        a, b = find(a), find(b)
        parents[max(a,b)] = min(a,b)
    for row in registry["rows"]:
        r = ids[row["source"], row["primary"]]
        require(all(r[k] == v for k,v in row.items()), "independent_upstream_mismatch")
        require(r["source"] not in exclude and r["family"] not in previous_families, "protected_family")
        require(r["license"] in ("MIT","BSD-3-Clause","Apache-2.0"), "license_not_screened")
        entries.append(r)
        f = r["family"]
        find(f)
        for name in ("source", "normalized_target_sha256", "ast_shape_sha256", "deployment_sha256"):
            value = r.get(name)
            if not value:
                continue
            other = compound.setdefault((name,value), f)
            join(f,other)
    clans = defaultdict(list)
    for r in entries:
        clans[find(r["family"])].append(r)
    ordered = sorted(clans.keys(), key=lambda k: digest([seed,k]))
    return clans, ordered

def catalog(args):
    a, b, cfg = load(ROOT/"protocol/training_eligibility.json.gz"), load(args.upstream), load(ROOT/"config/training.json")
    d = load(ROOT/"data/development_exclusions.json")
    require(sha(args.upstream.read_bytes()) == a["upstream_index_sha"], "raw_eligibility_index_digest")
    clans, order = family_choices(a,b,d,cfg["split_salt"])
    candidates = []
    for f in order[:cfg["graph_family_limit"]]:
        reps = sorted(clans[f],key=lambda r:digest([cfg["split_salt"],r["source"],r["primary"]]))
        row = reps[0]
        number = f"F{len(candidates)+1:03}"
        candidates.append(dict(row, id=number, blocked_family=f, source_path=f"corpus/sources/{number}.sol",
                               graph_path=f"corpus/graphs/{number}.json.gz", clan_size=len(reps)))
    available = []
    first = []
    for c in candidates:
        p = args.cache/(c["source"]+".sol")
        if not p.is_file():
            first.append(dict(id=c["id"],status="unsupported",reason="screened_source_cache_missing"))
            continue
        text = p.read_bytes()
        require(sha(text) == c["source"], "source_cache_digest")
        if len(text) > load(ROOT/"config/method.json")["max_source_bytes"]:
            first.append(dict(id=c["id"],status="budget_skipped",reason="source_bytes",bytes=len(text)))
            continue
        target = ROOT/c["source_path"]
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists():
            require(target.read_bytes() == text, "source_output_mismatch")
        else:
            target.write_bytes(text)
        available.append(c)
    # Inverted seven-token clone grouping is applied again on the actual selected source bytes.
    sortable = [dict(c, family=c["blocked_family"]) for c in available]
    valid, groups = assign(sortable,ROOT,d,cfg["split_salt"])
    rows = {r["id"]:r for r in candidates}
    for v in valid:
        v["upstream_family"] = rows[v["id"]]["family"]
        rows[v["id"]] = v
    out = dict(schema="R2IndependentIntakeV1", corpus_commit=a["corpus_commit"],
               registry_identity=a["index_identity"], upstream_index_sha=a["upstream_index_sha"],
               source_registry_rows=len(a["rows"]), source_only_union_groups=len(clans), split_salt=cfg["split_salt"],
               schedule=list(rows.values()), clone_groups=groups, initial_status=first)
    save(ROOT/"protocol/corpus_plan.json",out)
    print("frozen schedule",len(rows),"material present",len(valid),"family split",dict(Counter(x["split"] for x in valid)),flush=True)

def tools_version(version, bins, alternatives, pins):
    for f in (bins/("solc-windows-amd64-v"+version+".exe"), alternatives/version/"solc.exe"):
        if f.is_file() and version in pins:
            return f,pins[version]
    return None,None

def build_case(job):
    r, bins, alternate, pins, limits = job
    start = time.perf_counter()
    row = {"id":r["id"], "family":r["family"], "split":r["split"], "source_sha256":r["source"]}
    try:
        compiler, sha256 = tools_version(r["compiler"], Path(bins), Path(alternate), pins)
        if compiler is None:
            return dict(row,status="unsupported",reason="exact_compiler_unavailable",compiler=r["compiler"])
        raw = (ROOT/r["source_path"]).read_bytes()
        require(sha(raw) == r["source"],"training_source_mutation")
        settings = {"outputSelection":{"*":{"":["ast"],"*":["abi","metadata","evm.bytecode","evm.deployedBytecode","evm.methodIdentifiers"]}}}
        standard = {"language":"Solidity","sources":{"unit.sol":{"content":raw.decode("utf-8")}},"settings":settings}
        path = ROOT/"corpus/compiler"/r["id"]
        path.parent.mkdir(parents=True,exist_ok=True)
        os.environ["PR_SOLC_ARTIFACT_CACHE"] = str(ROOT/"runtime/solc_cache"/r["id"])
        compiled = read_bundle(path) if all((path/(f+".json.gz")).is_file() for f in ("standard-input","standard-output","ProgramBundle","native_ssa","extract_receipt")) else compile_input(standard,compiler,r["compiler"],r["id"],path,sha256)
        require(compiled[2][0]["sha256"] == r["source"],"compiled_source_mismatch")
        f = ProgramExtractor(compiled,"unit.sol:"+r["primary"],limits).build()
        graph = forward(f)
        if len(graph["nodes"]) > limits["max_graph_nodes"]:
            return dict(row,status="budget_skipped",reason="graph_size",nodes=len(graph["nodes"]),build_id=graph["build_id"])
        save(ROOT/r["graph_path"],graph)
        return dict(row,status="completed",graph_id=graph["graph_id"],build_id=graph["build_id"],
                    source_fact_id=f["artifact_id"],tools=graph["tools"],nodes=len(graph["nodes"]),
                    edges=len(graph["typed_edges"]),seconds=round(time.perf_counter()-start,4))
    except Exception as ex:
        return dict(row,status="technical_failure",reason=type(ex).__name__+":"+str(ex)[:450],
                    seconds=round(time.perf_counter()-start,4))

def compile_corpus(args):
    plan = load(ROOT/"protocol/corpus_plan.json")
    pins, limits = load(args.compiler_hashes),load(ROOT/"config/method.json")
    rows = [*plan["initial_status"]]
    jobs = [(x,str(args.compiler_dir),str(args.compiler_fallback),pins,limits)
            for x in plan["schedule"] if "split" in x]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(build_case,jobs):
            rows.append(row)
            if len(rows)%8==0:
                print("build receipts",len(rows),dict(Counter(x["status"] for x in rows)),flush=True)
                save(ROOT/"evidence/corpus_build_progress.json",rows)
    result = {"plan_id":digest(plan),"results":rows,"counts":dict(Counter(r["status"] for r in rows))}
    save(ROOT/"evidence/corpus_build.json",result)
    print(result["counts"],flush=True)

def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="mode",required=True)
    c = s.add_parser("catalog")
    c.add_argument("--upstream",required=True,type=Path)
    c.add_argument("--cache",required=True,type=Path)
    r = s.add_parser("compile")
    r.add_argument("--compiler-dir",required=True,type=Path)
    r.add_argument("--compiler-fallback",required=True,type=Path)
    r.add_argument("--compiler-hashes",required=True,type=Path)
    r.add_argument("--workers",type=int,default=4)
    a = p.parse_args()
    (catalog if a.mode=="catalog" else compile_corpus)(a)

if __name__=="__main__":
    main()
