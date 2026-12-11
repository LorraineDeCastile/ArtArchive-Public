"""Security and cross-window regressions. All accounts/files are synthetic."""
import copy
import hashlib
import json
from io import BytesIO
import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import main
from app.core import extract_codex
from app.services import Settings
from test_core import sample_cloud, tree
from test_api import harness, create_role

def rollout(session='window-a',extra=False):
    message={'timestamp':'2026-12-08T01:00:00Z','type':'event_msg','payload':{'type':'user_message','message':'林冲修改构图'}}
    rows=[{'type':'session_meta','payload':{'id':session}},message]
    if extra: rows.append({'timestamp':'2026-12-08T01:01:00Z','type':'event_msg','payload':{'type':'agent_message','message':'调整光影'}})
    return b'\n'.join(json.dumps(row,ensure_ascii=False).encode() for row in rows)

def test_stable_keys_for_growing_session_and_isolated_windows():
    a,_=extract_codex(BytesIO(rollout()))
    b,_=extract_codex(BytesIO(rollout(extra=True)))
    c,_=extract_codex(BytesIO(rollout('window-b')))
    assert (a[0]['session_key'],a[0]['record_key'])==(b[0]['session_key'],b[0]['record_key'])
    assert a[0]['session_key']!=c[0]['session_key']

def test_dual_events_preserve_real_repeats_and_references():
    msg={'timestamp':'2026-12-08T00:00:00Z','type':'event_msg','payload':{'type':'user_message','message':'修改','local_images':['C:/fake/a.png']}}
    response={'timestamp':msg['timestamp'],'type':'response_item','payload':{'type':'message','role':'user','content':[{'type':'input_text','text':'修改'}]}}
    content=b'\n'.join(json.dumps(row).encode() for row in [msg,response,msg])
    rows,report=extract_codex(BytesIO(content))
    assert len(rows)==2 and report['duplicates']==1
    assert rows[0]['attachments']==[{'kind':'local','reference':'C:/fake/a.png','available':False}]

def test_shared_subfolder_never_read():
    pc=sample_cloud(); root=tree(); root['contents'][0]['isshared']=True; calls=[]
    def call(method,params,**kw):
        calls.append(params); return {'metadata':root}
    pc.call=call
    assert list(pc.scoped_files())==[]
    assert calls==[{'path':'/ArtArchiveData/ArtArchive','noshares':1}]
    with pytest.raises(HTTPException): pc.root_meta(recursive=True)

def test_directory_switched_before_read_fails_closed():
    pc=sample_cloud(); child=tree()['contents'][0]; child['parentfolderid']=42
    pc.call=lambda method,params,**kw:{'metadata':tree() if params['path']=='/ArtArchiveData/ArtArchive' else child}
    with pytest.raises(HTTPException) as e: list(pc.scoped_files())
    assert e.value.status_code==403

def test_cross_file_timeline_dedup_and_multiple_windows(harness):
    c,db,pc,h,u=harness; role=create_role(c,h)
    for name,body in [('first.jsonl',rollout()),('growing.jsonl',rollout(extra=True)),('another.jsonl',rollout('window-b'))]:
        r=c.post('/api/upload',files={'file':(name,body)},data={'source':'Codex','parse_codex':'true'},headers=h)
        assert r.status_code==200,r.text
    messages=[r for r in c.get('/api/timeline?character_id='+role).json()['items'] if r['type']=='message']
    assert len(messages)==3
    assert sorted(len(r['provenance']) for r in messages)==[1,1,2]

def configured(monkeypatch):
    settings=Settings('http://testserver','https://supabase.example','anon','owner@example.test',Fernet.generate_key().decode(),'id','secret',False,128)
    monkeypatch.setattr(main,'cfg',settings)
    return settings

def test_login_cookie_refresh_owner_and_logout(monkeypatch):
    settings=configured(monkeypatch); calls=[]
    def auth(url,**kw):
        calls.append((url,kw))
        if url.endswith('/logout'): return httpx.Response(204)
        return httpx.Response(200,json={'access_token':'access','refresh_token':'refresh','expires_in':3600,'user':{'id':'test-owner','email':settings.owner_email}})
    monkeypatch.setattr(main.httpx,'post',auth)
    c=TestClient(main.app);h={'Origin':settings.base}
    assert c.post('/api/login',json={'email':'stranger@example.test','password':'x'},headers=h).status_code==401
    r=c.post('/api/login',json={'email':settings.owner_email,'password':'synthetic'},headers=h)
    assert r.status_code==200 and 'access' not in r.text and 'refresh' not in r.text
    assert all('HttpOnly' in v for v in r.headers.get_list('set-cookie'))
    assert settings.decrypt(c.cookies.get(main.REFRESH))=='refresh'
    assert c.post('/api/session/refresh',json={},headers=h).status_code==200
    assert calls[-1][1]['params']=={'grant_type':'refresh_token'}
    assert c.post('/api/session/refresh',json={}).status_code==403
    assert c.post('/api/logout',json={},headers=h).status_code==200
    assert c.cookies.get(main.COOKIE) is None and c.cookies.get(main.REFRESH) is None
    assert calls[-1][0].endswith('/logout')

def test_refresh_rejects_wrong_owner(monkeypatch):
    settings=configured(monkeypatch)
    monkeypatch.setattr(main.httpx,'post',lambda *a,**kw:httpx.Response(200,json={'access_token':'x','refresh_token':'y','user':{'email':'stranger@example.test','id':'other'}}))
    c=TestClient(main.app); c.cookies.set(main.REFRESH,settings.encrypt('fake'),path='/api')
    assert c.post('/api/session/refresh',json={},headers={'Origin':settings.base}).status_code==403

@pytest.mark.parametrize('inbox',[True,False])        # False: an archive arranged into the six folders has no import folder
def test_oauth_success_replay_and_account_scope(harness,monkeypatch,inbox):
    c,db,pc,h,u=harness; settings=configured(monkeypatch); h={'Origin':settings.base}; calls=[]; claimed=set()
    def claim(table,method,data):
        assert table=='rpc/aa_claim_oauth_state' and method=='POST'
        if data['nonce'] in claimed: return False
        assert any(row['nonce_hash']==data['nonce'] and row['owner']==u['id'] for row in db.tables['aa_oauth_states'])
        claimed.add(data['nonce']);return True
    db.call=claim
    db.upsert=lambda table,row,on:db.insert(table,row)
    def pcloud(host,token,method,params):
        calls.append((host,method,params))
        if method=='oauth2_token': return {'access_token':'synthetic-secret','uid':123}
        if method=='stat':
            assert params['path'] in ('/ArtArchiveData/ArtArchive','/ArtArchiveData/ArtArchive/00_待处理导入资料')
            name=params['path'].split('/')[-1]
            root=name=='ArtArchive'
            if not root and not inbox: raise HTTPException(502,'pCloud 请求失败（错误码 2005）')
            return {'metadata':{'folderid':100 if root else 200,'parentfolderid':42 if root else 100,'name':name,'isfolder':True,'ismine':True,'isshared':False}}
        raise AssertionError('Unexpected cloud access')
    monkeypatch.setattr(main,'pc_call',pcloud)
    r=c.post('/api/pcloud/start',json={},headers=h)
    assert r.status_code==200
    from urllib.parse import urlsplit,parse_qs
    nonce=parse_qs(urlsplit(r.json()['url']).query)['state'][0]
    callback='/api/pcloud/callback?'+__import__('urllib.parse',fromlist=['urlencode']).urlencode({'code':'fake-code','state':nonce,'hostname':'api.pcloud.com','locationid':1})
    cookie=c.cookies.get(main.STATE)
    r=c.get(callback,follow_redirects=False)
    assert r.status_code==303,r.text
    assert settings.decrypt(db.tables['aa_connections'][0]['token_cipher'])=='synthetic-secret'
    assert db.tables['aa_connections'][0]['inbox_id']==('200' if inbox else '0')
    assert 'synthetic-secret' not in r.text
    c.cookies.set(main.STATE,cookie,path='/')
    assert c.get(callback,follow_redirects=False).status_code==403
    assert [method for host,method,params in calls]==['oauth2_token','stat','stat']

def test_partial_codex_database_write_repaired_on_retry(harness):
    c,db,pc,h,u=harness; create_role(c,h)
    body=rollout(extra=True); form={'source':'Codex','parse_codex':'true'}
    r=c.post('/api/upload',files={'file':('rollout.jsonl',body)},data=form,headers=h)
    assert r.status_code==200
    db.tables['aa_records'].pop()
    r=c.post('/api/upload',files={'file':('rollout.jsonl',body)},data=form,headers=h)
    assert r.status_code==200 and r.json()['duplicate']
    assert len(db.tables['aa_records'])==2 and pc.uploads==1

def test_live_status_does_not_invent_cloud_connection(harness):
    c,db,pc,h,u=harness
    r=c.get('/api/status')
    assert r.json()['database_verified'] is True and r.json()['pcloud_scope_verified'] is False
    assert c.get('/api/importers').json()['chatgpt']['status']=='reserved'

def test_cloud_stream_hash_integrity_and_size_limits(monkeypatch):
    pc=sample_cloud(); verified=[]; asset={'bytes':3}
    monkeypatch.setattr(pc,'download_link',lambda a:'https://c63.pcloud.com/fake')
    monkeypatch.setattr(pc,'verify_file',lambda a:verified.append(a))
    from contextlib import contextmanager
    @contextmanager
    def stream(*args,**kw):
        assert kw['follow_redirects'] is False
        yield httpx.Response(200,content=b'abc')
    monkeypatch.setattr('app.services.httpx.stream',stream)
    hashes=pc.content_hashes(asset,3)
    assert hashes==(hashlib.sha256(b'abc').hexdigest(),hashlib.sha1(b'abc').hexdigest()) and verified==[asset]
    with pytest.raises(HTTPException) as e: pc.content_hashes(asset,2)
    assert e.value.status_code==413
    with pytest.raises(HTTPException) as e: pc.content_hashes({'bytes':4},4)
    assert e.value.status_code==409

def test_cloud_hash_duplicates_retained_and_mismatch_not_overwritten(harness):
    c,db,pc,h,u=harness
    for fid in [888,999]:
        pc.files[str(fid)]=({'fileid':fid,'name':f'file-{fid}.psd','path':f'/ArtArchiveData/ArtArchive/file-{fid}.psd','hash':2,'size':3,'ismine':True,'isshared':False,'parentfolderid':100},b'abc')
    assert c.post('/api/scan',json={},headers=h).status_code==200
    pc.content_hashes=lambda a,limit:(hashlib.sha256(b'abc').hexdigest(),hashlib.sha1(b'abc').hexdigest())
    ids=[a['id'] for a in db.tables['aa_assets']]
    first=c.post('/api/assets/'+ids[0]+'/verify',json={},headers=h)
    second=c.post('/api/assets/'+ids[1]+'/verify',json={},headers=h)
    assert first.status_code==second.status_code==200
    assert second.json()['duplicates']==[{'id':ids[0],'original_name':'file-888.psd'}]
    assert len(pc.files)==2 and len(db.tables['aa_assets'])==2
    pc.content_hashes=lambda a,limit:('0'*64,'0'*40)
    assert c.post('/api/assets/'+ids[0]+'/verify',json={},headers=h).status_code==409
    assert db.tables['aa_assets'][0]['sha256']==hashlib.sha256(b'abc').hexdigest()

def test_static_types_and_chinese_charset():
    c=TestClient(main.app)
    for path,kind in [('/','text/html'),('/static/app.js','text/javascript'),('/static/style.css','text/css')]:
        r=c.get(path)
        assert r.status_code==200 and r.headers['content-type']==kind+'; charset=utf-8'
    assert '私人创作档案' in c.get('/').text

def test_logout_revokes_when_access_cookie_already_expired(monkeypatch):
    settings=configured(monkeypatch); calls=[]
    def auth(url,**kw):
        calls.append(url)
        if url.endswith('/logout'):return httpx.Response(204)
        return httpx.Response(200,json={'access_token':'new-access','user':{'email':settings.owner_email}})
    monkeypatch.setattr(main.httpx,'post',auth)
    c=TestClient(main.app);c.cookies.set(main.REFRESH,settings.encrypt('synthetic-refresh'),domain='testserver.local',path='/api')
    assert c.post('/api/logout',json={},headers={'Origin':settings.base}).status_code==200
    assert calls==[settings.sb+'/auth/v1/token',settings.sb+'/auth/v1/logout']
    assert c.cookies.get(main.REFRESH) is None
