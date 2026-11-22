"""Deterministic source-only clone closure for the scheduled corpus."""
from collections import defaultdict
import re

TOKEN = re.compile(r'//[^\r\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_][A-Za-z_0-9]*|\d+|=>|==|>=|<=|!=|&&|\|\||[^\s]')
STRUCTURAL = set("contract interface library abstract is function modifier constructor returns receive fallback mapping struct enum event error emit require return public private external internal payable view pure bool address bytes string uint int if else for while revert continue break unchecked true false override virtual storage memory calldata delete new".split())

def shingles(text, name):
    tokens = [m.group() for m in TOKEN.finditer(text) if not m.group().startswith(("//","/*"))]
    for i,t in enumerate(tokens[:-1]):
        if t in ("contract","interface","library") and tokens[i+1] == name:
            start = tokens.index("{",i+2)
            depth = 1
            end = start+1
            while depth and end < len(tokens):
                depth += (tokens[end]=="{") - (tokens[end]=="}")
                end += 1
            tokens=tokens[start:end]
            break
    normalized=[]
    for t in tokens:
        if t in STRUCTURAL or re.fullmatch(r"(?:u?int|bytes)\d+",t):
            normalized.append(t)
        elif t[0].isdigit() or t[0] in "\"'":
            normalized.append("@")
        elif t[0].isalpha() or t[0]=="_":
            normalized.append("_")
        else:
            normalized.append(t)
    return {tuple(normalized[i:i+7]) for i in range(max(0,len(normalized)-6))}

def assign(rows, root, denied, salt):
    from contracts_v2 import digest
    from core import require
    inputs=sorted(rows,key=lambda r:r["id"])
    parent=list(range(len(inputs)))
    def top(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    def join(i,j):
        a,b=top(i),top(j)
        parent[max(a,b)]=min(a,b)
    vocabulary=defaultdict(list); features=[]; families={}
    for i,c in enumerate(inputs):
        require(c["source"] not in set(denied["source_hashes"]) and c["family"] not in set(denied["families"]),"blocked_lineage")
        join(i,families.setdefault(c["family"],i))
        terms=shingles((root/c["source_path"]).read_text("utf-8"),c["primary"])
        overlaps=defaultdict(int)
        for t in terms:
            for j in vocabulary[t]:
                overlaps[j]+=1
            vocabulary[t].append(i)
        for j,n in overlaps.items():
            size=min(len(terms),len(features[j]))
            if size>=25 and n/size>=0.84:
                join(i,j)
        features.append(terms)
    groups=defaultdict(list)
    for i,c in enumerate(inputs):
        groups[top(i)].append(c)
    manifest=[]
    for items in groups.values():
        k=digest(sorted(set(c["family"] for c in items)))
        bucket=int(digest([salt,k])[:8],16)/2**32
        split="train" if bucket<.70 else "validation" if bucket<.85 else "test"
        for c in items:
            c["family_group"]=k
            c["split"]=split
        manifest.append(dict(family_group=k,split=split,members=[c["id"] for c in items]))
    return inputs,manifest
