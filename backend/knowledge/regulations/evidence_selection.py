"""Select intact candidate parents using within-channel ranks, not cross-query logits."""
import math

def ranked_coverage(base_scores,channels,cards):
    def order(scores):
        if any(not math.isfinite(v) for v in scores.values()):raise ValueError("invalid relevance")
        return sorted(scores,key=lambda i:(-scores[i],i))
    ranks=[{i:r for r,i in enumerate(order(s),1)} for s in [dict(enumerate(base_scores)),*channels]]
    if not ranks[0]:return []
    neighbors=[next(iter(d)) for d in ranks[1:] if d]
    complex_=len(set(neighbors))>=2 and any(ranks[0].get(i,999)>3 for i in neighbors)
    budget=(8 if complex_ else 6) if any(channels) else 3
    best=[0.0]*len(ranks);selected=[];used=0
    while len(selected)<budget:
        candidates=[]
        for i,c in enumerate(cards):
            cost=sum(len(t.encode("utf8")) for t in (c["title"],*c["heading_path"],c["text"],*(c.get(k,"") for k in ("doc_id","version_id","section_id"))))+160
            if i in selected or len(c["text"])>4000 or used+cost>28000:continue
            relevance=[1/(2+d[i]) if i in d else 0 for d in ranks]
            gain=sum(max(0.,v-b) for v,b in zip(relevance,best))
            merit=(relevance[0] if not selected else gain+0.35*relevance[0]+0.15*sum(relevance[1:]))
            candidates.append((merit,-ranks[0][i],-i,i,relevance,cost))
        if not candidates:break
        _,_,_,i,rel,cost=max(candidates);selected.append(i);used+=cost
        best=[max(a,b) for a,b in zip(best,rel)]
    return selected
