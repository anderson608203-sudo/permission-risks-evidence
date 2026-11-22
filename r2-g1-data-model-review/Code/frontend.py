"""M1. Original standard input -> pinned solc and fresh Slither, or identity-checked retained compilation."""
from core import ROOT, load, save, sha, require
from pathlib import Path
import gzip
import importlib.util
import json
import tempfile

FILES=("standard-input.json","standard-output.json","ProgramBundle.json","native_ssa.json","extract_receipt.json")
def compile_input(standard_input, compiler, version, label, output, compiler_hash=None):
    compiler=Path(compiler)
    if compiler_hash:require(sha(compiler.read_bytes())==compiler_hash,"compiler binary SHA")
    crate=ROOT/"vendor/G/scripts/extract_compiler_facts.py"
    spec=importlib.util.spec_from_file_location("method_solc_slither",crate)
    tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        sub=Path(temp); inp=sub/"input.json";save(inp,standard_input)
        tool.run(inp,compiler,sub/"build",label,version.split("+")[0])
        for name in FILES:
            (output/(name+".gz")).write_bytes(gzip.compress((sub/"build"/name).read_bytes(),mtime=0))
    return read_bundle(output)
def read_bundle(folder):
    folder=Path(folder)
    si,so,bundle,native,receipt=[load(folder/(name+".gz")) for name in FILES]
    for name,field in ((FILES[0],"standard_input_sha256"),(FILES[1],"standard_output_sha256")):
        require(sha(gzip.decompress((folder/(name+".gz")).read_bytes()))==receipt[field],field)
    require(bundle["program_id"]==receipt["program_id"]==native["program_id"] and bundle["build_id"]==receipt["build_id"]==native["build_id"],"source/SSA origin")
    require(receipt["native_extractions"]==1 and all(so["sources"][f]["ast"]==a for f,a in bundle["ast_sources"].items()),"retained original AST")
    sources=[{"file":f,"content":v["content"],"sha256":sha(v["content"].encode())} for f,v in si["sources"].items()]
    return bundle,native,sources,receipt
def facts_for(compiled,target,limits):
    from pr_next_joint.investigation.program import Facts
    from pr_next_joint.investigation.contracts import Options
    bundle,native,sources,receipt=compiled
    return Facts(bundle,native,sources,Options(scope="AC",max_paths=limits["paths"],seconds=limits["seconds"],solver_timeout_ms=limits["solver_ms"]),[target])
