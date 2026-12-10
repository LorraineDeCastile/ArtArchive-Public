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

def _index(root,owner):
    folder=drive.resolve(root,[drive.CODEX,'ArtArchive会话索引',owner_key(owner)],reading=True)
    chosen={};automatic={};refused=set()
    if not folder.is_dir():return chosen,automatic,refused
    for path in folder.glob('*.json'):
        if sources.linked(path):continue
        doc=read_json(path)
        if doc.get('owner')!=owner_key(owner) or sources.identifiers(doc.get('session',''))!=[doc['session']]:continue
        if doc.get('schema')==DISMISSED:refused.add((doc['session'],doc.get('role','')))
        elif doc.get('schema')==SCHEMA:(automatic if doc.get('auto') else chosen)[doc['session'],doc.get('role','')]=doc
    return chosen,automatic,refused

def links(root,owner):
    """The owner's own choices always count; automatic links count until they are taken back."""
    chosen,automatic,refused=_index(root,owner)
    return list({**{k:v for k,v in automatic.items() if k not in refused},**chosen}.values())

def dismissed(root,owner):
    return _index(root,owner)[2]

def archive_base(root,role,owner):
    if role not in drive.role_dirs(root):raise ValueError('角色目录不存在')
    parts=[drive.ROLES,*role.split('/')]
    parent=drive.resolve(root,parts,reading=True)
    choices=[p.name for p in parent.iterdir() if p.is_dir() and not sources.linked(p) and
             ('创作档案' in p.name or '创作记录' in p.name)]
    folder='2.创作档案' if not choices else choices[0] if len(choices)==1 else None
    if not folder:raise ValueError('本角色有多个创作档案目录，需要指定一次归档位置')
    return [*parts,folder,'人工设计贡献',owner_key(owner)]

def latest(root,role,owner):
    base=archive_base(root,role,owner)
    folder=drive.resolve(root,[*base,'versions'],reading=True)
    if not folder.is_dir():return None
    docs=[]
    for p in folder.glob('*.json'):
        if sources.linked(p):continue
        doc=read_json(p)
        if doc.get('schema')==SCHEMA and doc.get('role')==role:docs.append(doc)
    return max(docs,key=lambda d:d.get('checked_at',''),default=None)

def current_work(root,assets,role):
    project,folder=role.split('/')
    name=library.role_folder(folder)[0]
    same=[a for a in assets if (a.project,a.role)==(project,name) and a.path and a.stamp]
    cover=next(iter(library.role_covers(same)),None)
    if cover is None:return None,dict(reason='当前作品未索引',files=[])
    pairs,_=library.related_files(cover,same)
    candidates=[cover,*pairs]
    source=next((a for a in candidates if a.ext in ('.psd','.psb')),None)
    all_sources=[a for a in same if a.ext in ('.psd','.psb')]
    if source is None and len(all_sources)==1:source=all_sources[0]
    if source is None and all_sources:
        return None,dict(reason='多个源稿与展示封面缺少唯一对应，当前版本待确定',files=[])
    source=source or cover
    source_pairs,_=library.related_files(source,same)
    candidates=list({a.key:a for a in [source,*source_pairs]}.values())
    path=library.safe_file(root,source.path)
    before=path.stat()
    with path.open('rb') as f:sha=file_digest(f,'sha256').hexdigest()
    image,_=library.preview(source,root,None)
    if path.stat().st_mtime_ns!=before.st_mtime_ns or path.stat().st_size!=before.st_size:
        raise ValueError('当前作品正在变化，稍后自动重试')
    item=dict(image=image.convert('RGBA'),profile=analysis.digest(image.info.get('icc_profile',b'')),hash=sha)
    png_check=[]
    for png in (a for a in candidates if a.ext=='.png' and a is not source):
        paired_path=library.safe_file(root,png.path);before_png=paired_path.stat()
        paired,_=library.preview(png,root,None)
        consistent=(paired.size==image.size and analysis.pixels(paired.convert('RGBA'))==analysis.pixels(item['image']))
        with paired_path.open('rb') as stream:png_hash=file_digest(stream,'sha256').hexdigest()
        if paired_path.stat().st_mtime_ns!=before_png.st_mtime_ns:raise ValueError('PNG 核对时发生变化')
        png_check.append(dict(path=png.path,sha256=png_hash,full_canvas_pixels_match=consistent))
    return item,dict(path=source.path,sha256=sha,width=image.width,height=image.height,
                     png_check=png_check,basis='当前源稿全尺寸合成图' if source.ext in ('.psd','.psb') else '当前 PNG',
                     files=[dict(path=a.path,bytes=a.size,stamp=a.stamp) for a in candidates])

def save_image(root,base,item):
    # Reuse pCloud originals first, including images referenced by several edits.
    existing=drive.existing_file(root,len(item['data']),item['hash'])
    if existing:return dict(path=existing,sha256=item['hash'],original=True)
    with Image.open(BytesIO(item['data'])) as image:ext={'JPEG':'jpg','TIFF':'tif'}.get(image.format,image.format.lower())
    path=immutable(root,[*base,'media',item['hash']+'.'+ext],item['data'])
    return dict(path=path.relative_to(root).as_posix(),sha256=item['hash'],original=True)

def process(root,owner,role,source_rows,assets,catalog,store,stop=lambda:False):
    project,folder=role.split('/');person=(project,library.role_folder(folder)[0])
    base=archive_base(root,role,owner)
    current,current_meta=current_work(root,assets,role)
    all_messages=[];source_states=[];excluded={};missing=[]
    for sid,paths in source_rows.items():
        if not paths:missing.append(sid);continue
        for path in paths:
            key='contribution-source-'+sha256((owner+'|'+role+'|'+str(path)).encode()).hexdigest()
            cache=store.get(key,{})
            stat=Path(path).stat()
            if cache.get('size')==stat.st_size and cache.get('stamp')==stat.st_mtime_ns:
                data=cache
            else:
                data=sources.scan(path,sid,person,catalog,cache,stop)
                if stop():raise InterruptedError('已停止检查')
                store.set(key,data)
            all_messages.extend(data['messages'])
            source_states.append(dict(session=sid,source_name=Path(path).name,offset=data['offset'],tail=data['tail'],stamp=data['stamp']))
            for reason,count in data['excluded'].items():excluded[reason]=excluded.get(reason,0)+count
    stamp=analysis.digest(packed([source_states,current_meta,sorted(source_rows)]))
    prior=latest(root,role,owner)
    if prior and prior.get('input_signature')==stamp:
        return prior,drive.resolve(root,[*base,'versions',analysis.digest(packed(prior))+'.json'],reading=True)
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
    doc=dict(schema=SCHEMA,owner=owner_key(owner),role=role,checked_at=datetime.now(timezone.utc).isoformat(),
             device=platform.node(),input_signature=stamp,current=current_meta,records=records,images=refs,
             sources=source_states,missing_sessions=missing,excluded={**excluded,**duplicates},
             engine='local-pixels/1',limitation=analysis.LIMIT,
             vision_ai=dict(enabled=False,transmits_private_data=False),
             statistics=dict(effective=sum(r['check']['status']=='pixel-confirmed' for r in records),
                             unverified=sum(r['check']['status']!='pixel-confirmed' for r in records),
                             stored_images=len(refs),candidate_messages=sum(m['speaker']=='user' for m in all_messages)),
             storage='Drive 写入已回读 · pCloud 服务器尚未核验')
    # The immutable document is the commit point. Incomplete attempts leave reusable media only.
    if stop():raise InterruptedError('已停止归档')
    data=packed(doc)
    file=immutable(root,[*base,'versions',analysis.digest(data)+'.json'],data)
    return doc,file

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

