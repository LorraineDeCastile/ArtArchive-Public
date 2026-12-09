"""Create retry-safe Supabase indexes for files on the mounted archive."""
from hashlib import sha256
from io import BytesIO
import mimetypes
import platform
import uuid
from app.core import extract_codex
from desktop import drive

def save(cloud,root,name,data,fields,digest):
    from desktop.cloud import SUPABASE, require_ok, CloudError
    owner=cloud.session['owner']
    headers=cloud.headers()
    url=SUPABASE+'/rest/v1/aa_'
    def insert(table,rows,conflict):
        require_ok(cloud.http.post(url+table,params={'on_conflict':conflict},
                    headers={**headers,'Prefer':'resolution=ignore-duplicates,return=minimal'},json=rows))
    snapshot=cloud.store.get('snapshot',{}) or {}
    role=fields.get('drive_role','')
    character=fields.get('character_id') or None
    characters=snapshot.get('characters',[])
    projects={p['id']:p['name'] for p in snapshot.get('projects',[])}
    def folder(char):
        return projects.get(char['project_id'],'')+'/'+char['name']
    if role:
        if role not in drive.role_dirs(root):
            raise ValueError('指定角色目录不存在')
        series,name_of_role=role.split('/')
        def lookup(table,filters):
            values=require_ok(cloud.http.get(url+table,params={'select':'id','owner':'eq.'+owner,**filters},headers=headers)).json()
            if len(values)>1:
                raise ValueError('云端存在重名项目，请先确认分类')
            return values[0]['id'] if values else None
        project=lookup('projects',{'name':'eq.'+series})
        if not project:
            project=str(uuid.uuid5(uuid.NAMESPACE_URL,owner+'/project/'+series))
            insert('projects',dict(id=project,owner=owner,name=series),'id')
        filters={'project_id':'eq.'+project,'name':'eq.'+name_of_role}
        character=lookup('characters',filters)
        if not character:
            insert('characters',dict(owner=owner,project_id=project,name=name_of_role),'owner,project_id,name')
            character=lookup('characters',filters)
            if not character:
                raise CloudError('未能确认角色索引')
    elif character:
        choice=next((folder(c) for c in characters if c['id']==character),'')
        if choice in drive.role_dirs(root):
            role=choice
    relative,duplicate=drive.write(root,name,data,digest,role)
    ref='drive:'+sha256(relative.encode()).hexdigest()
    existing=None
    if duplicate:
        prior=require_ok(cloud.http.get(url+'assets',params={'select':'*','owner':'eq.'+owner,
            'cloud_path':'eq./'+drive.ROOT+'/'+relative},headers=headers)).json()
        existing=next((row for row in prior if row.get('bytes')==len(data) and row.get('sha256')==digest),None)
        if existing:ref=existing['pc_file_id']
        elif prior:raise CloudError('已有同路径索引，与本次内容指纹不一致')
    stored_role=character
    if duplicate and not existing:
        parts=relative.split('/')
        if len(parts)>=4 and parts[0]==drive.ROLES:
            from desktop.library import role_folder
            series,person=parts[1],role_folder(parts[2])[0]
            if role!='/'.join(parts[1:3]):
                stored_role=next((c['id'] for c in characters if projects.get(c['project_id'])==series
                                  and role_folder(c['name'])[0]==person),None)
        elif role:stored_role=None
    info=dict(owner=owner,character_id=stored_role,original_name=(relative.split('/')[-1] if duplicate and not relative.split('/')[-1].startswith(digest) else name),cloud_name=relative.split('/')[-1],
              cloud_path='/'+drive.ROOT+'/'+relative,pc_file_id=ref,bytes=len(data),sha256=digest,
              mime=mimetypes.guess_type(name)[0] or 'application/octet-stream',
              kind=fields.get('kind') or '未分类',source=fields.get('source') or '桌面导入',device=platform.node()[:120],
              original_time=fields.get('original_time') or None,time_basis='文件时间' if fields.get('original_time') else '未知',
              note='Drive 已写入，云端同步待确认'+(' · '+role if role else ''))
    try:
        if not existing:insert('assets',info,'owner,pc_file_id')
        rows=require_ok(cloud.http.get(url+'assets',params={'select':'*','owner':'eq.'+owner,'pc_file_id':'eq.'+ref},headers=headers)).json()
        if len(rows)!=1 or any(rows[0][k]!=info[k] for k in ('sha256','cloud_path','bytes')):
            raise CloudError('索引与档案不一致')
        asset=rows[0]
        event_id=str(uuid.uuid5(uuid.NAMESPACE_URL,owner+ref+name+(character or '')))
        insert('events',dict(id=event_id,owner=owner,asset_id=asset['id'],character_id=character,
               event_type='Drive 已写入 · 云端待确认',source=info['source'],device=info['device'],
               original_name=name,original_time=info['original_time'],details={'role_folder':role}), 'id')
        if fields.get('parse_codex')=='true' and name.lower().endswith('.jsonl'):
            from desktop.history import Catalog
            from desktop.curation import decide,request_text
            records,_=extract_codex(BytesIO(data))
            catalog=Catalog(snapshot)
            approved=[];previous='';active=False
            for r in records:
                body=request_text(r['body']) if r['role']=='user' else r['body']
                verdict,role_id,_=decide(catalog,r['role'],body,[],None,previous,active)
                if r['role']=='user':previous,active=role_id,verdict=='有效'
                if verdict=='有效':approved.append({**r,'body':body})
            records=approved
            for i in range(0,len(records),100):
                insert('records',[dict(r,owner=owner,asset_id=asset['id']) for r in records[i:i+100]],'owner,asset_id,line_no,role')
    except Exception as exc:
        raise CloudError('Drive 文件已写入并回读，Supabase 索引尚未完整确认，可用同一原件重试。') from exc
    return dict(asset=asset,duplicate=duplicate,pending_sync=True)
