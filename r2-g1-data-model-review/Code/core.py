"""Shared serialization and artifact identities. Data and method use separate namespaces."""
from collections import defaultdict
from pathlib import Path
import gzip
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
G_SOURCE = ROOT / "vendor" / "G" / "src"
sys.path.insert(0, str(G_SOURCE))

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def identity(value):
    return sha(canonical(value).encode())

def load(path):
    path = Path(path)
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)

def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (canonical(value)+"\n").encode() if path.suffix == ".gz" else (json.dumps(value, ensure_ascii=False, indent=1)+"\n").encode()
    path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)

def walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)

def graph_identity(graph):
    payload={k:v for k,v in graph.items() if k != "sha256"}
    # Normalize compiler integer-key maps to their wire representation before ordering keys.
    return identity(json.loads(json.dumps(payload,ensure_ascii=False)))

def require(condition, error):
    if not condition:
        raise ValueError(error)
