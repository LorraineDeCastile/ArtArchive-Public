"""Register existing Drive files in Supabase without uploading or rewriting originals."""
from hashlib import file_digest,sha256
from pathlib import Path
import mimetypes
from desktop import drive, library
from desktop.cloud import SUPABASE,require_ok

def changed_export(asset):
    return bool(getattr(asset,'generated_src',None) and asset.remote and asset.digest and asset.digest!=asset.remote.get('sha256'))


def register(cloud,root,assets,snapshot):
    people={(p['id'],library.role_folder(c['name'])[0]):c['id'] for p in snapshot.get('projects',[]) for c in snapshot.get('characters',[]) if c['project_id']==p['id']}
    projects={p['name']:p['id'] for p in snapshot.get('projects',[])}
    count=0
    start_owner=cloud.session['owner']
    for a in assets:
        if cloud.session.get('owner')!=start_owner:raise ValueError('登录状态已改变')
        if not a.stamp or (a.remote and not changed_export(a)):continue
        path=library.safe_file(root,a.path)
        def signature():
            s=path.stat();return s.st_size,s.st_mtime_ns
        if signature()!=(a.size,a.stamp):raise ValueError('挂载文件已变化，请重新扫描')
        with path.open('rb') as f:digest=file_digest(f,'sha256').hexdigest()
        if signature()!=(a.size,a.stamp):raise ValueError('读取期间原件有变化')
        ref='drive:'+sha256(a.path.encode()).hexdigest()
        owner=cloud.session['owner']
        fields=dict(owner=owner,pc_file_id=ref,original_name=a.name,cloud_name=path.name,
                    cloud_path='/'+drive.ROOT+'/'+a.path,bytes=a.size,sha256=digest,
                    character_id=people.get((projects.get(a.project),a.role)),kind=a.kind,
                    mime=mimetypes.guess_type(a.name)[0] or 'application/octet-stream',
                    source='已有 pCloud Drive 原件',time_basis='文件时间',original_time=a.date or None)
        url=SUPABASE+'/rest/v1/aa_assets'
        if a.remote:
            if digest!=a.digest:raise ValueError('PNG 自索引后已变化')
            filters=dict(owner='eq.'+owner,id='eq.'+a.remote['id'],pc_file_id='eq.'+ref,
                         sha256='eq.'+str(a.remote.get('sha256') or ''))
            saved=require_ok(cloud.http.patch(url,params=filters,
                headers={**cloud.headers(),'Prefer':'return=representation'},json=dict(bytes=a.size,sha256=digest))).json()
            if len(saved)!=1:raise ValueError('索引已变化，稍后重新同步')
            count+=1
            continue
        require_ok(cloud.http.post(url,params={'on_conflict':'owner,pc_file_id'},
            headers={**cloud.headers(),'Prefer':'resolution=ignore-duplicates,return=minimal'},json=fields))
        saved=require_ok(cloud.http.get(url,params=dict(owner='eq.'+owner,pc_file_id='eq.'+ref,select='cloud_path,sha256,bytes'),
                                       headers=cloud.headers())).json()
        if len(saved)!=1 or any(saved[0].get(k)!=fields[k] for k in ('cloud_path','bytes','sha256')):
            raise ValueError('已有索引与原件不一致，请人工确认')
        count+=1
    return count
