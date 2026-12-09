from hashlib import sha1,sha256
from types import SimpleNamespace
import uuid
import pytest
from fastapi import HTTPException
from app import backup_check as verify, backup_state as state, main
from app.services import ROOT_PATH, INBOX_NAME
from test_core import sample_cloud,tree
from test_api import harness

def fixture(pc):
    root=tree();folder=root['contents'][0];member=folder['contents'][0]
    pc.root_meta=lambda: root
    def call(name,args):
        if name=='checksumfile':return {'metadata':member,'sha1':sha1(b'abc').hexdigest()}
        assert name=='listfolder' and args['path']==ROOT_PATH+'/'+INBOX_NAME
        return {'metadata':folder}
    pc.call=call
    return {'id':str(uuid.uuid4()),'pc_file_id':'300','cloud_path':ROOT_PATH+'/'+INBOX_NAME+'/a.png',
            'bytes':3,'sha256':sha256(b'abc').hexdigest(),'original_name':'a.png'}

def test_backup_needs_independent_provider_evidence():
    pc=sample_cloud();a=fixture(pc);cache={}
    assert state.status_for(a,{})==state.UNKNOWN
    assert verify.check(pc,a,cache,a['sha256'],sha1(b'abc').hexdigest())==state.MATCH
    assert verify.check(pc,a,cache,'0'*64,sha1(b'abc').hexdigest())==state.DIFFERENT
    assert verify.check(pc,dict(a,bytes=8),cache)==state.DIFFERENT
    assert verify.check(pc,dict(a,cloud_path=a['cloud_path']+'-missing'),cache)==state.MISSING
    assert verify.check(pc,dict(a,sha256=None),cache)==state.INDEX_ONLY
    with pytest.raises(HTTPException):
        verify.check(pc,dict(a,cloud_path=ROOT_PATH+'/../private/a.png'),cache)

def test_batch_handles_mixed_results_without_uploading(harness,monkeypatch):
    client,db,_,headers,user=harness
    pc=sample_cloud();a=fixture(pc)
    b=dict(a,id=str(uuid.uuid4()),cloud_path=a['cloud_path']+'-absent')
    db.insert('aa_assets',[dict(t,owner=user['id']) for t in (a,b)])
    monkeypatch.setattr(main,'cloud',lambda u:pc)
    items=[{'id':a['id'],'sha256':a['sha256'],'sha1':sha1(b'abc').hexdigest()},{'id':b['id']}]
    response=client.post('/api/backup/check',json=items,headers=headers)
    assert response.status_code==200,response.text
    assert [r['result'] for r in response.json()['items']]==[state.MATCH,state.MISSING]
    proof=state.latest(db.tables['aa_events'])
    assert state.status_for(a,proof)==state.MATCH and state.status_for(b,proof)==state.MISSING
    assert state.status_for(dict(a,sha256='f'*64),proof)!=state.MATCH

def test_reuse_provider_file_before_database_index(harness):
    client,db,pc,headers,user=harness
    from io import BytesIO
    pc.upload(BytesIO(b'artwork'),'already.png')
    pc.content_hashes=lambda *_:(sha256(b'artwork').hexdigest(),sha1(b'artwork').hexdigest())
    r=client.post('/api/upload',files={'file':('renamed.png',b'artwork')},headers=headers)
    assert r.status_code==200,r.text
    assert r.json()['duplicate'] and pc.uploads==1 and len(db.tables['aa_assets'])==1

