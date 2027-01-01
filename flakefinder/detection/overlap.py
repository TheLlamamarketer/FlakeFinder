"""Connected overlap components in a shared registered sensor lattice."""
import numpy as np


def union_masks(observations,spacing):
    remaining=[r for r in observations if not r['reasons']]
    parent=list(range(len(remaining)))
    conflicts=set()
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    for i,a in enumerate(remaining):
        for j,b in enumerate(remaining[:i]):
            if a['field']==b['field'] or a['method']!=b['method']:
                continue
            if a.get('_component') is None or a.get('_component')!=b.get('_component'):
                continue
            apts,bpts=a['_mask'],b['_mask']
            overlap=len(apts & bpts)
            if not overlap:
                continue
            if a['layer']!=b['layer']:
                if len(a['_core']&b['_core'])>=.15*min(len(a['_core']),len(b['_core'])):
                    conflicts.update((i,j))
            elif overlap>=.25*min(len(apts),len(bpts)):
                parent[root(i)]=root(j)
    catalog=[]
    for group in sorted({root(i) for i in parent}):
        ids=[i for i in range(len(parent)) if root(i)==group]
        best=max(ids,key=lambda i:remaining[i]['score'])
        candidate=dict(remaining[best])
        candidate['id']=len(catalog)+1
        candidate['views']=sorted(set(remaining[i]['field'] for i in ids))
        candidate['pieces']=len(ids)
        if candidate.get('_component') is not None:
            union=set().union(*(remaining[i]['_mask'] for i in ids))
            candidate['union_um2']=len(union)*spacing**2
        if conflicts.intersection(ids):
            candidate.update(layer='unknown',confidence=0.,review_only=True,conflict=True)
        for i in ids:
            remaining[i]['group_id']=candidate['id']
        catalog.append(candidate)
    for r in observations+catalog:
        for key in ('_region','_mask','_core','_component'):
            r.pop(key,None)
    catalog.sort(key=lambda r:-r['score'])
    return catalog
