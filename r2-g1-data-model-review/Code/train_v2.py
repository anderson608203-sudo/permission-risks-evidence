"""Actual independently masked weak supervision with family-separated model selection."""
import argparse
from collections import Counter
import os
from pathlib import Path
import platform
import random
import time

import torch
from torch.nn.functional import binary_cross_entropy_with_logits as bce
from contracts_v2 import digest, validate
from core import ROOT,load,require,save,sha
from model_v2 import FEATURE_VERSION,TASKS,LearningView,StateNet,pack

def cases(index,split,floor):
    rows=[]
    for c in index["cases"]:
        if c["split"]!=split:
            continue
        g=load(ROOT/c["graph"])
        v=LearningView.from_graph(g)
        l=load(ROOT/c["labels"])
        validate(l,"WeakStateLabelsV2",parent=g["graph_id"],build=g["build_id"],target=g["target_id"])
        require(l["artifact_id"]==c["labels_id"] and v.graph_id==c["graph_id"],"training_intake_identity")
        by_state={q["state"]:q["labels"] for q in l["rows"]}
        positions={node:i for i,node in enumerate(v.nodes)}
        indexes=[];ys=[];confidence=[]
        for state in v.state_list:
            t=[by_state[state][k] for k in TASKS]
            w=[o["confidence"] if o["value"] in (0,1) and o["confidence"]>=floor else 0. for o in t]
            if not any(w):
                continue
            indexes.append(positions[state])
            ys.append([o["value"] or 0 for o in t])
            confidence.append(w)
        if indexes:
            rows.append((v,torch.tensor(indexes),torch.tensor(ys,dtype=torch.float32),torch.tensor(confidence),c))
    return rows

def batches(rows,group):
    for i in range(0,len(rows),group):
        yield rows[i:i+group]

def minibatch(batch,device):
    xs=[];y=[];mask=[];n=0
    for v,i,yy,w,_ in batch:
        xs.append(i+n);y.append(yy);mask.append(w);n+=len(v.nodes)
    return pack([p[0] for p in batch],device),torch.cat(xs).to(device),torch.cat(y).to(device),torch.cat(mask).to(device)

def loss(p,y,mask,weight):
    term=bce(p,y,reduction="none",pos_weight=weight)*mask
    denom=mask.sum(dim=0)
    use=denom>0
    require(bool(use.any()),"no_observed_training_target")
    return (term.sum(dim=0)[use]/denom[use]).mean()

@torch.inference_mode()
def evaluate(net,rows,group,device,weight,threshold,save_predictions=False):
    net.eval()
    losses=[];actual=[];pred=[];ledger=[]
    for b in batches(rows,group):
        x,i,y,w=minibatch(b,device)
        p=net(x)[i]
        losses.append(float(loss(p,y,w,weight)))
        a=p.sigmoid().cpu()
        pred.append(a);actual.append((y.cpu(),w.cpu()))
        if save_predictions:
            start=0
            for v,idx,yy,ww,c in b:
                end=start+len(idx)
                for k in range(len(idx)):
                    ledger.append(dict(case=c["id"],graph=v.graph_id,state=v.nodes[int(idx[k])],
                                    scores=a[start+k].tolist(),
                                    weak_targets=[int(yy[k,j]) if ww[k,j] else None for j in range(2)]))
                start=end
    m={}
    y=torch.cat([a[0] for a in actual]);valid=torch.cat([a[1] for a in actual])>0
    p=torch.cat(pred)
    for j,task in enumerate(TASKS):
        yy=y[valid[:,j],j].eq(1);s=p[valid[:,j],j];b=s.ge(threshold[task.lower()])
        tp=int((b&yy).sum());tn=int((~b&~yy).sum());fp=int((b&~yy).sum());fn=int((~b&yy).sum())
        m[task]=dict(tp=tp,fp=fp,fn=fn,tn=tn,observed=len(yy),
            precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn) if tp+fn else None,
            f1=2*tp/(2*tp+fn+fp) if 2*tp+fn+fp else None,
            mean_score=float(s.mean()) if s.numel() else None)
    return dict(loss=sum(losses)/len(losses),weak_agreement=m,graphs=len(rows)),ledger

def per_class(rows):
    yy=torch.cat([r[2] for r in rows]);mask=torch.cat([r[3] for r in rows])
    pos=(yy*(mask>0)).sum(dim=0)
    neg=((1-yy)*(mask>0)).sum(dim=0)
    return pos,neg

def train(options):
    started=time.perf_counter()
    cfg=load(ROOT/"config/training.json")
    limits=load(ROOT/"config/method.json")
    index=load(ROOT/"dataset/index.json")
    atoms=Counter(c["family"] for c in index["cases"])
    membership={}
    for c in index["cases"]:
        require(membership.setdefault(c["family"],c["split"])==c["split"],"family_overlap_in_train")
    torch.set_num_threads(options.threads);torch.manual_seed(cfg["seed"])
    if options.device=="cuda":
        require(torch.cuda.is_available(),"cuda_unavailable")
        torch.cuda.manual_seed_all(cfg["seed"])
    torch.use_deterministic_algorithms(options.device=="cpu")
    net=StateNet(cfg).to(options.device)
    tt=cases(index,"train",cfg["confidence_floor"])
    vv=cases(index,"validation",cfg["confidence_floor"])
    require(tt and vv,"no_labeled_train_or_validation")
    pos,neg=per_class(tt)
    require(bool(((pos>0)&(neg>0)).all()),"missing_positive_or_negative_head")
    w=(neg/pos).clamp(0.25,12.).to(options.device)
    opt=torch.optim.AdamW(net.parameters(),lr=cfg["learning_rate"],weight_decay=0.0005)
    curve=[];best=None;score=float("inf");selected=0
    folder=Path(options.output)
    if not folder.is_absolute():folder=ROOT/folder
    require(folder.resolve().is_relative_to(ROOT),"output_scope")
    folder.mkdir(parents=True,exist_ok=True)
    for epoch in range(1,cfg["epochs"]+1):
        rng=random.Random(cfg["seed"]+epoch)
        rng.shuffle(tt)
        net.train()
        tr=[]
        for group in batches(tt,cfg["batch_graphs"]):
            x,i,y,mask=minibatch(group,options.device)
            opt.zero_grad(set_to_none=True)
            l=loss(net(x)[i],y,mask,w);l.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),1.0)
            opt.step();tr.append(float(l.detach()))
        v,_=evaluate(net,vv,cfg["batch_graphs"],options.device,w,limits["semantics"])
        if v["loss"]<score-1.e-7:
            selected=epoch;score=v["loss"]
            best={k:x.detach().cpu().clone() for k,x in net.state_dict().items()}
        val=dict(epoch=epoch,training_loss=sum(tr)/len(tr),validation=v)
        curve.append(val)
        print("epoch",epoch,round(val["training_loss"],4),round(v["loss"],4),flush=True)
        save(folder/"curve.json",curve)
        if epoch-selected>=cfg["early_stop"]:
            break
    require(best is not None,"no_finite_validation_checkpoint")
    net.load_state_dict(best)
    filename=folder/"weights.pt"
    torch.save(best,filename)
    fit_identity=digest(sorted([c for c in index["cases"] if c["split"]!="test"],key=lambda x:x["id"]))
    meta=dict(schema="PFGraphCheckpointV2",feature_version=FEATURE_VERSION,policy=index["policy"],tasks=list(TASKS),
         config=cfg,epochs_run=len(curve),selected_epoch=selected,weights_sha256=sha(filename.read_bytes()),
         fit_identity=fit_identity,torch=str(torch.__version__),device=options.device,thresholds=limits["semantics"])
    meta["model_id"]=digest(meta)
    save(filename.with_suffix(".json"),meta)
    # Only after weight selection and freeze do test graphs/labels enter the process.
    hold=cases(index,"test",cfg["confidence_floor"])
    report,preds=evaluate(net,hold,cfg["batch_graphs"],options.device,w,limits["semantics"],True) if hold else (None,[])
    save(folder/"test_predictions.json.gz",preds)
    save(folder/"training_receipt.json",dict(weights=meta,wall_seconds=round(time.perf_counter()-started,3),
         class_weights=w.cpu().tolist(),training_positives=pos.tolist(),training_negatives=neg.tolist(),
         split={f:dict(accepted_graphs=sum(c["split"]==f for c in index["cases"]),
                       labeled_graphs=len(q),groups=len({c["family"] for c in index["cases"] if c["split"]==f}))
                for f,q in (("train",tt),("validation",vv),("test",hold))},
         test=report,test_consumer="weak_supervision_agreement_only",runtime=dict(python=platform.python_version(),
         os=platform.platform(),threads=options.threads,pid=os.getpid(),parameter_count=sum(x.numel() for x in net.parameters()))))
    print("sealed model",meta["model_id"],"epoch",selected,flush=True)

if __name__=="__main__":
    a=argparse.ArgumentParser()
    a.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    a.add_argument("--output",default="model")
    a.add_argument("--threads",type=int,default=2)
    train(a.parse_args())
