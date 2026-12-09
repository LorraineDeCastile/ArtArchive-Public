import hashlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import os
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch
from desktop.psd_import import archive,catalog,index,original,service

def test_link_and_public_listing():
    assert catalog.folder_link('https://drive.google.com/drive/u/0/folders/abc?usp=sharing')==('abc','')
    with unittest.TestCase().assertRaises(ValueError): catalog.folder_link('https://example.com/drive/folders/abc')
    listing=catalog.Listing()
    listing.feed('<div class="flip-entries"><div class="flip-entry" id="entry-a"><a href="/file/d/a/view"><div class="flip-entry-title">119 示例.psd</div></a></div></div>')
    assert listing.valid and listing.items[0]['name']=='119 示例.psd'

def test_incremental_and_new_revision(tmp_path,stack):
    root=tmp_path/'library'
    roles=root/'04_角色创作档案'/archive.SERIES
    roles.mkdir(parents=True)
    marker=root/'08_软件程序/程序运行组件/library.id'
    marker.parent.mkdir(parents=True)
    marker.write_text(archive.LIBRARY,encoding='ascii')
    stack.enter_context(patch.object(archive.drive,'locate',lambda:root))
    cache={}
    store=SimpleNamespace(root=tmp_path/'profile',workspace=tmp_path/'profile',get=cache.get,set=cache.__setitem__)
    db={'characters':[],'assets':[]}
    class LocalIndex:
        owner='sample'
        def find(self,t,fields,**filters):
            if t=='projects': return {'id':'series'}
            return next((r for r in db[t] if all(r[k]==v for k,v in filters.items())),None)
        def create(self,t,fields):
            row=dict(fields,id=str(len(db[t])+1))
            db[t].append(row)
            return row
        def change(self,t,row,fields):
            row.update(fields)
            return row
    stack.enter_context(patch.object(service,'Index',lambda *args:LocalIndex()))
    stack.enter_context(patch.object(service,'table',lambda idx,t,*args,**kwargs:list(db[t])))
    stack.enter_context(patch.object(catalog,'files',lambda *args:[{'id':'xyz','file':'119 示例.psd'}]))
    stack.enter_context(patch.dict(os.environ,{'GOOGLE_DRIVE_ACCESS_TOKEN':''}))
    payload=b'8BPS\x00\x01'+b'a'*40
    version='first'
    reader=Mock(side_effect=lambda r,s,e:payload[s:e+1])
    stack.enter_context(patch.object(original,'section',reader))
    stack.enter_context(patch.object(catalog,'revision',lambda r:(version,len(payload))))
    link='https://drive.google.com/drive/folders/example'
    app=SimpleNamespace(store=store)
    assert service.import_folder(app,link)[0]['status']=='已导入'
    assert service.import_folder(app,link)[0]['status']=='已跳过'
    assert reader.call_count==1
    version='second'
    payload=b'8BPS\x00\x01'+b'b'*40
    assert service.import_folder(app,link)[0]['status']=='已导入'
    assert len(list((roles/'119_示例').glob('*.psd')))==2
    assert len(db['characters'])==1 and len(db['assets'])==2
    assert db['assets'][-1]['sha256']==hashlib.sha256(payload).hexdigest()

class GoogleImportAcceptance(unittest.TestCase):
    def test_commission(self):
        from desktop import commission, library
        self.assertEqual(library.role_folder('001示例'), ('示例','001'))
        self.assertEqual(commission.suggestion('高清.png'),commission.PENDING)
        self.assertEqual(commission.suggestion('草图.clip'),commission.IGNORE)
        self.assertEqual(commission.suggestion('草图.png'),commission.BUCKETS[1])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            bucket=commission.directory(root,'系列','001','示例')/commission.BUCKETS[0]
            bucket.mkdir(parents=True)
            source=root/'source'
            for value,status in [(b'original','已归档'),(b'original','已跳过'),(b'revision','已归档')]:
                source.write_bytes(value)
                path,actual=commission.place(root,bucket,'work.psd',source,hashlib.sha256(value).hexdigest(),len(value))
                self.assertEqual(status,actual)
                self.assertEqual(path.read_bytes(),value)
            self.assertEqual(len(list(bucket.iterdir())),2)
    def test_public_links(self):
        test_link_and_public_listing()

    def test_incremental_import(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            test_incremental_and_new_revision(Path(tmp),stack)
