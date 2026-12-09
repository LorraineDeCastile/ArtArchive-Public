import os
from pathlib import Path
import httpx
from desktop.cloud import SUPABASE, CloudError
from . import archive, catalog, original
from .index import Index, path_fields, migrate_existing

def table(idx,name,columns,**filters):
    params={'owner':'eq.'+idx.owner,'select':columns,'order':'id.asc','limit':500,**filters}
    while True:
        rows=idx.call('GET',name,params)
        yield from rows
        if len(rows)<500: return
        params['id']='gt.'+rows[-1]['id']

def import_folder(cloud,link):
    idx=Index(cloud,SUPABASE)
    cache_key='google-psd-revisions-'+idx.owner
    cache=cloud.store.get(cache_key,{})
    incoming,issues=catalog.inventory(link,cache)
    rows=archive.plan(incoming)
    project=idx.find('projects','id,name',name=archive.SERIES)
    if not project: raise ValueError('当前账号缺少水浒传108将项目')
    people=list(table(idx,'characters','id,name,code',project_id='eq.'+project['id']))
    prefix=path_fields(archive.series_dir())['cloud_path']+'/'
    assets={a['cloud_path']:a for a in table(idx,'assets','id,cloud_path,pc_file_id,sha256,bytes,character_id',cloud_path='like.'+prefix+'*') if a['cloud_path'].startswith(prefix)}
    directory=cloud.store.root/'google-drive-psd'/idx.owner
    stage=cloud.store.workspace/'google-drive-psd'/idx.owner/'downloads'
    stage.mkdir(parents=True,exist_ok=True)
    result=[dict(file=name,status='待确认',reason=reason) for name,reason in issues]
    # Keep the original role directory for recovery if the index write is interrupted.
    journal=cloud.store.get('google-psd-moves-'+idx.owner,{})
    archive.write_json(directory/'mapping.json',[{k:v for k,v in r.items() if k!='key'} for r in rows])
    for r in rows:
        try:
            if r['review']: raise ValueError(r['review'])
            role=[c for c in people if archive.namekey(c['name'])==archive.namekey(r['name'])]
            if len(role)>1 or any(c not in role and c.get('code')==r['number'] for c in people):
                raise ValueError('数据库角色姓名或编号冲突')
            # Quick path still verifies the local bytes and the role's current database link.
            path=archive.same_local(r) if r['sha256'] else None
            entry=assets.get(path_fields(path)['cloud_path']) if path else None
            if (path and role and role[0]['code']==r['number']
                    and role[0]['name']==r['name'] and entry and entry['character_id']==role[0]['id']
                    and entry['sha256']==r['sha256'] and entry['bytes']==r['size']
                    and entry['pc_file_id']==path_fields(path)['pc_file_id'] and r['id'] not in journal):
                result.append(dict(file=r['file'],status='已跳过',path=str(path)))
                continue
            if not path:
                r['sha256']=original.download(r,stage)
                if not os.environ.get('GOOGLE_DRIVE_ACCESS_TOKEN') and catalog.revision(r)!=(r['revision'],r['size']):
                    raise ValueError('下载期间云端版本发生变化，请重新扫描')
            old=journal.get(r['id']) if r['matched_folder']==r['folder'] else None
            saved=archive.commit(r,stage)
            if not saved.get('path'): raise ValueError(saved.get('reason') or saved['status'])
            path=Path(saved['path'])
            person={'name':r['name'],'code':r['number']}
            char=idx.change('characters',role[0],person) if role else idx.create('characters',{**person,'project_id':project['id']})
            if role: role[0].update(person)
            else: people.append(char)
            migrate_existing(idx,project,old,r)
            pf=path_fields(path)
            existing=idx.find('assets','id,cloud_path,pc_file_id,character_id,sha256,bytes',pc_file_id=pf['pc_file_id'])
            fields=dict(pf,sha256=r['sha256'],bytes=r['size'],character_id=char['id'])
            if existing:
                if existing['sha256']!=r['sha256']: raise ValueError('数据库文件摘要冲突')
                idx.change('assets',existing,fields)
            else:
                idx.create('assets',dict(fields,original_name=r['file'],cloud_name=path.name,kind='源文件',
                           source='Google Drive',mime='image/vnd.adobe.photoshop',time_basis='未知'))
            checked=idx.find('assets','id,cloud_path,pc_file_id,character_id,sha256,bytes',pc_file_id=pf['pc_file_id'])
            if not checked or any(checked[k]!=v for k,v in fields.items()): raise ValueError('数据库索引待回读')
            assets[pf['cloud_path']]=checked
            cache[r['id']]={k:r[k] for k in ('revision','sha256','size')}
            cloud.store.set(cache_key,cache)
            if journal.pop(r['id'],None): cloud.store.set('google-psd-moves-'+idx.owner,journal)
            (stage/(r['sha256']+'.psd')).unlink(missing_ok=True)
            result.append(dict(file=r['file'],path=str(path),status='已导入' if saved['status']=='成功归档' else '已核对'))
        except (OSError,ValueError,RuntimeError,CloudError,httpx.RequestError) as exc:
            result.append(dict(file=r['file'],status='待确认',reason=str(exc)[:180]))
    archive.write_json(directory/'result.json',result)
    return result
