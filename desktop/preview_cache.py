"""A device-bound, quota-limited preview contains text and file pointers, never image bytes."""
from dataclasses import fields
from pathlib import Path
from collections import Counter
from desktop.history import Batch,Picture,Record

KEY='artist-preview-v2'
SCALARS=[f.name for f in fields(Record) if f.name not in ('pictures','origins')]

def save(store,owner,batch):
    rows=[]
    for r in batch.rows:
        item={key:getattr(r,key) for key in SCALARS}
        item['origins']=r.origins
        item['pictures']=[]
        for p in r.pictures:
            if not isinstance(p,Picture):continue
            if p.reference!='embedded' and len(p.reference)>2048:continue
            item['pictures'].append(dict(source=str(p.source),offset=p.offset,slot=p.slot,reference=p.reference,
                allowed=list(map(str,p.allowed)),digest=p.digest,name=p.name,missing=p.missing))
        rows.append(item)
    store.set(KEY,dict(owner=owner,rows=rows,stats=dict(batch.stats),sources={h:str(p) for h,p in batch.sources.items()},
                       issues=batch.issues[:200],uploaded=sorted(batch.uploaded_sources),drive=sorted(batch.drive_sources)))

def load(store,owner):
    saved=store.get(KEY,{}) or {}
    b=Batch()
    if not owner or saved.get('owner')!=owner:return b
    for item in saved.get('rows',[]):
        r=Record(**{k:item[k] for k in SCALARS},origins=item.get('origins',[]))
        for p in item['pictures']:
            r.pictures.append(Picture(**{**p,'source':Path(p['source']),'allowed':tuple(map(Path,p['allowed']))}))
        b.rows.append(r)
    b.stats=Counter(saved['stats']);b.sources={h:Path(p) for h,p in saved['sources'].items()}
    b.issues=saved.get('issues',[]);b.drive_sources=set(saved.get('drive',[]));b.uploaded_sources=set(saved.get('uploaded',[]))
    return b
