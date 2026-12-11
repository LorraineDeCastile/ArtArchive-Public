"""Immutable mounted-drive evidence storage, shared session links and Supabase indexing."""
from datetime import datetime,timezone
from hashlib import sha256,file_digest
from pathlib import Path
from io import BytesIO
import json
import os
import platform
import tempfile
from PIL import Image,ImageOps
from desktop import drive,library,history,contribution_analysis as analysis,contribution_sources as sources
from desktop.cloud import SUPABASE,require_ok

SCHEMA='artarchive-contributions/1'
DISMISSED='artarchive-contributions-dismissed/1'
IMPORTED='artarchive-contributions-imported/1'
DIALOGUE_TEXT=3000              # characters kept of one reply of the AI
GENERAL='系列通用'                 # where her words about a whole series are filed: no character's folder has this name

def packed(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def owner_key(owner):return sha256(owner.encode()).hexdigest()[:20]

def read_json(path):
    if path.stat().st_size>8*1024**2:raise ValueError('创作档案索引过大')
    return json.loads(path.read_bytes())

def immutable(root,parts,data):
    target=drive.resolve(root,parts)
    target.parent.mkdir(parents=True,exist_ok=True)
    expected=sha256(data).hexdigest()
    def check():
        with target.open('rb') as f:actual=file_digest(f,'sha256').hexdigest()
        if actual!=expected:raise ValueError('已有同名档案内容不同，已保留原件')
    if target.exists():check();return target
    fd,temp=tempfile.mkstemp(dir=target.parent,prefix='.aa-',suffix='.tmp')
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        try:os.rename(temp,target)
        except FileExistsError:pass
        check()
    finally:Path(temp).unlink(missing_ok=True)
    return target

def link(root,owner,sid,role='',adapter='codex',title='',auto=False):
    if adapter not in ('codex','chatgpt-export'):raise ValueError('不支持此会话来源')
    if identifiers:=sources.identifiers(sid):
        if len(identifiers)!=1 or identifiers[0]!=sid.lower():raise ValueError('会话 ID 无效')
    else:raise ValueError('请输入完整会话 ID')
    if role and role not in drive.role_dirs(root):raise ValueError('请选择现有角色目录')
    doc=dict(schema=SCHEMA,owner=owner_key(owner),session=sid.lower(),role=role,adapter=adapter,title=title[:200])
    if auto:doc['auto']=True
    data=packed(doc)
    immutable(root,[drive.CODEX,'ArtArchive会话索引',owner_key(owner),sha256(data).hexdigest()+'.json'],data)
    return doc

def dismiss(root,owner,sid,role):
    """Take back an automatic link. The link file stays; this note makes every device ignore it."""
    doc=dict(schema=DISMISSED,owner=owner_key(owner),session=sid.lower(),role=role)
    data=packed(doc)
    immutable(root,[drive.CODEX,'ArtArchive会话索引',owner_key(owner),sha256(data).hexdigest()+'.json'],data)
    return doc

def keep_general(root,owner,sid,series,title,statements,offset,dialogue=(),left_out=0,since=0):
    """A session the owner imported by its ID, as the style library reads it: her own words about the series as
    a whole, and what the AI said about the art with her answer to it (dialogue). The creation record never
    reads this; it is learning material. Kept on the Drive, in a folder of its own beside the session links,
    so every computer reads it though only one holds the original.
    since: this record holds only what was said after that place in the session; it adds to the whole reading
    that ended there (see merged)."""
    if sources.identifiers(sid)!=[sid.lower()]:raise ValueError('会话 ID 无效')
    doc=dict(schema=IMPORTED,owner=owner_key(owner),session=sid.lower(),series=series,title=title[:200],offset=offset,form=2,
             statements=[dict(id=s['id'],text=s['text'][:2000],time=s.get('time','')[:40]) for s in statements[:4000]],
             dialogue=[dict(id=d['id'],time=d.get('time','')[:40],role=d.get('role','')[:200],text=d['text'][:DIALOGUE_TEXT],
                            state=d['state'],reply=d.get('reply','')[:400]) for d in dialogue],left_out=left_out)
    if since:doc['since']=since
    data=packed(doc)
    immutable(root,[drive.CODEX,'ArtArchive会话索引',owner_key(owner),'imported',sha256(data).hexdigest()+'.json'],data)
    return doc

def imported_names(root,owner):
    """The file names of the imported records, without opening them: they change when something was imported."""
    folder=drive.resolve(root,[drive.CODEX,'ArtArchive会话索引',owner_key(owner),'imported'],reading=True)
    return sorted(p.name for p in folder.glob('*.json')) if folder.is_dir() and not sources.linked(folder) else []

def merged(docs):
    """One session's imported record out of everything written for it: the whole reading that read furthest (of
    the newest form), then what later readings added after it, in order. An answer of hers that arrived later
    replaces what was kept of the same reply of the AI before. None without a whole reading."""
    rank=lambda d:(d.get('form',1),d.get('offset',0))
    whole=[d for d in docs if not d.get('since')]
    if not whole:return None
    base=max(whole,key=rank)
    doc=dict(base,statements=list(base['statements']),dialogue=list(base.get('dialogue') or []))
    later=sorted((d for d in docs if d.get('since') and d.get('form',1)==base.get('form',1) and d['since']>=base.get('offset',0)),
                 key=lambda d:(d['since'],d.get('offset',0)))
    for part in later:
        said={s.get('id') for s in doc['statements'] if isinstance(s,dict)}|{s.get('text') for s in doc['statements'] if isinstance(s,dict)}
        doc['statements']+=[s for s in part['statements'] if isinstance(s,dict) and s.get('id') not in said and s.get('text') not in said]
        place={d.get('id'):n for n,d in enumerate(doc['dialogue']) if isinstance(d,dict)}
        for note in part.get('dialogue') or []:
            if not isinstance(note,dict):continue
            if note.get('id') in place:doc['dialogue'][place[note['id']]]=note
            else:place[note.get('id')]=len(doc['dialogue']);doc['dialogue'].append(note)
        doc['offset']=max(doc.get('offset',0),part.get('offset',0))
        doc['left_out']=(doc.get('left_out') or 0)+(part.get('left_out') or 0)
    return doc

_IMPORTED={}     # imported records are written once and named by their content: each is read from the Drive once

def imported(root,owner):
    """{session: its imported record}, each put together from all its readings (see merged). Version 0.6.4 kept
    them among the session links, without the dialogue."""
    base=drive.resolve(root,[drive.CODEX,'ArtArchive会话索引',owner_key(owner)],reading=True);found={}
    for folder in (base,base/'imported'):
        if not folder.is_dir() or sources.linked(folder):continue
        for path in folder.glob('*.json'):
            key=(str(folder),path.name)
            if key in _IMPORTED:doc=_IMPORTED[key]
            else:
                if sources.linked(path) or path.stat().st_size>8*1024**2:continue
                doc=read_json(path)
                if folder!=base:_IMPORTED[key]=doc      # the link notes beside the oldest records are many and small
            if doc.get('schema')!=IMPORTED or doc.get('owner')!=owner_key(owner) or sources.identifiers(str(doc.get('session','')))!=[doc['session']]:continue
            if not isinstance(doc.get('statements'),list):continue
            found.setdefault(doc['session'],[]).append(doc)
    return {sid:doc for sid,doc in ((sid,merged(docs)) for sid,docs in found.items()) if doc}

def _index(root,owner):
    folder=drive.resolve(root,[drive.CODEX,'ArtArchive会话索引',owner_key(owner)],reading=True)
    chosen={};automatic={};refused=set()
    if not folder.is_dir():return chosen,automatic,refused
    for path in folder.glob('*.json'):
        if sources.linked(path):continue
        doc=read_json(path)
        if doc.get('owner')!=owner_key(owner) or sources.identifiers(doc.get('session',''))!=[doc['session']]:continue
        role=drive.current(root,doc.get('role',''))          # a link made before its project directory was renamed
        if role!=doc.get('role',''):doc=dict(doc,role=role)
        if doc.get('schema')==DISMISSED:refused.add((doc['session'],role))
        elif doc.get('schema')==SCHEMA:(automatic if doc.get('auto') else chosen)[doc['session'],role]=doc
    return chosen,automatic,refused

def links(root,owner):
    """The owner's own choices always count; automatic links count until they are taken back."""
    return index(root,owner)[0]

def dismissed(root,owner):
    return _index(root,owner)[2]

def index(root,owner):
    """(the links that count, {role: sessions whose automatic link to it was taken back}) in one reading."""
    chosen,automatic,refused=_index(root,owner);taken={}
    for sid,role in refused:
        if (sid,role) not in chosen:taken.setdefault(role,set()).add(sid)
    return list({**{k:v for k,v in automatic.items() if k not in refused},**chosen}.values()),taken

def archive_base(root,role,owner):
    if role not in drive.role_dirs(root):raise ValueError('角色目录不存在')
    parts=[drive.ROLES,*role.split('/')]
    parent=drive.resolve(root,parts,reading=True)
    choices=[p.name for p in parent.iterdir() if p.is_dir() and not sources.linked(p) and
             ('创作档案' in p.name or '创作记录' in p.name)]
    folder='2.创作档案' if not choices else choices[0] if len(choices)==1 else None
    if not folder:raise ValueError('本角色有多个创作档案目录，需要指定一次归档位置')
    return [*parts,folder,'人工设计贡献',owner_key(owner)]

_READ={}     # version documents are written once and named by their content: each is read from the Drive once

def versions(root,role,owner):
    """Every stored version document of the role, whichever computer wrote it. Never changed by callers."""
    base=archive_base(root,role,owner)
    folder=drive.resolve(root,[*base,'versions'],reading=True)
    if not folder.is_dir():return []
    docs=[]
    for p in folder.glob('*.json'):
        if sources.linked(p):continue
        key=str(p)
        if key not in _READ:_READ[key]=read_json(p)
        doc=_READ[key]
        if doc.get('schema')==SCHEMA and drive.current(root,doc.get('role'))==role:docs.append(doc)
    return docs

def newest(docs,device=None):
    """The newest document of every computer, oldest first; with device, that computer's alone (or None)."""
    last={}
    for doc in docs:
        name=doc.get('device','')
        if name not in last or doc.get('checked_at','')>last[name].get('checked_at',''):last[name]=doc
    if device is not None:return last.get(device)
    return sorted(last.values(),key=lambda d:d.get('checked_at',''))

def combined(docs,refused=()):
    """One record of a role out of what every computer knows; None when there is nothing to show.

    A session's original stays on the computer it was held on, so each computer reads only part of a role's
    sessions. The newest document of each computer is added up; none replaces another, and a computer that
    could read nothing adds nothing. refused: sessions whose automatic link to the role was taken back. What
    came only from them is left out, on every computer at once and without waiting for the one that holds them.
    """
    parts=newest(docs)
    if not parts:return None
    cited=lambda row:[o for o in row.get('origins',[]) if o.get('session') not in refused]
    if len(parts)==1 and all(cited(row)==row.get('origins',[]) for row in parts[0].get('records',[])):return parts[0]
    read=[d for d in parts if d.get('sources')] or parts[-1:]
    last=read[-1]
    # The state of the work the checks are measured against: the newest one a computer could determine.
    current=next((d['current'] for d in reversed(read) if d.get('current',{}).get('sha256')),last.get('current',{}))
    records={}
    for doc in read:                                   # oldest first: a newer check of the same change replaces an older one
        for row in doc.get('records',[]):
            origins=cited(row)
            if not origins:continue
            check=row.get('check') or {}
            if check.get('status')=='pixel-confirmed' and current.get('sha256') and doc.get('current',{}).get('sha256')!=current['sha256']:
                # Confirmed against an earlier state of the work: not claimed until the computer holding the session checks again.
                row=dict(row,check=dict(check,status='unverified',reason='当前作品已更新，等待持有会话原件的电脑重新核对'))
            key=row.get('merge_key') or row['id'];seen=records.get(key)
            records[key]=dict(row,origins=[*(seen['origins'] if seen else []),*(o for o in origins if not seen or o not in seen['origins'])])
    rows=sorted(records.values(),key=lambda r:(r.get('original_time',''),r.get('id','')))
    used={h for row in rows for h in row.get('images',{}).values()}
    images={h:ref for doc in read for h,ref in doc.get('images',{}).items() if h in used}
    held={s.get('session') for doc in read for s in doc.get('sources',[])}-set(refused)
    missing={sid for doc in parts for sid in doc.get('missing_sessions',[])}-held-set(refused)
    if refused and not rows and not held and not missing:return None      # all it ever held was taken back
    excluded={}
    for doc in read:
        for reason,count in doc.get('excluded',{}).items():excluded[reason]=excluded.get(reason,0)+count
    return dict(last,current=current,devices=[d.get('device','') for d in read],records=rows,images=images,
                input_signature=analysis.digest(packed([sorted(d.get('input_signature','') for d in read),sorted(records)])),
                sources=[dict(s,device=doc.get('device','')) for doc in read for s in doc.get('sources',[])],
                missing_sessions=sorted(missing),excluded=excluded,
                statistics=dict(effective=sum(r['check']['status']=='pixel-confirmed' for r in rows),
                                unverified=sum(r['check']['status']!='pixel-confirmed' for r in rows),stored_images=len(images),
                                candidate_messages=sum(d.get('statistics',{}).get('candidate_messages',0) for d in read)))

CHECK='png-first/1'             # what the pixel check is measured against; a change has every role checked once more

def latest(root,role,owner,refused=()):
    """The role's record as all computers together know it (see combined)."""
    return combined(versions(root,role,owner),refused)

LIGHT_NOTE='这台电脑是轻量模式，不读取 PSD 源稿；这件作品导出 PNG 后自动核对'

def current_file(assets,role,light=False):
    """Which file stands for the role's current work, from the index alone: (asset or None, what is recorded).

    The exported PNG is the work as it is shown, so it is what the session pictures are compared with, on
    every computer alike. A PSD is read only for a role that has no PNG yet, and never in lightweight mode.
    """
    project,folder=role.split('/')
    name=library.role_folder(folder)[0]
    same=[a for a in assets if (a.project,a.role)==(project,name) and a.path and a.stamp]
    cover=next(iter(library.role_covers(same)),None)
    if cover is None:return None,dict(reason='当前作品未索引',files=[])
    if cover.ext in library.LAYERED:                 # no PNG stands for it yet
        sources=[a for a in same if a.ext in library.LAYERED]
        if len(sources)>1:return None,dict(reason='多个源稿与展示封面缺少唯一对应，当前版本待确定',files=[])
        if light:return None,dict(reason=LIGHT_NOTE,files=[])
    return cover,dict(path=cover.path,basis='当前源稿全尺寸合成图' if cover.ext in library.LAYERED else '当前 PNG',
                      files=[dict(path=cover.path,bytes=cover.size,stamp=cover.stamp)])

def current_work(root,assets,role,light=False):
    """The role's current work, read in full: (picture or None, what is recorded about it)."""
    source,meta=current_file(assets,role,light)
    if source is None:return None,meta
    path=library.safe_file(root,source.path)
    before=path.stat()
    with path.open('rb') as f:sha=file_digest(f,'sha256').hexdigest()
    image,_=library.preview(source,root,None)
    if path.stat().st_mtime_ns!=before.st_mtime_ns or path.stat().st_size!=before.st_size:
        raise ValueError('当前作品正在变化，稍后自动重试')
    item=dict(image=image.convert('RGBA'),profile=analysis.digest(image.info.get('icc_profile',b'')),hash=sha)
    return item,dict(meta,sha256=sha,width=image.width,height=image.height,png_check=[])

def save_image(root,base,item):
    # Reuse pCloud originals first, including images referenced by several edits.
    existing=drive.existing_file(root,len(item['data']),item['hash'])
    if existing:return dict(path=existing,sha256=item['hash'],original=True)
    with Image.open(BytesIO(item['data'])) as image:ext={'JPEG':'jpg','TIFF':'tif'}.get(image.format,image.format.lower())
    path=immutable(root,[*base,'media',item['hash']+'.'+ext],item['data'])
    return dict(path=path.relative_to(root).as_posix(),sha256=item['hash'],original=True)

def process(root,owner,role,source_rows,assets,catalog,store,stop=lambda:False,refused=()):
    project,folder=role.split('/');person=(project,library.role_folder(folder)[0])
    base=archive_base(root,role,owner)
    light=bool(getattr(store,'light',False))
    all_messages=[];source_states=[];excluded={};missing=[]
    for sid,paths in source_rows.items():
        if not paths:missing.append(sid);continue
        for path in paths:
            key='contribution-source-'+sha256((owner+'|'+role+'|'+str(path)).encode()).hexdigest()
            cache=store.get(key,{})
            stat=Path(path).stat()
            if cache.get('format')==sources.FORMAT and cache.get('size')==stat.st_size and cache.get('stamp')==stat.st_mtime_ns:
                data=cache
            else:
                data=sources.scan(path,sid,person,catalog,cache,stop)
                if stop():raise InterruptedError('已停止检查')
                store.set(key,data)
            all_messages.extend(data['messages'])
            source_states.append(dict(session=sid,source_name=Path(path).name,offset=data['offset'],tail=data['tail'],stamp=data['stamp']))
            for reason,count in data['excluded'].items():excluded[reason]=excluded.get(reason,0)+count
    # What this check depends on, known from the index without opening the work: the sessions as read, and
    # which file is the current work with its size and time. Only a change of these has the work read again.
    listed=current_file(assets,role,light)[1]
    stamp=analysis.digest(packed([CHECK,sources.FORMAT,source_states,listed,sorted(source_rows)]))
    # Each computer answers for what it can read itself. Comparing with another computer's document, which
    # was read from other sessions, made two computers rewrite the record in turns without end.
    stored=versions(root,role,owner)
    mine=newest(stored,platform.node())
    if mine and mine.get('input_signature')==stamp:
        return combined(stored,refused),drive.resolve(root,[*base,'versions',analysis.digest(packed(mine))+'.json'],reading=True)
    if not source_states:
        # None of the role's sessions is held here: this computer has nothing to add, reads no work and writes nothing.
        return combined(stored,refused) or unread(owner,role,stamp,listed,missing),None
    current,current_meta=current_work(root,assets,role,light)
    all_messages.sort(key=lambda m:(m['time'],m['line']))
    records,images,duplicates=analysis.analyze(all_messages,current,stop)
    # Chat windows can share literal directives and the same image bytes.
    unique={}
    for row in records:
        key=row['merge_key']
        if key in unique:
            unique[key]['origins'].extend(v for v in row['origins'] if v not in unique[key]['origins'])
        else:unique[key]=row
    records=list(unique.values())
    if stop():raise InterruptedError('已停止归档')
    refs={}
    for key,item in images.items():
        if stop():raise InterruptedError('已停止归档')
        refs[key]=save_image(root,base,item)
    for row in records:
        check=row['check']
        before=images.get(row['images'].get('before'));after=images.get(row['images'].get('after'))
        if before and after:
            data=analysis.comparison(before,after,check.get('box') if check.get('local') else None)
            filename=analysis.digest(data)+'.png'
            file=immutable(root,[*base,'comparisons',filename],data)
            row['comparison']=dict(path=file.relative_to(root).as_posix(),sha256=analysis.digest(data),derivative=True)
    doc=document(owner,role,stamp,current_meta,records,refs,source_states,missing,{**excluded,**duplicates},
                 sum(m['speaker']=='user' for m in all_messages))
    # The immutable document is the commit point. Incomplete attempts leave reusable media only.
    if stop():raise InterruptedError('已停止归档')
    data=packed(doc)
    file=immutable(root,[*base,'versions',analysis.digest(data)+'.json'],data)
    return combined([*stored,doc],refused),file

def document(owner,role,stamp,current,records,images,states,missing,excluded,candidates):
    return dict(schema=SCHEMA,owner=owner_key(owner),role=role,checked_at=datetime.now(timezone.utc).isoformat(),
                device=platform.node(),input_signature=stamp,current=current,records=records,images=images,
                sources=states,missing_sessions=missing,excluded=excluded,
                engine='local-pixels/1',limitation=analysis.LIMIT,
                vision_ai=dict(enabled=False,transmits_private_data=False),
                statistics=dict(effective=sum(r['check']['status']=='pixel-confirmed' for r in records),
                                unverified=sum(r['check']['status']!='pixel-confirmed' for r in records),
                                stored_images=len(images),candidate_messages=candidates),
                storage='Drive 写入已回读 · pCloud 服务器尚未核验')

def unread(owner,role,stamp,current,missing):
    """What is shown while no computer has read any of the role's sessions yet. Not stored."""
    return document(owner,role,stamp,current,[],{},[],missing,{},0)

def sync_index(cloud,root,path,doc,snapshot):
    owner=cloud.session['owner']
    project,folder=doc['role'].split('/');name=library.role_folder(folder)[0]
    pids={p['id'] for p in snapshot.get('projects',[]) if p['name']==project}
    people=[c['id'] for c in snapshot.get('characters',[]) if c['project_id'] in pids and library.role_folder(c['name'])[0]==name]
    data=path.read_bytes();relative=path.relative_to(root).as_posix()
    fields=dict(owner=owner,pc_file_id='drive:'+sha256(relative.encode()).hexdigest(),original_name='人工设计贡献.json',
                cloud_name=path.name,cloud_path='/'+drive.ROOT+'/'+relative,bytes=len(data),sha256=analysis.digest(data),
                mime='application/json',kind='创作记录',source='有效人工贡献归档',device=platform.node(),
                character_id=people[0] if len(people)==1 else None,
                note='索引登记与原件服务器核验独立',time_basis='原会话消息时间')
    require_ok(cloud.http.post(SUPABASE+'/rest/v1/aa_assets',params={'on_conflict':'owner,pc_file_id'},
               headers={**cloud.headers(),'Prefer':'resolution=ignore-duplicates,return=minimal'},json=fields))
    return True

def backup_original(root,owner,path,sid):
    """Explicit opt-in only. Complete source streaming never runs in the automatic monitor."""
    path=Path(path)
    if any(sources.linked(p) for p in (path,*path.parents)):raise ValueError('会话来源不能包含链接')
    before=path.stat()
    with path.open('rb') as source:
        if json.loads(source.readline(history.LINE_LIMIT))['payload'].get('id')!=sid:raise ValueError('会话 ID 不一致')
        source.seek(0);signature=file_digest(source,'sha256').hexdigest()
    if path.stat().st_size!=before.st_size or path.stat().st_mtime_ns!=before.st_mtime_ns:
        raise ValueError('会话正在写入，稍后重试完整备份')
    parts=[drive.CODEX,'完整会话',owner_key(owner),sid+'-'+signature+'.jsonl']
    target=drive.resolve(root,parts);target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():
        with target.open('rb') as stream:
            if file_digest(stream,'sha256').hexdigest()!=signature:raise ValueError('已有备份内容不同')
        return target
    fd,temp=tempfile.mkstemp(dir=target.parent,prefix='.aa-',suffix='.tmp')
    try:
        h=sha256()
        with os.fdopen(fd,'wb') as output,path.open('rb') as source:
            for chunk in iter(lambda:source.read(1024*1024),b''):
                h.update(chunk);output.write(chunk)
            output.flush();os.fsync(output.fileno())
        if h.hexdigest()!=signature or path.stat().st_mtime_ns!=before.st_mtime_ns:
            raise ValueError('备份过程中原件发生变化')
        try:os.rename(temp,target)
        except FileExistsError:pass
        with target.open('rb') as check:
            if file_digest(check,'sha256').hexdigest()!=signature:raise ValueError('完整备份回读失败')
        return target
    finally:Path(temp).unlink(missing_ok=True)

