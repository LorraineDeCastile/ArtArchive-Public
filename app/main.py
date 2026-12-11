from __future__ import annotations
import os, json, secrets, re, uuid, hashlib
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from datetime import datetime, timezone
from typing import Annotated
import httpx
from fastapi import FastAPI, Depends, HTTPException, Request, Response, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .core import clean_name, hash_file, match_character, extract_codex, original_iso, KINDS, SOURCES, PREVIEWS, EXTENSIONS
from .services import Settings, DB, Cloud, pc_call, require_host, private_owned, authorize_url, ROOT_NAME, ROOT_PATH, INBOX_NAME

cfg=Settings.load()
app=FastAPI(title='ArtArchive',version='0.1.1',docs_url=None,redoc_url=None,openapi_url=None)
STATIC=Path(__file__).parent/'static'
COOKIE='aa_session'; STATE='aa_oauth_state'; REFRESH='aa_refresh'

def set_session(response,data):
    token=data.get('access_token'); refresh=data.get('refresh_token'); account=data.get('user',{})
    if account.get('email','').casefold()!=cfg.owner_email or not account.get('id'):
        err(403,'不是授权管理员')
    if not isinstance(token,str) or not isinstance(refresh,str): err(502,'登录服务返回不完整')
    response.set_cookie(COOKIE,cfg.encrypt(token),max_age=min(int(data.get('expires_in',3600)),3600),httponly=True,secure=cfg.secure,samesite='lax',path='/')
    response.set_cookie(REFRESH,cfg.encrypt(refresh),max_age=7*86400,httponly=True,secure=cfg.secure,samesite='strict',path='/api')
    return {'email':account['email']}

def err(status,msg): raise HTTPException(status,msg)

def need_config():
    if not cfg.configured(): err(503,'尚未配置 Supabase、管理员邮箱或服务端加密密钥')

@app.middleware('http')
async def protection(request:Request,call_next):
    if request.method in ('POST','PUT','PATCH','DELETE') and request.url.path.startswith('/api/'):
        if request.headers.get('origin')!=cfg.base:
            return JSONResponse({'detail':'请求来源未获授权'},403)
        if request.url.path=='/api/upload':
            try: n=int(request.headers.get('content-length','-1'))
            except ValueError: n=-1
            if n<0: return JSONResponse({'detail':'上传请求需要 Content-Length'},411)
            if n>(cfg.max_mib*1024*1024+256*1024): return JSONResponse({'detail':'文件超出当前上传限制'},413)
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' blob:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    if request.url.path.startswith('/api/'): response.headers['Cache-Control']='no-store'
    return response

@app.get('/health')
def health(): return {'ok':True,'configured':cfg.configured(),'version':'0.1.1'}

@app.get('/')
def index(): return FileResponse(STATIC/'index.html',media_type='text/html; charset=utf-8')

# Explicit MIME/charset: Windows registry associations can map .js to text/plain
# and cause browsers to refuse the module (or decode Chinese as a legacy encoding).
@app.get('/static/app.js')
def javascript(): return FileResponse(STATIC/'app.js',media_type='text/javascript; charset=utf-8')

@app.get('/static/style.css')
def stylesheet(): return FileResponse(STATIC/'style.css',media_type='text/css; charset=utf-8')

class Login(BaseModel):
    email:str=Field(max_length=254); password:str=Field(min_length=1,max_length=512)

@app.get('/api/config')
def config(): return {'configured':cfg.configured(),'pcloud_configured':bool(cfg.pc_id and cfg.pc_secret),'max_upload_mib':cfg.max_mib,'version':'0.1.1'}

@app.post('/api/login')
def login(payload:Login,response:Response):
    need_config()
    if payload.email.strip().casefold()!=cfg.owner_email: err(401,'邮箱或密码不正确')
    try:
        r=httpx.post(cfg.sb+'/auth/v1/token',params={'grant_type':'password'},headers={'apikey':cfg.anon},json={'email':payload.email.strip(),'password':payload.password},timeout=20)
        if not r.is_success: err(401,'邮箱或密码不正确')
        data=r.json(); token=data['access_token']; user=data['user']
    except (httpx.HTTPError,ValueError,KeyError): err(502,'登录服务暂时不可用')
    return set_session(response,data)

@app.post('/api/session/refresh')
def refresh_session(request:Request,response:Response):
    need_config()
    enc=request.cookies.get(REFRESH)
    if not enc: err(401,'请重新登录')
    refresh=cfg.decrypt(enc,ttl=7*86400)
    try:
        r=httpx.post(cfg.sb+'/auth/v1/token',params={'grant_type':'refresh_token'},headers={'apikey':cfg.anon},json={'refresh_token':refresh},timeout=20)
        if r.status_code in (400,401,403): err(401,'会话已过期，请重新登录')
        if not r.is_success: err(502,'登录续期暂时不可用')
        data=r.json()
    except (httpx.HTTPError,ValueError): err(502,'登录续期暂时不可用')
    return set_session(response,data)

@app.post('/api/logout')
def logout(request:Request,response:Response):
    token=None
    enc=request.cookies.get(COOKIE)
    if enc:
        try:
            token=cfg.decrypt(enc,ttl=3600)
        except HTTPException as e:
            if e.status_code!=401: raise
    if not token and request.cookies.get(REFRESH):
        try:
            refresh=cfg.decrypt(request.cookies[REFRESH],ttl=7*86400)
            r=httpx.post(cfg.sb+'/auth/v1/token',params={'grant_type':'refresh_token'},headers={'apikey':cfg.anon},json={'refresh_token':refresh},timeout=15)
            if r.is_success:
                data=r.json()
                if data.get('user',{}).get('email','').casefold()!=cfg.owner_email: err(403,'不是授权管理员')
                token=data.get('access_token')
                if not isinstance(token,str): err(502,'退出服务返回不完整')
            elif r.status_code not in (400,401,403): err(502,'退出服务暂时不可用，请重试')
        except (httpx.HTTPError,ValueError): err(502,'退出服务暂时不可用，请重试')
        except HTTPException as e:
            if e.status_code!=401: raise
    if token:
        try:
            r=httpx.post(cfg.sb+'/auth/v1/logout',params={'scope':'local'},headers={'apikey':cfg.anon,'Authorization':'Bearer '+token},timeout=15)
            if r.status_code not in (200,204,401,403): err(502,'退出服务暂时不可用，请重试')
        except httpx.HTTPError: err(502,'退出服务暂时不可用，请重试')
    response.delete_cookie(COOKIE,path='/'); response.delete_cookie(STATE,path='/'); response.delete_cookie(REFRESH,path='/api'); return {'ok':True}

def user(request:Request):
    need_config()
    authorization=request.headers.get('Authorization','')
    if authorization:
        scheme, _, token=authorization.partition(' ')
        if scheme.lower()!='bearer' or not token or len(token)>16384: err(401,'无效登录凭据')
    else:
        enc=request.cookies.get(COOKIE)
        if not enc: err(401,'请登录')
        token=cfg.decrypt(enc,ttl=3600)
    db=DB(cfg,token)
    try:
        r=httpx.get(cfg.sb+'/auth/v1/user',headers=db.headers,timeout=15)
        if r.status_code in (401,403): err(401,'会话已过期，请重新登录')
        if not r.is_success: err(502,'身份验证服务暂时不可用')
        u=r.json()
    except (httpx.HTTPError,ValueError): err(502,'身份验证服务暂时不可用')
    if u.get('email','').casefold()!=cfg.owner_email or not u.get('id'): err(403,'不是授权管理员')
    return {'id':u['id'],'email':u['email'],'db':db}

def own(u): return {'owner':u['id']}
def eq(value): return 'eq.'+str(value)
def get_row(u,table,id):
    rows=u['db'].rows(table,id=eq(id),owner=eq(u['id']),limit=1)
    if not rows: err(404,'记录不存在')
    return rows[0]
def connection(u):
    rows=u['db'].rows('aa_connections',owner=eq(u['id']),limit=1)
    return rows[0] if rows else None

def cloud(u):
    c=connection(u)
    if not c: err(409,'请先在设置中授权连接 pCloud')
    return Cloud(cfg,c)

def all_rows(u,table,**filters): return u['db'].all(table,owner=eq(u['id']),**filters)

@app.get('/api/state')
def state(u=Depends(user)):
    c=connection(u)
    return {'email':u['email'],'connected':bool(c),'region':('美国' if c and c['host']=='api.pcloud.com' else '欧洲' if c else None),
        'projects':all_rows(u,'aa_projects',order='created_at.asc'),
        'characters':all_rows(u,'aa_characters',order='created_at.asc'),
        'assets':all_rows(u,'aa_assets',order='created_at.desc,id.desc'),
        'max_upload_mib':cfg.max_mib,'kinds':KINDS,'sources':SOURCES}

@app.get('/api/status')
def status(u=Depends(user)):
    # Live, read-only checks; configuration presence alone is never "connected".
    for table in ('aa_projects','aa_characters','aa_assets','aa_events','aa_records','aa_oauth_states'):
        u['db'].rows(table,select='owner',owner=eq(u['id']),limit=1)
    c=connection(u)
    if c: Cloud(cfg,c).root_meta()          # the archive itself; the import folder is no longer part of it
    return {'database_verified':True,'archive_root':ROOT_PATH,'pcloud_scope_verified':bool(c),'version':'0.1.1'}

@app.post('/api/pcloud/start')
def pcloud_start(response:Response,u=Depends(user)):
    if not cfg.pc_id or not cfg.pc_secret: err(503,'服务器尚未配置 pCloud OAuth 应用')
    nonce=secrets.token_urlsafe(32)
    u['db'].insert('aa_oauth_states',{**own(u),'nonce_hash':hashlib.sha256(nonce.encode()).hexdigest()})
    response.set_cookie(STATE,cfg.encrypt(json.dumps({'nonce':nonce,'owner':u['id']})),max_age=600,httponly=True,secure=cfg.secure,samesite='lax',path='/')
    return {'url':authorize_url(cfg,nonce)}

@app.get('/api/pcloud/callback')
def pcloud_callback(request:Request,code:str='',state:str='',hostname:str='',locationid:int=0,u=Depends(user)):
    enc=request.cookies.get(STATE)
    if not enc or not code or not state: err(400,'授权取消或 OAuth state 不存在，请重新连接')
    try: data=json.loads(cfg.decrypt(enc,ttl=600))
    except (ValueError,TypeError): err(400,'无效授权状态')
    if data.get('owner')!=u['id'] or not secrets.compare_digest(data.get('nonce',''),state): err(403,'OAuth state 校验失败')
    claimed=u['db'].call('rpc/aa_claim_oauth_state','POST',data={'nonce':hashlib.sha256(state.encode()).hexdigest()})
    if claimed is not True: err(403,'OAuth 授权已使用或过期，请重新连接')
    host=require_host(hostname)
    if locationid != 1: err(400,'pCloud 授权未返回美国区，已停止连接')
    token_result=pc_call(host,None,'oauth2_token',{'client_id':cfg.pc_id,'client_secret':cfg.pc_secret,'code':code})
    token=token_result['access_token']; uid=str(token_result['uid'])
    existing=connection(u)
    if existing and (existing['pc_uid']!=uid or existing['host']!=host): err(409,'不允许更换已关联的 pCloud 账号，以免混淆原始档案')
    if existing:
        row={**existing,'token_cipher':cfg.encrypt(token)}
        Cloud(cfg,row).root_meta()
    else:
        root=pc_call(host,token,'stat',{'path':ROOT_PATH})['metadata']
        if not private_owned(root) or root.get('name')!=ROOT_NAME or not root.get('isfolder') or not str(root.get('parentfolderid','')).isdigit() or int(root['parentfolderid'])<=0: err(403,'ArtArchive 目录必须由你拥有且未共享')
        # An archive arranged into the six folders has no import folder: '0' names no folder, so web uploads are refused.
        try: inbox=pc_call(host,token,'stat',{'path':ROOT_PATH+'/'+INBOX_NAME})['metadata']
        except HTTPException: inbox=None
        if inbox is not None and (not private_owned(inbox) or not inbox.get('isfolder') or inbox.get('name')!=INBOX_NAME or str(inbox.get('parentfolderid'))!=str(root['folderid'])): err(403,'专用导入目录不安全')
        row={**own(u),'host':host,'pc_uid':uid,'token_cipher':cfg.encrypt(token),'root_id':str(root['folderid']),'inbox_id':str(inbox['folderid']) if inbox else '0'}
    u['db'].upsert('aa_connections',row,'owner')
    response=RedirectResponse('/?connected=1',303); response.delete_cookie(STATE,path='/'); return response

class Project(BaseModel): name:str=Field(min_length=1,max_length=120)
class Character(BaseModel):
    project_id:uuid.UUID; name:str=Field(min_length=1,max_length=100); code:str=Field(default='',max_length=40); aliases:list[str]=Field(default_factory=list,max_length=20)

@app.post('/api/projects')
def create_project(p:Project,u=Depends(user)):
    if not p.name.strip(): err(400,'项目名不能为空')
    return u['db'].insert('aa_projects',{**own(u),'name':p.name.strip()})[0]

@app.post('/api/characters')
def create_character(p:Character,u=Depends(user)):
    get_row(u,'aa_projects',p.project_id)
    if not p.name.strip(): err(400,'角色名不能为空')
    return u['db'].insert('aa_characters',{**own(u),'project_id':str(p.project_id),'name':p.name.strip(),'code':p.code.strip(),'aliases':list(dict.fromkeys(a.strip()[:80] for a in p.aliases if a.strip()))})[0]

class AssetUpdate(BaseModel):
    character_id:uuid.UUID|None=None; kind:str=Field(max_length=30); note:str=Field(default='',max_length=4000)

@app.patch('/api/assets/{asset_id}')
def update_asset(asset_id:uuid.UUID,p:AssetUpdate,u=Depends(user)):
    a=get_row(u,'aa_assets',asset_id)
    if p.character_id: get_row(u,'aa_characters',p.character_id)
    if p.kind not in KINDS: err(400,'不支持的分类')
    data={'character_id':str(p.character_id) if p.character_id else None,'kind':p.kind,'note':p.note}
    result=u['db'].patch('aa_assets',{'id':eq(asset_id),'owner':eq(u['id'])},data)[0]
    # Preserve change history rather than rewriting originals.
    event(u,result,'人工分类',{'before':{k:a.get(k) for k in data},'after':data},source='手动上传')
    return result

_MISSING=object()
def event(u,asset,typ,details,*,source=None,device=None,character_id=_MISSING,original_name=None,original_time=_MISSING,time_basis=None):
    return u['db'].insert('aa_events',{**own(u),'asset_id':asset['id'],'character_id':character_id if character_id is not _MISSING else asset.get('character_id'),'event_type':typ,'source':source or asset.get('source',''),'device':device if device is not None else asset.get('device',''),'original_name':original_name or asset.get('original_name',''),'original_time':original_time if original_time is not _MISSING else asset.get('original_time'),'time_basis':time_basis or asset.get('time_basis','未知'),'details':details})

def metadata_asset(u,m,**kwargs):
    name=m.get('name',''); fileid=str(m['fileid']); mime=PREVIEWS.get(PurePosixPath(name).suffix.lower(),'application/octet-stream')
    return {**own(u),'pc_file_id':fileid,'cloud_name':name,'cloud_path':m.get('path') or name,'pc_hash':str(m['hash']) if m.get('hash') is not None else None,'bytes':int(m['size']),'mime':mime,'cloud_modified':m.get('modified'),**kwargs}

@app.post('/api/upload')
def upload(file:Annotated[UploadFile,File()],character_id:Annotated[str,Form()]='',kind:Annotated[str,Form()]='未分类',source:Annotated[str,Form()]='手动上传',device:Annotated[str,Form()]='',original_time:Annotated[str,Form()]='',relative_path:Annotated[str,Form()]='',parse_codex:Annotated[bool,Form()]=False,u=Depends(user)):
    pc=cloud(u)
    try: name=clean_name(file.filename or ''); sha256,sha1,size=hash_file(file.file,cfg.max_mib*1024*1024)
    except ValueError as e: err(400,str(e))
    if size<=0: err(400,'空文件未导入')
    if kind not in KINDS or source not in SOURCES: err(400,'不支持的来源或分类')
    device=device[:120]; relative_path=relative_path[:1000]; ot=original_iso(original_time); basis='客户端文件修改时间（非创作时间）' if ot else '未知'
    if character_id:
        try: character_id=str(uuid.UUID(character_id)); get_row(u,'aa_characters',character_id)
        except ValueError: err(400,'角色编号无效')
    else: character_id=None
    rows=[]; report=None
    if parse_codex and source=='Codex' and name.lower().endswith('.jsonl'):
        rows,report=extract_codex(file.file)
    matches=0
    if not character_id:
        cs=all_rows(u,'aa_characters',order='id.asc')
        character_id,matches=match_character(name+' '+relative_path+' '+' '.join(x['body'][:1000] for x in rows[:100] if x['role']=='user'),cs)
    details={'sha256':sha256,'relative_path':relative_path,'match_count':matches,'codex_index':report,'verification':'SHA-256 本地计算；pCloud SHA-1 与大小核对'}
    dup=u['db'].rows('aa_assets',owner=eq(u['id']),sha256=eq(sha256),order='created_at.asc',limit=1)
    if dup:
        a=dup[0]; pc.verify_file(a)
        # A duplicate upload is still a separate source event. Do not silently change role association.
        event(u,a,'重复文件来源',details,source=source,device=device,character_id=character_id,original_name=name,original_time=ot,time_basis=basis)
        # Retry repairs missing batches after a previous partial database failure.
        if rows: save_records(u,a,rows)
        return {'asset':a,'duplicate':True,'codex_index':report,'message':'内容完全相同，新增来源记录；未覆盖或删除文件'}
    # Unique stored name protects prior versions, even during concurrent uploads.
    stored=uuid.uuid4().hex[:16]+'__'+name
    reused=False
    for candidate in pc.scoped_files():
        if int(candidate['size'])!=size:continue
        ref=str(candidate['fileid'])
        if pc.call('checksumfile',{'fileid':ref}).get('sha1')!=sha1:continue
        probe={'pc_file_id':ref,'pc_hash':str(candidate['hash']),'bytes':size}
        if pc.content_hashes(probe,cfg.max_mib*1024**2)[0]==sha256:
            m=candidate;reused=True;break
    if not reused:m=pc.upload(file.file,stored)
    verified=pc.call('checksumfile',{'fileid':str(m['fileid'])})
    if int(m['size'])!=size or verified.get('sha1','').lower()!=sha1:
        err(502,'云端文件已上传但完整性校验未通过；未登记为成功，请检查专用目录')
    data=metadata_asset(u,m,original_name=name,character_id=character_id,sha256=sha256,sha1=sha1,kind=kind,source=source,device=device,original_time=ot,time_basis=basis)
    if reused:
        found=u['db'].rows('aa_assets',owner=eq(u['id']),pc_file_id=eq(str(m['fileid'])),limit=1)
        if found:
            a=found[0]
            if a.get('sha256') and a['sha256']!=sha256:err(409,'云端原件已变化，保留旧索引')
            a=u['db'].patch('aa_assets',{'id':eq(a['id']),'owner':eq(u['id'])},{'sha256':sha256,'sha1':sha1})[0]
        else:a=u['db'].insert('aa_assets',data)[0]
    else:a=u['db'].insert('aa_assets',data)[0]
    event(u,a,'复用已有原件' if reused else '已导入',details)
    if rows: save_records(u,a,rows)
    return {'asset':a,'duplicate':reused,'codex_index':report,'message':'已复用并校验云端原件' if reused else '已上传并校验'}

class CheckItem(BaseModel):
    id: uuid.UUID
    sha256: str = Field(default='', pattern=r'^([0-9a-f]{64})?$')
    sha1: str = Field(default='', pattern=r'^([0-9a-f]{40})?$')

@app.get('/api/backup/readiness')
def backup_readiness(u=Depends(user)):
    return {'connected':bool(connection(u)), 'protocol':1}

@app.post('/api/backup/check')
def backup_check(items:Annotated[list[CheckItem],Field(min_length=1,max_length=8)],u=Depends(user)):
    from . import backup_check as verifier, backup_state as state
    pc=cloud(u)
    folders={};results=[]
    for item in items:
        a=get_row(u,'aa_assets',item.id)
        try:
            outcome=verifier.check(pc,a,folders,item.sha256,item.sha1)
        except HTTPException as exc:
            if exc.status_code==413:outcome='需挂载 Drive 以核对大文件'
            elif exc.status_code in (403,409):outcome='目录或版本已变化 · 需要检查'
            elif exc.status_code in (502,503,504):
                results.append({'id':a['id'],'result':'网络中断 · 稍后自动重试','retry':True})
                continue
            else:raise
        details={'result':outcome,'sha256':a.get('sha256'),'path':a.get('cloud_path'),'bytes':a.get('bytes')}
        previous=u['db'].rows('aa_events',owner=eq(u['id']),asset_id=eq(a['id']),event_type=eq(state.EVENT),
                              order='created_at.desc',limit=1)
        now=datetime.now(timezone.utc)
        if not previous or previous[0].get('details')!=details or previous[0]['created_at'][:10]!=now.date().isoformat():
            event(u,a,state.EVENT,details,source='pCloud API',time_basis='服务器核对时间')
        results.append({'id':a['id'],'result':outcome})
    return {'items':results}

def save_records(u,a,rows):
    for i in range(0,len(rows),100):
        u['db'].insert_ignore('aa_records',[{**own(u),'asset_id':a['id'],**x} for x in rows[i:i+100]],'owner,asset_id,line_no,role')

@app.post('/api/scan')
def scan(u=Depends(user)):
    pc=cloud(u); existing={a['pc_file_id']:a for a in all_rows(u,'aa_assets',order='id.asc')}; cs=all_rows(u,'aa_characters',order='id.asc')
    drive_paths={a['cloud_path']:a for key,a in existing.items() if key.startswith('drive:')}
    count=0; skipped=0; changed=0; review=0; remaining=0; seen=0
    # Bound writes per request; subsequent scans are incremental. No unsafe whole-account scan.
    for m in pc.scoped_files():
        seen+=1
        if seen>50000: err(409,'扫描达到50000文件保护上限；已写入的索引保留')
        try: clean_name(m.get('name',''))
        except ValueError: skipped+=1; continue
        old=existing.get(str(m['fileid']))
        if m.get('path') in drive_paths:
            if int(m['size'])!=int(drive_paths[m['path']]['bytes']): changed+=1
            continue
        if old:
            if str(m.get('hash'))!=str(old.get('pc_hash')) or int(m['size'])!=int(old['bytes']): changed+=1
            continue
        if count>=30: remaining+=1; continue
        name=m['name']; original=re.sub(r'^[0-9a-f]{16}__','',name)
        cid,n=match_character(original+' '+m.get('path',''),cs)
        if not cid: review+=1
        a=u['db'].insert('aa_assets',metadata_asset(u,m,original_name=original,character_id=cid,source='pCloud扫描',kind='未分类',time_basis='未知（云端扫描未验证创作时间）'))[0]
        event(u,a,'云端索引',{'match_count':n,'verification':'仅索引 pCloud 元数据，未计算内容 SHA-256'})
        count+=1
    return {'new':count,'skipped':skipped,'changed':changed,'review':review,'existing':seen-skipped-count-remaining,'remaining':remaining,'message':'本次扫描完成；未移动、覆盖或删除任何文件'+(f'；剩余 {remaining} 个，继续扫描即可。' if remaining else '')}

@app.get('/api/assets/{asset_id}/detail')
def asset_detail(asset_id:uuid.UUID,u=Depends(user)):
    a=get_row(u,'aa_assets',asset_id)
    return {'asset':a,'events':all_rows(u,'aa_events',asset_id=eq(asset_id),order='created_at.asc,id.asc'),'records':all_rows(u,'aa_records',asset_id=eq(asset_id),order='line_no.asc')}

@app.post('/api/assets/{asset_id}/verify')
def verify_asset(asset_id:uuid.UUID,u=Depends(user)):
    a=get_row(u,'aa_assets',asset_id)
    sha256,sha1=cloud(u).content_hashes(a,cfg.max_verify_mib*1024*1024)
    if a.get('sha256') and a['sha256']!=sha256: err(409,'内容校验与原始索引不一致，已保留原始记录')
    result=u['db'].patch('aa_assets',{'id':eq(asset_id),'owner':eq(u['id'])},{'sha256':sha256,'sha1':sha1})[0]
    duplicates=u['db'].rows('aa_assets',owner=eq(u['id']),sha256=eq(sha256),order='created_at.asc',limit=100)
    event(u,result,'内容校验',{'sha256':sha256,'sha1':sha1,'verification':'服务端流式计算；下载前后核对目录与云端版本','duplicate_ids':[r['id'] for r in duplicates if r['id']!=a['id']]})
    return {'asset':result,'duplicates':[{'id':r['id'],'original_name':r['original_name']} for r in duplicates if r['id']!=a['id']],'message':'已完成内容校验；所有原档均保留'}

@app.get('/api/assets/{asset_id}/file')
def asset_file(asset_id:uuid.UUID,preview:bool=False,u=Depends(user)):
    a=get_row(u,'aa_assets',asset_id)
    ext=PurePosixPath(a['original_name']).suffix.lower()
    if preview and ext not in PREVIEWS: err(415,'此文件类型仅支持下载')
    pc=cloud(u); url=pc.download_link(a)
    client=httpx.Client(timeout=httpx.Timeout(120,connect=15),follow_redirects=False)
    try:
        resp=client.send(client.build_request('GET',url),stream=True)
        if resp.status_code!=200: resp.close(); client.close(); err(502,'pCloud 文件下载失败')
    except httpx.HTTPError: client.close(); err(502,'pCloud 文件传输失败')
    def chunks():
        try: yield from resp.iter_bytes(128*1024)
        finally: resp.close(); client.close()
    dispo='inline' if preview else 'attachment'
    return StreamingResponse(chunks(),media_type=PREVIEWS[ext] if preview else 'application/octet-stream',headers={'Content-Disposition':dispo+"; filename*=UTF-8''"+quote(a['original_name'],safe=''),'Cache-Control':'no-store'})

@app.get('/api/manifest')
def manifest(u=Depends(user)):
    # Never include auth credentials or encrypted OAuth token. This is a metadata export, not file backup.
    data={'exported_at':datetime.now(timezone.utc).isoformat(),'note':'索引及来源记录导出；不包含原始文件或凭据','projects':all_rows(u,'aa_projects',order='id.asc'),'characters':all_rows(u,'aa_characters',order='id.asc'),'assets':all_rows(u,'aa_assets',order='id.asc'),'events':all_rows(u,'aa_events',order='id.asc'),'records':all_rows(u,'aa_records',order='id.asc')}
    return Response(json.dumps(data,ensure_ascii=False,indent=2),media_type='application/json',headers={'Content-Disposition':'attachment; filename="artarchive-manifest.json"'})

@app.get('/api/timeline')
def role_timeline(character_id:uuid.UUID|None=None,u=Depends(user)):
    if character_id: get_row(u,'aa_characters',character_id)
    filters={'character_id':eq(character_id)} if character_id else {}
    assets=all_rows(u,'aa_assets',order='id.asc',**filters)
    assetmap={a['id']:a for a in assets}
    # The source text and timestamp are retained; no generated reconstruction.
    items=[{'type':'file','asset_id':a['id'],'name':a['original_name'],'character_id':a.get('character_id'),'source':a['source'],'device':a.get('device',''),'kind':a['kind'],'time':a.get('original_time') or a.get('created_at'),'basis':a.get('time_basis') if a.get('original_time') else '归档时间（非创作时间）','body':None} for a in assets]
    # Per-role filter avoids loading unrelated private messages; chunk query IDs.
    ids=list(assetmap); seen_messages={}
    for start in range(0,len(ids),50):
        batch=ids[start:start+50]
        rows=all_rows(u,'aa_records',asset_id='in.('+','.join(batch)+')',order='id.asc')
        for r in rows:
            a=assetmap.get(r['asset_id'])
            if not a:continue
            provenance={'asset_id':a['id'],'line_no':r['line_no'],'device':a.get('device','')}
            key=(r.get('session_key'),r.get('record_key'),a.get('character_id'))
            if all(key[:2]) and key in seen_messages:
                seen_messages[key]['provenance'].append(provenance); continue
            item={'type':'message','asset_id':a['id'],'name':a['original_name'],'character_id':a.get('character_id'),'source':'Codex','device':a.get('device',''),'kind':r['role'],'time':r.get('source_time'),'basis':'原始会话消息时间' if r.get('source_time') else '原始消息时间未知','body':r['body'],'line_no':r['line_no'],'session_key':r.get('session_key'),'record_key':r.get('record_key'),'attachments':r.get('attachments',[]),'provenance':[provenance]}
            if all(key[:2]): seen_messages[key]=item
            items.append(item)
        if len(items)>50000:err(409,'时间线超过当前版本的50000条保护上限，请选择单个角色')
    items.sort(key=lambda x:(not bool(x.get('time')),x.get('time') or '',x['asset_id'],x.get('line_no',0)))
    return {'items':items}

@app.get('/api/importers')
def importers(u=Depends(user)):
    return {'codex':{'status':'available','format':'jsonl','reads_local_paths':False},'chatgpt':{'status':'reserved','message':'等待用户选定导出样本后实现，不会自动读取历史'}}

@app.get('/api/desktop/bootstrap')
def desktop_bootstrap():
    # Release builds bundle this public configuration to avoid a Render cold start.
    if not cfg.anon.startswith('sb_publishable_') or not cfg.sb.endswith('.supabase.co'):
        err(503,'尚未配置可发布的 Supabase 公钥')
    return {'url':cfg.sb,'publishable_key':cfg.anon}

@app.get('/api/desktop/update/{filename}')
def desktop_update(filename:str,u=Depends(user)):
    if filename not in ('manifest.json','ArtArchive-Setup.exe'): err(404,'文件不存在')
    path=STATIC.parents[1]/'desktop'/'distribution'/filename
    if not path.is_file(): err(404,'尚未发布此更新')
    return FileResponse(path,media_type='application/json' if filename.endswith('.json') else 'application/octet-stream')
