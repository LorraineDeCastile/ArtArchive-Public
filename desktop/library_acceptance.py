import json
from pathlib import Path
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock
from tempfile import TemporaryDirectory
import unittest
from PIL import Image
from desktop import drive,library,history

class LibraryAcceptance(unittest.TestCase):
    def test_generated_png_full_size_alpha_history_and_manual_preservation(self):
        from desktop import png_export as ex
        import struct
        with TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/drive.ROLES/'测试'/'006_林冲';folder.mkdir(parents=True)
            for version,extension in ((1,'.psd'),(2,'.psb')):
                p=folder/(str(version)+extension);png=p.with_suffix('.png')
                def source(level):
                    head=struct.pack('>4sH6xHIIHH',b'8BPS',version,4,2,2,8,3)
                    size=4 if version==1 else 8
                    layers=(2).to_bytes(size,'big')+struct.pack('>h',-1)
                    p.write_bytes(head+bytes(8)+len(layers).to_bytes(size,'big')+layers+
                                  bytes(2)+bytes([level])*12+bytes([255,128,0,255]))
                source(180)
                self.assertEqual(ex.export_one(root,p,png,{}),'已生成')
                with Image.open(png) as image:
                    self.assertEqual((image.size,image.mode),((2,2),'RGBA'))
                    self.assertEqual(image.getpixel((1,0)),(106,106,106,128))
                first=ex.digest(png)
                self.assertEqual(ex.export_one(root,p,png,{}),'无需更新')
                source(170)
                self.assertEqual(ex.export_one(root,p,png,{}),'已更新')
                self.assertTrue(any(ex.digest(path)==first for path in (folder/ex.META/'历史版本').glob('*.png')))
                Image.new('RGB',(1,1)).save(png)
                manual=png.read_bytes()
                source(160)
                self.assertEqual(ex.export_one(root,p,png,{}),'关联已有PNG')
                self.assertEqual(png.read_bytes(),manual)
                png.unlink();p.write_bytes(p.read_bytes()[:-3])
                with self.assertRaises(ValueError):ex.export_one(root,p,png,{})
                self.assertFalse(png.exists())

    def test_all_files_real_folders_types_and_incremental_changes(self):
        from desktop import file_catalog as fc
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            role=root/drive.ROLES/'三国志'/'001蔡文姬';folder=role/'1.psd';folder.mkdir(parents=True)
            (root/drive.SOFTWARE).mkdir();(root/drive.SOFTWARE/'ignore.txt').touch()
            (folder/'.artarchive-png').mkdir()
            unknown=folder/'设计.cachetype';unknown.write_bytes(b'abc')
            for name in ('合同.docx','进度.xlsm','交付.rar','记录.jsonl','动画.mov','无扩展名'):
                (role/name).touch()
            cat,errors=fc.scan(root,fc.Catalog())
            self.assertFalse(errors)
            rel=cat.role_path('三国志','蔡文姬')
            self.assertEqual(cat.counts[rel],7)
            self.assertTrue(cat.entries[rel+'/1.psd'].folder)
            self.assertEqual(cat.entries[rel+'/进度.xlsm'].owner,('三国志','蔡文姬'))
            self.assertTrue(fc.requires_consent(role/'进度.xlsm'))
            self.assertTrue(fc.requires_consent(unknown))
            self.assertFalse(fc.allowed('../x'));self.assertFalse(fc.allowed('X:/other'))
            self.assertFalse(fc.allowed(drive.SOFTWARE+'/x'))
            original=cat.entries[rel+'/合同.docx']
            (role/'空目录').mkdir();unknown.rename(folder/'新文件')
            changed,_=fc.scan(root,cat)
            self.assertIs(changed.entries[original.rel],original)
            self.assertIn(rel+'/空目录',changed.entries)
            self.assertNotIn(rel+'/1.psd/设计.cachetype',changed.entries)
            self.assertIn(rel+'/1.psd/新文件',changed.entries)
            self.assertEqual(fc.Catalog.load(changed.dump()).entries,changed.entries)

    def test_role_covers_only_select_a_representative(self):
        def art(name,kind='待确认',role='林冲'):
            return library.Asset(name,name,'水浒',role,kind=kind)
        psd=art('006 林冲.psd','源文件')
        draft=art('林冲-草稿.png')
        plain=art('82b9b1.png')
        png=art('林冲完稿.png')
        final=art('confirmed.png','最终成品')
        screen=art('林冲 screenshot.png','软件截图')
        for inputs,winner in [([psd,screen,plain,draft],psd),([png,psd],png),
                              ([png,final,psd],final),([screen],screen)]:
            state=[(a.kind,a.status) for a in inputs]
            self.assertEqual(library.role_covers(inputs),[winner])
            self.assertEqual(state,[(a.kind,a.status) for a in inputs])
        self.assertEqual(library.cover_rank(screen),9)
        self.assertEqual(library.role_covers([art('unknown.png',role='')]),[])

    def test_psd_saved_selections_do_not_shift_or_tint_the_composite(self):
        from io import BytesIO
        import struct
        from PIL import Image
        from desktop.psd_preview import composite
        # Two rows per channel. Additional channels contain unrelated selection masks.
        for channels, transparent, packed in ((13,True,True),(8,False,True),
                                               (4,False,True),(4,True,False)):
            with self.subTest(channels=channels,transparent=transparent,packed=packed):
                header=struct.pack('>4sH6xHIIHH',b'8BPS',1,channels,2,2,8,3)
                layers=struct.pack('>IIh',6,2,-1 if transparent else 1)
                values=[20,82,197,169]+[55]*(channels-4)
                table=struct.pack('>H',3)*(2*channels) if packed else b''
                planes=b''.join(((b'\x01' if packed else b'')+bytes([v,v]))*2 for v in values)
                stream=BytesIO(header+bytes(8)+layers+struct.pack('>H',int(packed))+table+planes)
                with Image.open(stream) as original:
                    result=composite(original)
                    color=tuple(values[:4 if transparent else 3])
                    self.assertEqual(result.getpixel((0,0)),color)
                    self.assertEqual(result.getpixel((1,1)),color)

    def test_automatic_backup_waits_for_oauth_then_batches_every_file(self):
        from desktop import auto_archive
        from app import backup_state
        from threading import Event
        import httpx
        assets=[{'id':str(i),'sha256':'a'*64,'bytes':10,'pc_file_id':'11','cloud_path':'/a'} for i in range(10)]
        snapshot=dict(owner='fixture',assets=assets,events=[])
        connected=False;sent=[]
        def transport(req):
            if req.url.path.endswith('/readiness'):return httpx.Response(200,json={'connected':connected})
            items=json.loads(req.content)
            sent.append([i['id'] for i in items])
            return httpx.Response(200,json={'items':[dict(id=i['id'],result=backup_state.MATCH) for i in items]})
        with httpx.Client(transport=httpx.MockTransport(transport)) as client:
            cloud=SimpleNamespace(http=client,headers=lambda **kw:{},session={'owner':'fixture'},snapshot=lambda:snapshot)
            def run():return auto_archive.reconcile(cloud,None,[],snapshot,Event(),lambda s:None)[0]
            self.assertEqual(run(),backup_state.WAITING);self.assertFalse(sent)
            connected=True;self.assertEqual(run(),'服务器原件核对完成')
            self.assertEqual([len(batch) for batch in sent],[4,4,2])
            self.assertEqual([key for batch in sent for key in batch],[a['id'] for a in assets])

    def test_role_pairs_and_existing_file_renamed(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/drive.ROLES/'系列'/'001_甲';folder.mkdir(parents=True)
            (root/drive.INBOX).mkdir()
            final=folder/'正式成品';final.mkdir()
            p=final/'印刷.png';Image.new('RGB',(12,20)).save(p)
            data=p.read_bytes()
            rel,again=drive.write(root,'另一名称.png',data,sha256(data).hexdigest())
            self.assertTrue(again);self.assertEqual(root/rel,p)
            self.assertEqual(list((root/drive.INBOX).iterdir()),[])
            (folder/'草稿.psd').write_bytes(b'source')
            rows,_=library.scan(root);assets=library.inventory(rows,{},[])
            cover=next(a for a in assets if a.confirmed)
            self.assertEqual([a.name for a in library.related_files(cover,assets)[0]],['草稿.psd'])

    def test_session_shortcut_opens_only_named_session(self):
        import uuid
        with TemporaryDirectory() as tmp:
            root=Path(tmp);one=str(uuid.uuid4())
            folder=root/'day';folder.mkdir()
            selected=folder/('rollout-date-'+one+'.jsonl');selected.write_text('{}')
            (folder/'rollout-other.jsonl').write_text('unrelated')
            self.assertEqual(history.session_files(root,'codex://threads/'+one),[selected])
            with self.assertRaises(ValueError):history.session_files(root,'bad')

    def test_existing_picture_is_reused_without_upload(self):
        from desktop.evidence import ArchiveStorage
        with TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/drive.ROLES/'系列'/'069_童猛';folder.mkdir(parents=True)
            raw=b'fixture-image';p=folder/'original.png';p.write_bytes(raw)
            digest=sha256(raw).hexdigest();cloud=Mock()
            st=ArchiveStorage(cloud);st.mount=root;st.role_dir='系列/069_童猛'
            st.existing_images={digest:[dict(bytes=len(raw),cloud_path='/'+drive.ROOT+'/'+p.relative_to(root).as_posix())]}
            self.assertTrue(st.put('image.png',raw,'参考素材',''))
            cloud.upload.assert_not_called()

    def test_register_changes_only_index_and_checks_readback(self):
        from desktop.library_sync import register
        import httpx
        with TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/drive.INBOX;folder.mkdir()
            path=folder/'asset.png';Image.new('RGB',(12,9)).save(path)
            rows,_=library.scan(root);asset=library.inventory(rows,{},[])[0]
            saved={}
            def handler(request):
                self.assertTrue(request.url.path.endswith('/aa_assets'))
                if request.method=='POST':
                    saved.update(json.loads(request.content))
                    return httpx.Response(201,json=[])
                return httpx.Response(200,json=[saved])
            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                cloud=SimpleNamespace(http=client,headers=lambda:{},session={'owner':'fixture'})
                self.assertEqual(register(cloud,root,[asset],{}),1)
                self.assertEqual(saved['sha256'],sha256(path.read_bytes()).hexdigest())
                asset.remote=saved
                self.assertEqual(register(cloud,root,[asset],{}),0)

    def test_scoped_files_join_remote_without_duplicates(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/drive.ROLES/'水浒传108将'/'069_童猛'
            folder.mkdir(parents=True)
            for name in ('童猛.png','屏幕截图.png'):
                Image.new('RGB',(100,150)).save(folder/name)
            (root/'09_软件开发档案').mkdir()
            Image.new('RGB',(5,5)).save(root/'09_软件开发档案'/'private.png')
            rows,issues=library.scan(root)
            self.assertEqual(len(rows),2);self.assertFalse(issues)
            self.assertEqual(library.scan(root,rows)[0],rows)
            metas=[dict(id=str(i),cloud_path='/'+drive.ROOT+'/'+r['rel'],original_name=Path(r['rel']).name,kind='最终成品') for i,r in enumerate(rows)]
            assets=library.inventory(rows,dict(assets=metas),[])
            self.assertEqual(len(assets),2);self.assertEqual(sum(bool(a.confirmed) for a in assets),1)
            self.assertEqual({a.role for a in assets},{'童猛'})
            a=next(a for a in assets if a.confirmed)
            self.assertEqual((a.code,a.w,a.h),('069',100,150))
            im,dims=library.preview(a,root,None,60)
            self.assertEqual((im.size,dims),((40,60),(100,150)))
            self.assertEqual(a.status,library.PENDING)

    def test_proportional_layout(self):
        items=[library.Asset(str(i),'art.png',w=w,h=h) for i,(w,h) in enumerate([(160,90),(100,150),(200,160)]*20)]
        for mode in ('等高排列','等宽瀑布流'):
            cells,height=library.positions(items,740,115,mode)
            self.assertEqual(len(cells),60);self.assertGreater(height,500)
            for a,x,y,w,h in cells:
                self.assertLess(abs(w/h-a.w/a.h),.03)
                self.assertLessEqual(x+w,742)
        first=library.positions(items,740,115,'等高排列')[0]
        self.assertEqual(first[0][4],first[1][4]);self.assertNotEqual(first[0][3],first[1][3])

    def test_only_selected_codex_file(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ('alpha','beta'):
                f=root/('rollout-'+name+'.jsonl')
                lines=[{'type':'session_meta','payload':{'id':name}},
                       {'type':'event_msg','payload':{'type':'user_message','message':'请绘制林冲的立绘'}}]
                f.write_text('\n'.join(map(json.dumps,lines)),encoding='utf8')
            result=history.preview(root,{},selected=[root/'rollout-alpha.jsonl'])
            self.assertEqual([r.session for r in result.rows],['alpha'])

    def test_asset_titles_and_pairing(self):
        png=library.Asset('p','林冲01.png','水浒','林冲')
        src=library.Asset('s','林冲01.psd','水浒','林冲')
        alt=library.Asset('v','林冲02.psd','水浒','林冲')
        self.assertEqual(library.related_files(png,[src,alt]),([src],[alt]))
        self.assertEqual(library.classify('修改稿.png',(),'最终成品'),'人工修改')
        self.assertEqual(library.classify('普通.png',()),'待确认')
        self.assertFalse(library.inventory([],{},[history.Record('key','s','src',1,'','user','这条指令不能成为文件名','','','创作指令','')]))


class LightweightMode(unittest.TestCase):
    """A computer in lightweight mode reads no large original by itself; each computer keeps its own choice."""
    def test_each_computer_keeps_its_own_choice(self):
        import os
        from unittest.mock import patch
        from desktop.store import Store,LIGHT_FILE
        with TemporaryDirectory() as home,TemporaryDirectory() as other:
            with patch.dict(os.environ,{'ARTARCHIVE_SYSTEM_DISK':'1'}):
                laptop=Store(Path(home))
                self.assertTrue(laptop.light,'on by itself where the launcher had to use the system disk')
                self.assertTrue(laptop.skips(LIGHT_FILE+1));self.assertFalse(laptop.skips(LIGHT_FILE))
                laptop.set_light(False)
                self.assertFalse(Store(Path(home)).light,'the owner turned it off there: remembered, not asked again')
                self.assertFalse(laptop.skips(10*LIGHT_FILE))
            with patch.dict(os.environ,{'ARTARCHIVE_SYSTEM_DISK':''}):
                desk=Store(Path(other))
                self.assertFalse(desk.light,'a computer with its own data disk is not changed')
                self.assertNotIn('light',desk.pref())
                desk.set_light(True)
                self.assertTrue(Store(Path(other)).light)
                self.assertEqual(Store(Path(other)).limit,64*1024**2,'the cache limit is its own setting')

    def test_cache_limit_holds_for_files_written_beside_the_index(self):
        from desktop.store import Store
        with TemporaryDirectory() as home:
            store=Store(Path(home));store.set_limit(8)
            for index in range(5):(store.cache/f'style-thumb-{index}.jpg').write_bytes(bytes(3*1024**2))
            self.assertGreater(store.usage(),8*1024**2)
            self.assertLessEqual(Store(Path(home)).usage(),8*1024**2)

    def test_nothing_reads_large_originals_by_itself(self):
        from threading import Event
        from desktop.export_monitor import ExportMonitor
        from desktop.library_desk import LibraryDesk
        from desktop.file_browser import FileBrowser
        from desktop.store import LIGHT_FILE
        prefs={}
        store=SimpleNamespace(light=True,pref=lambda:prefs,skips=lambda size:store.light and size>LIGHT_FILE)
        said=[]
        # PNG export reads every source file in full: paused until the owner resumes it on this computer.
        exports=SimpleNamespace(app=SimpleNamespace(store=store),stop=Event(),status=SimpleNamespace(set=said.append))
        ExportMonitor.follow(exports)
        self.assertTrue(exports.paused);self.assertEqual(said[-1],'PNG 自动导出已暂停（轻量模式）')
        prefs['pause_png']=False;ExportMonitor.follow(exports)
        self.assertFalse(exports.paused,'the owner resumed it here: that choice wins')
        prefs.clear();store.light=False;ExportMonitor.follow(exports)
        self.assertFalse(exports.paused);self.assertEqual(said[-1],'PNG 自动导出')
        # The daily check of every original is left to the other computers.
        store.light=True
        desk=SimpleNamespace(check_job=None,stop_checks=Event(),app=SimpleNamespace(store=store,snapshot={'owner':'o'}),check_note='')
        LibraryDesk.start_checks(desk)
        self.assertIsNone(desk.check_job);self.assertIn('轻量模式',desk.check_note)
        # Thumbnails: a large file is not fetched for its thumbnail, a small one still is.
        big=SimpleNamespace(fingerprint='big',ext='.psd',stamp=1,size=LIGHT_FILE+1)
        desk=SimpleNamespace(cache={},failed={},jobs={},app=SimpleNamespace(store=store),root_path=None,profile_id='p')
        self.assertIsNone(LibraryDesk.get_preview(desk,big))
        self.assertEqual((desk.jobs,desk.failed),({},{'big':'轻量模式：大型文件不自动读取'}))
        row=SimpleNamespace(folder=False,ext='.psd',rel='a.psd',size=LIGHT_FILE+1,stamp=1)
        files=SimpleNamespace(app=SimpleNamespace(store=store),cache={},jobs={},root=Path('.'))
        self.assertIsNone(FileBrowser.thumbnail(files,row));self.assertEqual(files.jobs,{})
        store.light=False
        desk.failed.clear();started=[]
        from unittest.mock import patch
        import desktop.library_desk as module
        with patch.object(module.POOL,'submit',side_effect=lambda *a,**k:started.append(a) or 'job'):
            LibraryDesk.get_preview(desk,big)
        self.assertEqual((len(started),list(desk.jobs)),(1,['big']),'outside lightweight mode nothing changes')

