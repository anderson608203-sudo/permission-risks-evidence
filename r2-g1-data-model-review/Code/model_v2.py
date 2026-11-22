"""M3. Basis R-GCN, relation attention and independent P/F output logits."""
from collections import defaultdict
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
import torch
from torch import nn

from contracts_v2 import NODES, GROUPS, digest, record, validate
from core import load, require, sha, walk

RELATIONS = tuple(GROUPS) + tuple("reverse:" + k for k in GROUPS)
TAGS = ("mapping", "array", "numeric", "bool", "address", "string_bytes", "has_fields",
        "read", "write", "increase", "decrease", "indexed", "multiple_keys", "uses_sender",
        "uses_origin", "input", "cash_input", "literal", "predicate", "arithmetic",
        "constructor", "entry", "private", "payable", "flow_opaque", "external_effect",
        "source_bound_ast", "projection")
FEATURE_VERSION = digest(dict(version="structural_v2.0", kinds=NODES, tags=TAGS, relations=RELATIONS))
TASKS = ("P", "F")

def tensor_features(n):
    t=n.get("type","")
    term=n.get("term") or n.get("value") or {}
    keys=n.get("keys",[])
    kinds={a.get("kind") for a in walk(term)}
    attrs=(
        t.startswith("mapping("), "[" in t, t.startswith(("int","uint")), t=="bool",
        t.startswith("address"), t.startswith(("bytes","string")), bool(n.get("fields")),
        n.get("mode")=="read", n.get("mode")=="write", n.get("sign")=="+", n.get("sign")=="-",
        bool(keys),len(keys)>1,"actual_sender" in kinds,"transaction_origin" in kinds,
        "parameter" in kinds,"transaction_value" in kinds,"literal" in kinds,
        term.get("op") in ("==","!=",">",">=","<","<=","&&","||"),
        term.get("op") in ("+","-","*","/","%"),n.get("phase")=="deployment",
        bool(n.get("entry")),n.get("visibility") in ("internal","private"),
        n.get("mutability")=="payable",n.get("binding")=="unknown",
        n.get("effect_kind") not in (None,"storage_write"),n.get("source_binding")=="exact_if_statement",
        n.get("mode")=="generated_getter",
    )
    return [float(t==n["kind"]) for t in NODES] + [float(x) for x in attrs]

@dataclass
class LearningView:
    graph_id: str
    nodes: list
    x: torch.Tensor
    edge_index: torch.Tensor
    edge_type: torch.Tensor
    state_list: list

    @classmethod
    def from_graph(cls, graph):
        validate(graph,"SharedGraphV2")
        n=graph["nodes"]
        ids=[r["node_id"] for r in n]
        lookup={j:i for i,j in enumerate(ids)}
        states=[r["node_id"] for r in n if r["kind"]=="State"]
        features=torch.tensor([tensor_features(r) for r in n],dtype=torch.float32)
        edges=[]
        for r in graph["typed_edges"]:
            a,b=lookup[r["start"]],lookup[r["end"]]
            edges.append((a,b,RELATIONS.index(r["rel"])))
            edges.append((b,a,RELATIONS.index("reverse:"+r["rel"])))
        tensor=torch.tensor(edges,dtype=torch.long).reshape((-1,3))
        return cls(graph["graph_id"],ids,features,tensor[:,:2].T,tensor[:,2],states)

def pack(views,device):
    x=torch.cat([v.x for v in views]).to(device)
    index=[]
    offset=0
    for v in views:
        index.append(v.edge_index+offset)
        offset+=len(v.nodes)
    e=torch.cat(index,dim=1).to(device)
    r=torch.cat([v.edge_type for v in views]).to(device)
    ar=[]
    for i in r.unique().tolist():
        mask=r==i
        src,dst=e[:,mask]
        unique,inv,cnt=dst.unique(sorted=True,return_inverse=True,return_counts=True)
        ar.append((i,src,unique,inv,cnt))
    return (x,e,r,ar)

class RelationConv(nn.Module):
    def __init__(self, hidden, bases, dropout):
        super().__init__()
        self.basis=nn.Parameter(torch.empty(bases,hidden,hidden))
        self.mix=nn.Parameter(torch.empty(len(RELATIONS),bases))
        nn.init.xavier_uniform_(self.basis)
        nn.init.xavier_uniform_(self.mix)
        self.ident=nn.Linear(hidden,hidden)
        self.norm=nn.LayerNorm(hidden)
        self.drop=nn.Dropout(dropout)
    def forward(self,h,groups):
        weights=torch.einsum("rb,bxy->rxy",self.mix,self.basis)
        z=self.ident(h)
        for r,src,dst,inv,n in groups:
            subtotal=h.new_zeros((len(dst),h.shape[1])).index_add_(0,inv,h[src])
            message=(subtotal/n.unsqueeze(-1))@weights[r]
            z=z.index_add(0,dst,message)
        return self.norm(h+self.drop(torch.nn.functional.gelu(z)))

class RelationAttention(nn.Module):
    def __init__(self,width,heads,dropout):
        super().__init__()
        require(width%heads==0,"attention_dim")
        self.heads=heads
        self.d=width//heads
        self.qkv=nn.Linear(width,3*width,bias=False)
        self.key=nn.Parameter(torch.empty(len(RELATIONS),heads,self.d))
        self.value=nn.Parameter(torch.empty_like(self.key))
        nn.init.normal_(self.key,std=0.02)
        nn.init.normal_(self.value,std=0.02)
        self.rel_bias=nn.Parameter(torch.zeros(len(RELATIONS),heads))
        self.mix=nn.Linear(width,width)
        self.norm=nn.LayerNorm(width)
        self.drop=nn.Dropout(dropout)
    def forward(self,h,edge,rel):
        if not rel.numel():
            return h
        source,dest=edge
        q,k,v=self.qkv(h).view(-1,3,self.heads,self.d).unbind(1)
        logits=(q[dest]*(k[source]+self.key[rel])).sum(-1)/sqrt(self.d)+self.rel_bias[rel]
        max_by_dst=h.new_full((len(h),self.heads),float("-inf"))
        max_by_dst.scatter_reduce_(0,dest[:,None].expand_as(logits),logits.detach(),reduce="amax")
        exp=(logits-max_by_dst[dest]).exp()
        denom=h.new_zeros((len(h),self.heads)).index_add_(0,dest,exp)
        weight=exp/denom[dest].clamp_min(1.e-12)
        values=self.drop(weight).unsqueeze(-1)*(v[source]+self.value[rel])
        agg=h.new_zeros((len(h),self.heads,self.d)).index_add_(0,dest,values).flatten(1)
        return self.norm(h+self.drop(self.mix(agg)))

class StateNet(nn.Module):
    def __init__(self, cfg):
        super().__init__()
        require(cfg["architecture"]=="2xRGCN+1xRelationAttention","model_architecture_mismatch")
        width=cfg["hidden"]
        self.input=nn.Linear(len(TAGS)+len(NODES),width)
        self.conv=nn.ModuleList(RelationConv(width,cfg["bases"],cfg["dropout"]) for _ in range(2))
        self.att=RelationAttention(width,cfg["heads"],cfg["dropout"])
        self.output=nn.Linear(width,len(TASKS))
    def forward(self, batch):
        x,edges,r,groups=batch
        h=self.input(x)
        for layer in self.conv:
            h=layer(h,groups)
        return self.output(self.att(h,edges,r))

class Predictor:
    def __init__(self,path):
        self.path=Path(path)
        meta=load(self.path.with_suffix(".json"))
        require(meta["model_id"]==digest({k:v for k,v in meta.items() if k!="model_id"}),"weight_manifest_identity")
        require(meta["feature_version"]==FEATURE_VERSION and meta["tasks"]==list(TASKS),"model_semantics_incompatible")
        require(sha(self.path.read_bytes())==meta["weights_sha256"],"checkpoint_digest")
        self.meta=meta
        self.net=StateNet(meta["config"])
        self.net.load_state_dict(torch.load(self.path,map_location="cpu",weights_only=True),strict=True)
        require(all(bool(t.isfinite().all()) for t in self.net.state_dict().values()),"non_finite_model_weight")
        self.net.eval()

    @torch.inference_mode()
    def infer(self,graph,threshold):
        v=LearningView.from_graph(graph)
        scores=self.net(pack([v],"cpu")).sigmoid()
        require(bool(scores.isfinite().all()),"non_finite_model_score")
        want=set(v.state_list)
        rows=[]
        for i,n in enumerate(v.nodes):
            if n not in want:
                continue
            p,f=(float(x.item()) for x in scores[i])
            rows.append(dict(state_node_id=n,p_score=p,f_score=f,threshold=dict(threshold),
                 accepted={"P":p>=threshold["p"],"F":f>=threshold["f"]},inference_status="completed"))
        return semantic_report(graph,threshold,self.meta["model_id"],rows)

def semantic_report(graph,threshold,model_id=None,rows=()):
    state="completed" if model_id else "model_unavailable"
    return record("StateSemanticsV2",graph["build_id"],graph["target_id"],[graph["graph_id"]],
        anchors=graph["source_anchors"],status=state,graph_id=graph["graph_id"],
        model_id=model_id,feature_version=FEATURE_VERSION,inference_status=state,
        threshold=dict(threshold),rows=list(rows))
