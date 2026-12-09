import hashlib,json,uuid,copy
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from app import main

class FakeDB:
    def __init__(self):self.tables={t:[] for t in ['aa_projects','aa_characters','aa_assets','aa_events','aa_records','aa_connections','aa_oauth_states']}
    def rows(self,t,**params):
        r=list(self.tables[t])
        for k,v in params.items():
            if isinstance(v,str) and v.startswith('eq.'):r=[x for x in r if str(x.get(k))==v[3:]]
            elif isinstance(v,str) and v.startswith('in.('):r=[x for x in r if str(x.get(k)) in v[4:-1].split(',')]
        return copy.deepcopy(r[int(params.get('offset',0)):][:int(params.get('limit',100000))])
    def all(self,t,**params):return self.rows(t,**params)
    def insert(self,t,data):
        rows=data if isinstance(data,list) else [data];out=[]
        for row in rows:
            d={'id':str(uuid.uuid4()),'created_at':'2026-12-08T00:00:00Z',**row};self.tables[t].append(d);out.append(copy.deepcopy(d))
        return out
    def patch(self,t,params,data):
        out=[]
        for row in self.tables[t]:
            if all(str(row.get(k))==v[3:] for k,v in params.items()):row.update(data);out.append(copy.deepcopy(row))
        return out
    def insert_ignore(self,t,data,on):
        fields=on.split(',')
        return self.insert(t,[row for row in data if not any(all(old.get(k)==row.get(k) for k in fields) for old in self.tables[t])])

class FakeCloud:
    def __init__(self):self.files={};self.uploads=0
    def upload(self,f,name):
        self.uploads+=1; b=f.read();fid=str(300+self.uploads);m={'fileid':int(fid),'name':name,'path':'/ArtArchiveData/ArtArchive/00_待处理导入资料/'+name,'hash':self.uploads,'size':len(b),'ismine':True,'isshared':False,'parentfolderid':200};self.files[fid]=(m,b);return m
    def call(self,m,p):
        assert m=='checksumfile';return {'sha1':hashlib.sha1(self.files[p['fileid']][1]).hexdigest()}
    def verify_file(self,a):assert a['pc_file_id'] in self.files
    def scoped_files(self):return (x[0] for x in self.files.values())

@pytest.fixture
def harness(monkeypatch):
    db=FakeDB();pc=FakeCloud();u={'id':str(uuid.uuid4()),'email':'test@example.test','db':db}
    main.app.dependency_overrides[main.user]=lambda:u
    monkeypatch.setattr(main,'cloud',lambda _:pc)
    c=TestClient(main.app);origin={'Origin':main.cfg.base}
    yield c,db,pc,origin,u
    main.app.dependency_overrides.clear()

def test_security_unconfigured_and_csrf():
    c=TestClient(main.app)
    assert c.get('/health').status_code==200
    assert c.get('/').status_code==200
    assert c.get('/api/state').status_code in (401,503)
    assert c.post('/api/login',json={'email':'a@b.co','password':'x'}).status_code==403
    assert c.get('/').headers['X-Content-Type-Options']=='nosniff'

def create_role(c,h):
    p=c.post('/api/projects',json={'name':'测试项目'},headers=h);assert p.status_code==200,p.text
    r=c.post('/api/characters',json={'project_id':p.json()['id'],'name':'林冲','code':'SH006','aliases':['豹子头']},headers=h);assert r.status_code==200,r.text
    return r.json()['id']

def test_upload_assign_duplicate_history(harness):
    c,db,pc,h,u=harness; role=create_role(c,h)
    data={'source':'Codex','kind':'AI迭代','device':'Home-PC','original_time':'2026-12-08T12:00:00+08:00'}
    r=c.post('/api/upload',files={'file':('林冲_v1.png',b'xyz','image/png')},data=data,headers=h)
    assert r.status_code==200,r.text
    a=r.json()['asset'];assert a['character_id']==role and not r.json()['duplicate'];assert a['sha256']==hashlib.sha256(b'xyz').hexdigest()
    r=c.post('/api/upload',files={'file':('另一个名称.png',b'xyz','image/png')},data={'device':'Other-PC'},headers=h)
    assert r.status_code==200,r.text;assert r.json()['duplicate'] and pc.uploads==1
    events=c.get(f"/api/assets/{a['id']}/detail").json()['events'];assert len(events)==2 and events[1]['device']=='Other-PC' and events[1]['character_id'] is None and events[1]['original_time'] is None
    r=c.patch('/api/assets/'+a['id'],json={'character_id':None,'kind':'人工标注','note':'测试备注'},headers=h);assert r.status_code==200,r.text
    assert r.json()['note']=='测试备注'
    assert 'token_cipher' not in c.get('/api/manifest').text

def test_codex_import_and_pending(harness):
    c,db,pc,h,u=harness;role=create_role(c,h)
    content=json.dumps({'timestamp':'2026-12-08T01:00:00Z','type':'event_msg','payload':{'type':'user_message','message':'豹子头，修改构图'}},ensure_ascii=False).encode()
    r=c.post('/api/upload',files={'file':('rollout.jsonl',content)},data={'source':'Codex','kind':'原始会话','parse_codex':'true'},headers=h)
    assert r.status_code==200,r.text
    a=r.json()['asset'];assert a['character_id']==role and r.json()['codex_index']['recognized']==1
    assert c.get('/api/assets/'+a['id']+'/detail').json()['records'][0]['body']=='豹子头，修改构图'
    timeline=c.get('/api/timeline?character_id='+role).json()['items'];assert any(x['type']=='message' and x['body']=='豹子头，修改构图' for x in timeline)
    r=c.post('/api/upload',files={'file':('auth.json',b'{"secret":"no"}')},headers=h);assert r.status_code==400
    r=c.post('/api/upload',files={'file':('untitled.png',b'abc')},headers=h);assert r.status_code==200 and r.json()['asset']['character_id'] is None

def test_scan_new_existing_changed(harness):
    c,db,pc,h,u=harness;role=create_role(c,h)
    m={'fileid':999,'name':'SH006_art.psd','path':'/ArtArchiveData/ArtArchive/SH006_art.psd','hash':2,'size':500,'ismine':True,'isshared':False,'parentfolderid':100}
    pc.files['999']=(m,b'fake')
    r=c.post('/api/scan',json={},headers=h);assert r.status_code==200,r.text;assert r.json()['new']==1
    a=db.tables['aa_assets'][0];assert a['character_id']==role and a.get('sha256') is None
    r=c.post('/api/scan',json={},headers=h);assert r.json()['new']==0 and r.json()['existing']==1
    m['hash']=3;r=c.post('/api/scan',json={},headers=h);assert r.json()['changed']==1 and db.tables['aa_assets'][0]['pc_hash']=='2'

def test_oauth_without_state_rejected(harness):
    c,*_=harness
    r=c.get('/api/pcloud/callback?code=abc&state=bad&hostname=api.pcloud.com&locationid=1')
    assert r.status_code==400
