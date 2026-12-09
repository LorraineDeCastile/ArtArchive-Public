from hashlib import sha256
import pytest
from fastapi import HTTPException
from test_core import sample_cloud,tree
from app.services import ROOT_PATH

@pytest.mark.parametrize('name',['08_软件程序','09_软件开发档案'])
def test_software_is_not_an_asset_folder(name):
    cloud=sample_cloud()
    metadata=tree()
    metadata['contents']=[dict(metadata['contents'][0],name=name)]
    def list_root(method,params):
        assert params['path']==ROOT_PATH
        return {'metadata':metadata}
    cloud.call=list_root
    assert list(cloud.scoped_files())==[]

def test_drive_index_requires_remote_content_match():
    cloud=sample_cloud()
    relative='04_角色创作档案/水浒传108将/林冲/sample.png'
    asset=dict(pc_file_id='drive:'+sha256(relative.encode()).hexdigest(),cloud_path=ROOT_PATH+'/'+relative,
               bytes=3,sha256=sha256(b'abc').hexdigest())
    meta=dict(path=asset['cloud_path'],size=3,fileid=123,hash=999)
    cloud.scoped_files=lambda:iter([meta])
    def hash_remote(provider_asset,limit):
        assert provider_asset['pc_file_id']=='123' and provider_asset['pc_hash']=='999'
        return sha256(b'abc').hexdigest(),''
    cloud.content_hashes=hash_remote
    assert cloud.verify_file(asset)==meta
    with pytest.raises(HTTPException):
        cloud.verify_file(dict(asset,sha256='0'*64))
    with pytest.raises(HTTPException):
        cloud.verify_file(dict(asset,cloud_path='/other/private.png'))
