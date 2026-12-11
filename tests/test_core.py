from io import BytesIO
import hashlib,json
import pytest
from fastapi import HTTPException
from cryptography.fernet import Fernet
from app.core import clean_name,hash_file,match_character,extract_codex,original_iso
from app.services import Cloud,Settings,authorize_url,require_host,MAINTENANCE,ROOT_PATH

C=[{'id':'lin','name':'林冲','aliases':['豹子头'],'code':'SH006'},{'id':'li','name':'李逵','aliases':['黑旋风'],'code':'SH022'}]

def test_hash_rewinds_and_limit():
    f=BytesIO(b'abc'); sha,sha1,n=hash_file(f,3)
    assert sha==hashlib.sha256(b'abc').hexdigest() and sha1==hashlib.sha1(b'abc').hexdigest() and n==3 and f.tell()==0
    with pytest.raises(ValueError):hash_file(f,2)

def test_names_and_credentials():
    assert clean_name(r'C:\Art\林冲.png')=='林冲.png'
    for n in ('auth.json','secret.exe','.env','../','a\x00.exe'):
        with pytest.raises(ValueError):clean_name(n)

def test_conservative_classification():
    assert match_character('豹子头草图.png',C)==('lin',1)
    assert match_character('sh006_修改',C)==('lin',1)
    assert match_character('林冲和李逵',C)==(None,2)
    assert match_character('修改图片',C)==(None,0)

def test_timestamp_requires_zone():
    assert original_iso('2026-12-08T12:00:00+08:00')=='2026-12-08T04:00:00+00:00'
    assert original_iso('2026-12-08 12:00:00') is None
    assert original_iso('unknown') is None

def test_codex_partial_no_fabrication():
    events=[{'type':'session_meta','payload':{'id':'sample'}},{'timestamp':'2026-12-08T00:00:00Z','type':'response_item','payload':{'type':'message','role':'user','content':[{'type':'input_text','text':'林冲，修改风雪方向'},{'type':'input_image','image_url':'data:image/png;base64,FAKE'}]}},{'type':'event_msg','payload':{'type':'agent_message','message':'调整光影'}},{'type':'response_item','payload':{'type':'message','role':'system','content':[{'type':'input_text','text':'不应提取'}]}}]
    f=BytesIO(b'\n'.join(json.dumps(x,ensure_ascii=False).encode() for x in events)+b'\ninvalid')
    rows,r=extract_codex(f)
    assert len(rows)==2 and rows[0]['line_no']==2 and rows[1]['source_time'] is None
    assert r['attachment_references']==1 and r['invalid_lines']==1 and r['unrecognized_lines']==2 and f.tell()==0
    assert 'FAKE' not in json.dumps(rows)
    rows,r=extract_codex(f,max_records=1);assert r['truncated'] and len(rows)==1

def sample_cloud():
    cfg=Settings('https://aa.example','https://sb.example','anon','owner@example.test',Fernet.generate_key().decode(),'id','secret',True,128)
    return Cloud(cfg,{'host':'api.pcloud.com','token_cipher':cfg.encrypt('test-token'),'root_id':'100','inbox_id':'200','pc_uid':'1'})

def tree(shared=False,root='100'):
    return {'folderid':int(root),'name':'ArtArchive','parentfolderid':42,'ismine':True,'isshared':False,'contents':[
        {'folderid':200,'name':'00_待处理导入资料','parentfolderid':100,'isfolder':True,'ismine':True,'isshared':False,'contents':[
            {'fileid':300,'name':'a.png','parentfolderid':200,'isfolder':False,'ismine':True,'isshared':shared,'hash':99,'size':3},
            {'fileid':301,'name':'outside.png','parentfolderid':42,'isfolder':False,'ismine':True,'isshared':False,'hash':99,'size':3}]}]}

def test_scope_and_private_tree(monkeypatch):
    pc=sample_cloud(); calls=[]
    def call(method,params,**kw):
        calls.append((method,params));return {'metadata':tree() if params['path']=='/ArtArchiveData/ArtArchive' else tree()['contents'][0]}
    monkeypatch.setattr(pc,'call',call)
    pc.verify_inbox(); assert [x['fileid'] for x in pc.scoped_files()]==[300]
    assert pc.verify_file({'pc_file_id':'300','pc_hash':'99','bytes':3})['path']=='/ArtArchiveData/ArtArchive/00_待处理导入资料/a.png'
    with pytest.raises(HTTPException): pc.verify_file({'pc_file_id':'301','pc_hash':'99','bytes':3})
    with pytest.raises(HTTPException): pc.verify_file({'pc_file_id':'300','pc_hash':'98','bytes':3})
    assert all(x[0]=='listfolder' and x[1]['path'].startswith('/ArtArchiveData/ArtArchive') and 'recursive' not in x[1] for x in calls)

def test_six_folders_without_an_import_folder(monkeypatch):
    pc=sample_cloud()
    folder=lambda fid,name,contents:{'folderid':fid,'name':name,'parentfolderid':100,'isfolder':True,'ismine':True,'isshared':False,'contents':contents}
    roles=folder(210,'01_角色创作档案',[{'fileid':310,'name':'a.png','parentfolderid':210,'isfolder':False,'ismine':True,'isshared':False,'hash':99,'size':3}])
    root={'folderid':100,'name':'ArtArchive','parentfolderid':42,'ismine':True,'isshared':False,
          'contents':[roles,*(folder(220+i,name,[]) for i,name in enumerate(MAINTENANCE))]}
    def call(method,params,**kw):
        assert not any(name in params.get('path','') for name in MAINTENANCE),"the program's own folders are never opened"
        assert method=='listfolder'
        return {'metadata':root if params['path']==ROOT_PATH else roles}
    monkeypatch.setattr(pc,'call',call)
    assert pc.root_meta()['folderid']==100
    assert [x['path'] for x in pc.scoped_files()]==[ROOT_PATH+'/01_角色创作档案/a.png']
    with pytest.raises(HTTPException): pc.upload(BytesIO(b'abc'),'a.png')      # no import folder: nothing is uploaded from the web

def test_shared_and_moved_root_denied(monkeypatch):
    pc=sample_cloud();monkeypatch.setattr(pc,'call',lambda method,params,**kw:{'metadata':tree(shared=True) if params['path']=='/ArtArchiveData/ArtArchive' else tree(shared=True)['contents'][0]})
    assert list(pc.scoped_files())==[]
    monkeypatch.setattr(pc,'call',lambda *a,**kw:{'metadata':tree(root='999')})
    with pytest.raises(HTTPException):pc.root_meta()

def test_oauth_host_and_secure_link(monkeypatch):
    pc=sample_cloud()
    with pytest.raises(HTTPException):require_host('attacker.example')
    with pytest.raises(HTTPException):require_host('eapi.pcloud.com')
    monkeypatch.setattr(pc,'verify_file',lambda a: {'fileid':1})
    monkeypatch.setattr(pc,'call',lambda *a,**kw:{'hosts':['c63.pcloud.com'],'path':'/test/a.png'})
    assert pc.download_link({'pc_file_id':'1'})=='https://c63.pcloud.com/test/a.png'
    monkeypatch.setattr(pc,'call',lambda *a,**kw:{'hosts':['pcloud.com.evil.example'],'path':'/test'})
    with pytest.raises(HTTPException):pc.download_link({'pc_file_id':'1'})
