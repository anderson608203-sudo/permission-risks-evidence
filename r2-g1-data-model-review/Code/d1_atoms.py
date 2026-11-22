"""Unmodified D1 ordered-cell and necessary-guard primitives."""
from core import canonical
def keys(x):return [s["key"] for s in x.get("segments",[]) if "key" in s]
def shape(x):return (x.get("root"),canonical(x.get("instance")),tuple("key" if "key" in s else canonical(s) for s in x.get("segments",[])))
def atoms(g):
    if g.get("op") in ("and","&&"):
        for a in g["args"]:yield from atoms(a)
    else:yield g
def walk(x):
    if isinstance(x,dict):
        yield x
        for v in x.values():yield from walk(v)
    if isinstance(x,list):
        for v in x:yield from walk(v)
def caller(x):return x.get("kind")=="actual_sender"
def storage(x):return x.get("kind")=="storage"
def gate_cells(g):
    # Only the direct positive or negative leaf of a necessary conjunct. Never lift an OR arm.
    if storage(g):return [g]
    if g.get("op")=="!":return gate_cells(g["args"][0])
    return [a for a in g.get("args",[]) if storage(a)]
def is_role_form(g,c):
    ks=keys(c)
    if g==c:return len(ks)==1 and caller(ks[0])
    return g.get("op")=="==" and c in g.get("args",[]) and any(caller(a) for a in g["args"])
def control_form(g,c):
    if g.get("op")=="!" and g["args"][0]==c:return True
    if g==c:return True
    h=g["args"][0] if g.get("op")=="!" else g
    if h.get("op") not in ("==","!=","<","<=",">",">="):return False
    return c in h["args"] and any(a.get("kind") in ("environment","block_timestamp") or a.get("kind")=="literal" and type(a.get("value")) in (bool,int) for a in h["args"] if a!=c)
