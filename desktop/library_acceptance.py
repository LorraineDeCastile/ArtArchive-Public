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
            # What was indexed long ago under a folder that is no longer kept is not asked about again.
            sent.clear()
            assets.append({'id':'old','sha256':'a'*64,'bytes':10,'pc_file_id':'12','cloud_path':'/'+drive.ROOT+'/02_Codex原始记录/完整会话/x.jsonl'})
            self.assertEqual(run(),'服务器原件核对完成')
            self.assertNotIn('old',[key for batch in sent for key in batch])

    def test_role_pairs_and_existing_file_renamed(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/drive.ROLES/'系列'/'001_甲';folder.mkdir(parents=True)
            final=folder/'正式成品';final.mkdir()
            p=final/'印刷.png';Image.new('RGB',(12,20)).save(p)
            data=p.read_bytes()
            rel,again=drive.write(root,'另一名称.png',data,sha256(data).hexdigest(),'系列/001_甲')
            self.assertTrue(again);self.assertEqual(root/rel,p)
            with self.assertRaises(ValueError):drive.write(root,'没有角色.png',data,sha256(data).hexdigest())      # no folder for unsorted files
            self.assertEqual(sorted(x.name for x in root.iterdir()),[drive.ROLES])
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
            root=Path(tmp);folder=root/drive.ROLES/'系列'/'001_甲';folder.mkdir(parents=True)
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
            (root/'06_软件开发档案').mkdir()
            Image.new('RGB',(5,5)).save(root/'06_软件开发档案'/'private.png')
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

    def test_the_sidebar_counts_role_archives_that_exist_and_works_are_ordered_by_number(self):
        from desktop import history
        import desktop.library_desk as desk
        self.assertEqual((desk.MODES,desk.SORTS),(('作品','全部文件'),('编号从小到大','编号从大到小')),'the entrances and orders she kept')
        a=lambda project,role,name:SimpleNamespace(project=project,role=role,name=name)
        files=[a('水浒传108将','武松','014 武松.png'),a('水浒传108将','武松','014 武松.psd'),a('水浒传108将','武松','草图.png'),
               a('水浒传108将','林冲','006 林冲.png'),a('商业约稿','蔡文姬','001蔡文姬.png'),a('商业约稿','蔡文姬','合同.pdf'),a('未分项目','','散图.png')]
        folders={('水浒传108将','鲁智深'),('水浒传108将','武松'),('新项目','')}
        roles=library.archive_roles(files,folders)
        self.assertEqual({p:sorted(n) for p,n in roles.items()},{'水浒传108将':['林冲','武松','鲁智深'],'商业约稿':['蔡文姬'],'未分项目':[],'新项目':[]},
                         'one role however many files it holds; an empty role folder counts; nothing else')
        known=history.Catalog(dict(projects=[dict(id='p',name='商业约稿')],characters=[]))
        self.assertIn(('商业约稿','曹操'),{(p,n) for p,n,_ in known.roles.values()},'the names known for reading sessions')
        self.assertNotIn('曹操',roles['商业约稿'],'are not role archives')
        numbers={('水浒传108将','武松'):14,('水浒传108将','林冲'):6,('商业约稿','蔡文姬'):1,('水浒传108将','卢俊义'):2,('水浒传108将','柴进'):10}
        works=[a('水浒传108将','柴进','x'),a('水浒传108将','卢俊义','x'),a('其他','无编号','x'),a('商业约稿','蔡文姬','x'),a('水浒传108将','武松','x'),a('水浒传108将','林冲','x')]
        order=lambda down:[w.role for w in sorted(works,key=library.number_order(numbers,down))]
        self.assertEqual(order(False),['蔡文姬','卢俊义','林冲','柴进','武松','无编号'],'2 before 10: by number, not by text')
        self.assertEqual(order(True),['武松','柴进','林冲','卢俊义','蔡文姬','无编号'])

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
        # Lightweight mode does not hold pictures back: a PNG is what she came to see. A large video is left alone.
        from desktop.file_browser import FileBrowser
        files=SimpleNamespace(app=SimpleNamespace(store=store),cache={},jobs={},root=Path('.'))
        video=SimpleNamespace(folder=False,ext='.mp4',rel='a.mp4',size=LIGHT_FILE+1,stamp=1)
        picture=SimpleNamespace(folder=False,ext='.png',rel='a.png',size=LIGHT_FILE+1,stamp=1)
        from unittest.mock import patch
        import desktop.file_browser as browser
        with patch.object(browser.WORKERS,'submit',return_value='job'):
            self.assertIsNone(FileBrowser.thumbnail(files,video));self.assertEqual(files.jobs,{})
            FileBrowser.thumbnail(files,picture);self.assertEqual(list(files.jobs),[('a.png',LIGHT_FILE+1,1)])
            store.light=False
            FileBrowser.thumbnail(files,video);self.assertEqual(len(files.jobs),2)


class PictureAndSource(unittest.TestCase):
    """A PNG is the work as shown; a PSD is the working file. On every computer the PNG is what gets read and
    drawn, and a PSD is shown as a file until the owner opens it herself."""
    def art(self,name,kind='待确认',role='林冲',**more):
        return library.Asset(name,name,'水浒',role,kind=kind,path='角色/'+name,stamp=1,size=more.pop('size',9),**more)

    def desk(self,assets,light=False):
        from collections import OrderedDict,defaultdict
        from desktop.library_desk import LibraryDesk
        by_role=defaultdict(list)
        for a in assets:by_role[a.project,a.role].append(a)
        desk=SimpleNamespace(cache=OrderedDict(),failed={},jobs={},assets=assets,by_role=by_role,stand_ins={},profile_id='p',
                             root_path=Path('root'),app=SimpleNamespace(cloud=None,store=SimpleNamespace(
                                 light=light,get=lambda key,default=None:None,skips=lambda size:light)))
        desk.stand_in=lambda a:LibraryDesk.stand_in(desk,a)
        return desk

    def test_a_work_is_shown_by_its_png(self):
        psd=self.art('006 林冲.psd','源文件');png=self.art('006 林冲.png')
        draft=self.art('林冲-草稿.png');alone=self.art('林冲 另一版.psd','源文件')
        self.assertIs(library.display(psd,[psd,png,draft,alone]),png,'the PNG with the same name stands for the PSD')
        self.assertIs(library.display(png,[psd,png]),png)
        self.assertIsNone(library.display(alone,[psd,png,draft,alone]),'no PNG of its own: shown as a file')
        exported=self.art('导出.png',generated_src='角色/林冲 另一版.psd')
        self.assertIs(library.display(alone,[psd,png,alone,exported]),exported,'the PNG exported from it also counts')
        # The gallery shows one tile for the work, and it is the PNG even when the PNG is the one with a remark.
        png.problem='自动导出来源或内容凭据需要复查'
        self.assertEqual(library.role_covers([psd,png]),[png])
        self.assertEqual(library.role_covers([alone]),[alone],'a role that has only a PSD still appears, as a file')

    def test_no_thumbnail_ever_reads_a_psd(self):
        from unittest.mock import patch
        from desktop.library_desk import LibraryDesk
        from desktop.file_browser import FileBrowser
        import desktop.library_desk as module, desktop.file_browser as browser
        psd=self.art('006 林冲.psd','源文件',size=2*1024**3);png=self.art('006 林冲.png',size=90*1024**2)
        alone=self.art('林冲 另一版.psb','源文件')
        small=Image.new('RGB',(4,6))
        for light in (False,True):
            desk=self.desk([psd,png,alone],light)
            read=[]
            def preview(asset,root,cloud,edge=None):
                read.append(asset.name);return small,(40,60)
            with patch.object(module.POOL,'submit',side_effect=lambda work:work() and 'job'),patch.object(module.library,'preview',side_effect=preview):
                self.assertIsNone(LibraryDesk.get_preview(desk,psd))
                self.assertIsNone(LibraryDesk.get_preview(desk,alone))
                self.assertIsNone(LibraryDesk.get_preview(desk,png))
            self.assertEqual(read,['006 林冲.png'],'the PNG is read once, for itself and for its PSD; a large one too')
            self.assertEqual(list(desk.jobs),[png.fingerprint])
            files=SimpleNamespace(app=desk.app,cache={},jobs={},root=Path('.'))
            with patch.object(browser.WORKERS,'submit',return_value='job'):
                for name in ('a.psd','a.psb'):
                    row=SimpleNamespace(folder=False,ext=name[-4:],rel=name,size=5,stamp=1)
                    self.assertIsNone(FileBrowser.thumbnail(files,row),'全部文件 draws the file icon')
                self.assertEqual(files.jobs,{})
                FileBrowser.thumbnail(files,SimpleNamespace(folder=False,ext='.png',rel='a.png',size=5,stamp=1))
                self.assertEqual(len(files.jobs),1,'a PNG gets its real thumbnail')
        from desktop import file_catalog
        with TemporaryDirectory() as tmp:
            (Path(tmp)/'a.psd').write_bytes(b'8BPS')
            info=(Path(tmp)/'a.psd').stat()
            row=SimpleNamespace(rel='a.psd',ext='.psd',size=info.st_size,stamp=info.st_mtime_ns)
            with patch.object(file_catalog.Image,'open',side_effect=AssertionError('opened a PSD')):
                with self.assertRaises(ValueError):file_catalog.thumbnail(Path(tmp),row)

    def test_opening_a_psd_shows_its_png_and_reads_the_psd_only_without_one(self):
        from desktop.library_desk import LibraryDesk
        psd=self.art('006 林冲.psd','源文件');png=self.art('006 林冲.png');alone=self.art('林冲 另一版.psd','源文件')
        desk=self.desk([psd,png,alone])
        asked=[]
        desk.bykey={a.key:a for a in desk.assets};desk.root_path=Path('root')
        desk.app.run=lambda text,work,done:asked.append(work)
        from unittest.mock import patch
        import desktop.library_desk as module
        with patch.object(module.library,'preview',side_effect=lambda asset,*rest:(asset.name,None)):
            for key in (psd.key,alone.key):
                desk.current=key;LibraryDesk.open_current(desk)
            self.assertEqual([work() for work in asked],['006 林冲.png','林冲 另一版.psd'])


class ThreeStageRecord(unittest.TestCase):
    """The creation record is three whole pictures she chooses herself; nothing is recognised or paired for her."""
    def setUp(self):
        from desktop import stages
        self.stages=stages
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'drive';self.out=Path(self.tmp.name)/'downloads';self.out.mkdir()
        self.role='水浒传108将/014 武松'
        self.home=self.root/'01_角色创作档案'/self.role
        (self.home/'2.创作记录').mkdir(parents=True);(self.home/'1.psd').mkdir()
        self.final=self.home/'014 武松.png'
        self.picture(self.final,'gold')

    def picture(self,path,color,size=(60,90)):
        Image.new('RGB',size,color).save(path);return path

    def test_pictures_are_named_in_order_and_what_is_in_the_archive_is_not_stored_twice(self):
        stages=self.stages
        self.assertEqual(stages.folder(self.root,self.role),['01_角色创作档案','水浒传108将','014 武松','2.创作记录','三阶段作品'])
        self.assertEqual((stages.read(self.root,self.role),stages.stamp(self.root,self.role)),({},0))
        first=stages.place(self.root,self.role,'1',self.picture(self.out/'ChatGPT Image 12.png','red'))
        second=stages.place(self.root,self.role,'2',self.picture(self.out/'codex-output.JPG','blue'))
        third=stages.place(self.root,self.role,'3',self.final)
        folder=self.home/'2.创作记录'/'三阶段作品'
        self.assertEqual((first['file'],second['file']),('014 武松_1_GPT初始采用稿.png','014 武松_2_Codex设计修改稿.jpg'))
        self.assertEqual((third.get('file'),third['ref']),(None,'01_角色创作档案/水浒传108将/014 武松/014 武松.png'))
        self.assertEqual(sorted(p.name for p in folder.iterdir()),['014 武松_1_GPT初始采用稿.png','014 武松_2_Codex设计修改稿.jpg','三阶段作品.json'],
                         'her finished work is referred to where it is')
        kept=stages.read(self.root,self.role)
        self.assertEqual([stages.picture(self.root,self.role,kept[n]) for n in '123'],
                         [folder/'014 武松_1_GPT初始采用稿.png',folder/'014 武松_2_Codex设计修改稿.jpg',self.final])
        self.assertEqual((self.out/'ChatGPT Image 12.png').read_bytes(),(folder/'014 武松_1_GPT初始采用稿.png').read_bytes())
        self.assertTrue((self.out/'ChatGPT Image 12.png').exists(),'what she chose from stays where it was')
        # The same picture again: nothing new is stored. Another picture: the earlier file is kept, never replaced.
        stages.place(self.root,self.role,'1',self.out/'ChatGPT Image 12.png')
        self.assertEqual(len(list(folder.iterdir())),3)
        before=(folder/'014 武松_1_GPT初始采用稿.png').read_bytes()
        other=stages.place(self.root,self.role,'1',self.picture(self.out/'another.png','green'))
        self.assertEqual(other['file'],'014 武松_1_GPT初始采用稿 (2).png')
        self.assertEqual((folder/'014 武松_1_GPT初始采用稿.png').read_bytes(),before)
        self.assertEqual(stages.picture(self.root,self.role,stages.read(self.root,self.role)['1']).name,'014 武松_1_GPT初始采用稿 (2).png')
        # Left empty on purpose: the record says so and the pictures stay.
        stages.clear(self.root,self.role,'2')
        kept=stages.read(self.root,self.role)
        self.assertTrue(kept['2']['none']);self.assertIsNone(stages.picture(self.root,self.role,kept['2']))
        self.assertTrue((folder/'014 武松_2_Codex设计修改稿.jpg').exists())
        self.assertGreater(stages.stamp(self.root,self.role),0)

    def test_only_pictures_are_taken_and_a_missing_one_leaves_the_stage_empty(self):
        stages=self.stages
        source=self.home/'1.psd'/'014 武松.psd';source.write_bytes(b'8BPS working file')
        for bad,words in ((source,'PSD'),(self.out/'missing.png','找不到')):
            with self.assertRaisesRegex(ValueError,words):stages.place(self.root,self.role,'3',bad)
        with self.assertRaisesRegex(ValueError,'阶段'):stages.place(self.root,self.role,'4',self.final)
        with self.assertRaisesRegex(ValueError,'角色目录'):stages.place(self.root,'水浒传108将/999 无此人','1',self.final)
        self.assertEqual(stages.read(self.root,self.role),{})
        self.assertFalse((self.home/'2.创作记录'/'三阶段作品').exists(),'nothing is made until she chooses a picture')
        stages.place(self.root,self.role,'3',self.final)
        self.final.unlink()                                                # moved away, or not synced to this computer yet
        self.assertIsNone(stages.picture(self.root,self.role,stages.read(self.root,self.role)['3']))
        # A record someone damaged is read as empty rather than guessed at.
        (self.home/'2.创作记录'/'三阶段作品'/'三阶段作品.json').write_text('{not json',encoding='utf-8')
        self.assertEqual(stages.read(self.root,self.role),{})
        # A role whose record folder has the older name keeps it.
        other='水浒传108将/006 林冲';(self.root/'01_角色创作档案'/other/'2.创作档案').mkdir(parents=True)
        self.assertEqual(stages.folder(self.root,other)[-2:],['2.创作档案','三阶段作品'])

    def test_stage_pictures_stay_out_of_the_gallery_and_never_become_the_cover(self):
        self.stages.place(self.root,self.role,'1',self.picture(self.out/'014 武松 初稿.png','red',(400,600)))
        rows,_=library.scan(self.root)
        self.assertEqual([r['rel'] for r in rows],['01_角色创作档案/水浒传108将/014 武松/014 武松.png'])

    def test_commissioned_work_is_told_by_its_project_directory_and_keeps_her_folders(self):
        """A role in a project directory for commissions (商业约稿) is shown as she laid it out: no three-stage
        record, nothing named, moved, added or changed. No role is named in code."""
        from desktop import file_catalog as fc
        from desktop.library_desk import LibraryDesk
        stages=self.stages
        self.assertEqual([stages.commercial(name) for name in ('水浒传108将','三国志','商业约稿','商業約稿','2026委托','其他项目')],
                         [False,False,True,True,True,False])
        contract='商业约稿/001蔡文姬';base=self.root/'01_角色创作档案'/contract
        for folder in ('1.psd','2.创作记录/01_线稿确认','2.创作记录/02_色稿确认','3.交付物件','4.商业授权档案'):(base/folder).mkdir(parents=True)
        self.picture(base/'2.创作记录'/'01_线稿确认'/'蔡文姬_线稿_v3.png','gray')
        self.picture(base/'001蔡文姬（定稿）.png','purple')
        (self.root/'01_角色创作档案'/'三国志'/'蔡文姬').mkdir(parents=True)          # the same name in a private series is a private creation
        self.assertEqual([stages.contract(self.root,role) for role in (contract,'三国志/蔡文姬',self.role)],[True,False,False])
        state=lambda:sorted((p.relative_to(base).as_posix(),p.is_dir() or (p.read_bytes(),p.stat().st_mtime_ns)) for p in base.rglob('*'))
        before=state()
        for act in (lambda:stages.place(self.root,contract,'1',self.picture(self.out/'gpt.png','red')),
                    lambda:stages.place(self.root,contract,'3',base/'001蔡文姬（定稿）.png'),
                    lambda:stages.clear(self.root,contract,'2')):
            with self.assertRaisesRegex(ValueError,'商业约稿项目'):act()
        self.assertEqual(state(),before)
        catalog,_=fc.scan(self.root,fc.Catalog())
        role=lambda project,name:SimpleNamespace(project=project,role=name)
        shown=[];desk=SimpleNamespace(files=SimpleNamespace(catalog=catalog),frame=None,folder_view=shown.append)
        for name in ('commercial','record_folder','open_stages'):
            setattr(desk,name,lambda *args,fn=getattr(LibraryDesk,name):fn(desk,*args))
        self.assertEqual([desk.commercial(role(*r)) for r in (('商业约稿','蔡文姬'),('三国志','蔡文姬'),('水浒传108将','武松'))],[True,False,False])
        desk.open_stages(role('商业约稿','蔡文姬'))
        self.assertEqual(shown,['01_角色创作档案/商业约稿/001蔡文姬/2.创作记录'],'her own folder is opened as it is')
        self.assertEqual(state(),before)


class FakeIndex:
    """The owner's rows as the database's REST interface answers for them: equality, one prefix pattern, paging."""
    def __init__(self,projects,assets):
        self.session=dict(owner='o');self.rows=dict(projects=projects,assets=assets);self.fail=False
        self.http=SimpleNamespace(request=self.request)
    def headers(self):return {}
    def request(self,method,url,params=None,headers=None,json=None):
        if self.fail:return SimpleNamespace(is_success=False,status_code=503,json=lambda:[])
        rows=self.rows[url.rsplit('aa_',1)[1]];params=dict(params or {})
        for key,value in params.items():
            if key in ('select','limit','order','owner'):continue
            op,_,text=value.partition('.')
            test={'eq':lambda v:str(v)==text,'gt':lambda v:str(v)>text,
                  'like':lambda v:bool(__import__('re').fullmatch(''.join('.' if c=='_' else '.*' if c=='*' else __import__('re').escape(c) for c in text),str(v)))}[op]
            rows=[r for r in rows if test(r.get(key))]
        if method=='PATCH':
            if 'pc_file_id' in json and any(r['pc_file_id']==json['pc_file_id'] for r in self.rows['assets'] if r not in rows):
                return SimpleNamespace(is_success=False,status_code=409,json=lambda:[])
            for r in rows:r.update(json)
        rows=sorted(rows,key=lambda r:r['id'])[:int(params.get('limit',1000))]
        return SimpleNamespace(is_success=True,status_code=200,json=lambda:[dict(r) for r in rows])


class ProjectDirectoryRenamed(unittest.TestCase):
    """「三国志」becomes「商业约稿」: only the directory's name changes, and the index, the session links, the role
    records and the shared style library go on working."""
    SID='11111111-1111-4111-8111-111111111111';AUTO='22222222-2222-4222-8222-222222222222'
    def setUp(self):
        from desktop import contributions,series_rename,stages
        from desktop.style import model
        self.c,self.rename,self.stages,self.model=contributions,series_rename,stages,model
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'drive';roles=self.root/'01_角色创作档案'
        self.old,self.new='三国志/001蔡文姬','商业约稿/001蔡文姬'
        (roles/'水浒传108将'/'014 武松'/'2.创作记录').mkdir(parents=True)
        Image.new('RGB',(30,40),'gold').save(roles/'水浒传108将'/'014 武松'/'014 武松.png')
        base=self.base=roles/self.old
        for folder in ('1.psd','2.创作记录/01_线稿确认','3.交付物件','4.商业授权档案'):(base/folder).mkdir(parents=True)
        Image.new('RGB',(30,40),'purple').save(base/'001蔡文姬（定稿）.png')
        Image.new('RGB',(30,40),'gray').save(base/'2.创作记录'/'01_线稿确认'/'蔡文姬_线稿_v3.png')
        (base/'1.psd'/'001蔡文姬.psd').write_bytes(b'8BPS'+bytes(900))
        (base/'4.商业授权档案'/'授权合同.pdf').write_bytes(b'%PDF-1.4 contract')
        # What the program has kept about the role so far.
        contributions.link(self.root,'owner',self.SID,self.old,title='蔡文姬袖口')
        contributions.link(self.root,'owner',self.AUTO,self.old,auto=True)
        contributions.dismiss(self.root,'owner',self.AUTO,self.old)
        self.media='/'.join([*contributions.archive_base(self.root,self.old,'owner'),'media','aa.png'])
        doc=dict(schema=contributions.SCHEMA,role=self.old,device='home',checked_at='2026-12-01T00:00:00Z',records=[],sources=[],
                 images=dict(aa=dict(path=self.media,sha256='aa')),current={},input_signature='x')
        contributions.immutable(self.root,[*contributions.archive_base(self.root,self.old,'owner'),'versions','v1.json'],contributions.packed(doc))
        contributions.immutable(self.root,self.media.split('/'),b'picture')
        self.home=model.home(self.root,'三国志')
        model.set_exemplars(self.root,self.home,['01_角色创作档案/'+self.old+'/001蔡文姬（定稿）.png','01_角色创作档案/水浒传108将/014 武松/014 武松.png'])
        head='/ArtArchiveData/ArtArchive/01_角色创作档案/'
        ref=lambda rel:'drive:'+sha256(('01_角色创作档案/'+rel).encode()).hexdigest()
        size=lambda rel:(roles/rel).stat().st_size
        self.cloud=FakeIndex([dict(id='p1',owner='o',name='水浒传108将'),dict(id='p2',owner='o',name='三国志')],[
            dict(id='a1',owner='o',cloud_path=head+self.old+'/001蔡文姬（定稿）.png',pc_file_id=ref(self.old+'/001蔡文姬（定稿）.png'),bytes=size(self.old+'/001蔡文姬（定稿）.png')),
            dict(id='a2',owner='o',cloud_path=head+self.old+'/1.psd/001蔡文姬.psd',pc_file_id='gdrive:77',bytes=904),
            dict(id='a3',owner='o',cloud_path=head+self.old+'/3.交付物件/已不在.png',pc_file_id=ref(self.old+'/3.交付物件/已不在.png'),bytes=5),
            dict(id='a4',owner='o',cloud_path=head+'水浒传108将/014 武松/014 武松.png',pc_file_id=ref('水浒传108将/014 武松/014 武松.png'),bytes=1),
            dict(id='a5',owner='o',cloud_path='/ArtArchiveData/ArtArchive/04x角色创作档案/三国志/x.png',pc_file_id='other',bytes=1)])
        self.snapshot=lambda:dict(projects=[dict(p) for p in self.cloud.rows['projects']],assets=[dict(a) for a in self.cloud.rows['assets']])

    def offered(self,answer,snapshot=None,**app):
        """Open the library as the window does and say what was asked and started."""
        import desktop.library_desk as module
        from unittest.mock import patch
        started=[];asked=[]
        def run(status,work,done):started.append(status);done(work())
        self.app=SimpleNamespace(**{**dict(is_preview=False,cloud=SimpleNamespace(session=self.cloud.session,headers=self.cloud.headers,http=self.cloud.http,
                                 snapshot=self.snapshot),busy=False,snapshot=snapshot or self.snapshot(),run=run,received=lambda snap:setattr(self.app,'snapshot',snap),
                                 go=lambda page:started.append('reopened'),page='p',root=None),**app})
        desk=SimpleNamespace(app=self.app,root_path=self.root,frame=None)
        desk.rename_due=lambda:module.LibraryDesk.rename_due(desk)
        with patch.object(module.messagebox,'askyesno',side_effect=lambda *a,**k:asked.append(a[1]) or answer),patch.object(module.messagebox,'showinfo',side_effect=lambda *a,**k:asked.append(a[1])):
            began=module.LibraryDesk.offer_rename(desk)
            again=module.LibraryDesk.offer_rename(desk)
        return started,asked,began,again

    def test_a_start_that_is_still_syncing_asks_her_when_it_is_done_instead_of_never(self):
        import desktop.library_desk as module
        from unittest.mock import patch
        later=[];checks=[];asked=[]
        app=SimpleNamespace(is_preview=False,online=True,paused=False,busy=True,snapshot=self.snapshot(),
                            cloud=SimpleNamespace(session=self.cloud.session))
        desk=SimpleNamespace(app=app,root_path=self.root,live=lambda:True,frame=SimpleNamespace(after=lambda ms,call:later.append(call)),
                             start_checks=lambda:checks.append(1))
        for name in ('rename_due','offer_rename','after_sync','arrangement_due','offer_arrangement'):
            setattr(desk,name,(lambda method:lambda:method(desk))(getattr(module.LibraryDesk,name)))
        with patch.object(module.messagebox,'askyesno',side_effect=lambda *a,**k:asked.append(a[1]) or False):
            desk.after_sync()                              # the index is being synced, as at every start
            self.assertEqual((len(later),checks,asked),(1,[],[]),'it waits: nothing is asked over the syncing, and nothing is skipped')
            later.pop()()
            self.assertEqual((len(later),checks,asked),(1,[],[]))
            app.busy=False
            later.pop()()
            self.assertEqual((len(later),checks,len(asked)),(0,[1],1),'then she is asked; not now, so the daily check goes on')
            desk.after_sync()
            self.assertEqual((len(asked),checks),(1,[1,1]),'asked once per start')
            app.busy=True;app.rename_asked=False;app.is_preview=True
            desk.after_sync()
            self.assertEqual((later,checks),([],[1,1,1]),'nothing to offer: the check does not wait for the syncing')

    def test_she_is_asked_once_and_the_rename_runs_when_she_agrees(self):
        started,asked,began,again=self.offered(False)
        self.assertEqual((started,began,again,len(asked)),([],False,False,1),'not now: nothing happens and she is not asked twice in one start')
        self.assertIn('把项目目录「三国志」改名为「商业约稿」',asked[0]);self.assertIn('文件名称和格式都不变',asked[0])
        self.assertTrue((self.root/'01_角色创作档案'/'三国志').is_dir())
        self.assertEqual(self.offered(True,is_preview=True)[2],False,'the synthetic preview is never offered it')
        started,asked,began,again=self.offered(True)
        self.assertEqual((started,began,again),(['正在把「三国志」改名为「商业约稿」…','reopened'],True,False))
        self.assertIn('「三国志」已改名为「商业约稿」',asked[1]);self.assertIn('3 个文件',asked[1])
        self.assertTrue((self.root/'01_角色创作档案'/self.new).is_dir())
        # Another computer, or a later start, whose index copy still has the old name: it is finished without asking.
        stale=dict(projects=[dict(id='p2',name='三国志')],assets=[])
        started,asked,began,again=self.offered(True,stale)
        self.assertEqual((started,asked,began,again),(['正在把索引指向新的目录名…'],[],True,False))

    def inside(self,base):
        return sorted((p.relative_to(base).as_posix(),p.is_dir() or (p.read_bytes(),p.stat().st_mtime_ns)) for p in base.rglob('*'))

    def test_only_the_name_changes_and_everything_kept_about_the_roles_follows(self):
        c,rename,model,root=self.c,self.rename,self.model,self.root
        before=self.inside(self.base)
        self.assertEqual(rename.proposal(root),('三国志','商业约稿'))
        self.assertFalse(self.stages.contract(root,self.old))
        report=rename.run(root,self.cloud,'三国志','商业约稿')
        self.assertEqual(report,dict(old='三国志',new='商业约稿',exemplars=1,moved=3,left=0,database=True))
        # The directory: one name changed, every folder, file name and byte inside as it was.
        self.assertEqual(sorted(p.name for p in (root/'01_角色创作档案').iterdir() if p.is_dir()),['商业约稿','水浒传108将'])
        self.assertEqual(self.inside(root/'01_角色创作档案'/self.new),before)
        self.assertEqual((rename.proposal(root),drive.renames(root)),(None,{'三国志':'商业约稿'}))
        # Session links and what she took back: read under the new name; the link files themselves are as written.
        links,taken=c.index(root,'owner')
        self.assertEqual([(d['session'],d['role']) for d in links],[(self.SID,self.new)])
        self.assertEqual(taken,{self.new:{self.AUTO}})
        # The role's record and the picture it points to.
        docs=c.versions(root,self.new,'owner')
        self.assertEqual([d['device'] for d in docs],['home'])
        self.assertEqual(drive.resolve(root,docs[0]['images']['aa']['path'].split('/'),reading=True).read_bytes(),b'picture')
        from desktop.style import collect
        self.assertEqual(collect.latest_any(root,self.new)['device'],'home')
        # The style library: still the shared one, and its chosen works are listed where they are now.
        self.assertEqual((model.family(root,'商业约稿'),model.home(root,'商业约稿')),(['水浒传108将','商业约稿'],self.home))
        paths=[item['path'] for item in model.exemplars(root,self.home)]
        self.assertEqual(paths,['01_角色创作档案/'+self.new+'/001蔡文姬（定稿）.png','01_角色创作档案/水浒传108将/014 武松/014 武松.png'])
        self.assertTrue(all((root/p).is_file() for p in paths))
        # The database index: the project and each file that is there; what cannot be matched is left as it was.
        head='/ArtArchiveData/ArtArchive/01_角色创作档案/';rows={a['id']:a for a in self.cloud.rows['assets']}
        self.assertEqual([p['name'] for p in self.cloud.rows['projects']],['水浒传108将','商业约稿'])
        self.assertEqual(rows['a1']['cloud_path'],head+self.new+'/001蔡文姬（定稿）.png')
        self.assertEqual(rows['a1']['pc_file_id'],'drive:'+sha256(('01_角色创作档案/'+self.new+'/001蔡文姬（定稿）.png').encode()).hexdigest())
        self.assertEqual((rows['a2']['cloud_path'],rows['a2']['pc_file_id']),(head+self.new+'/1.psd/001蔡文姬.psd','gdrive:77'))
        self.assertEqual(rows['a3']['cloud_path'],head+self.new+'/3.交付物件/已不在.png','a file that is not on the Drive just now moves with its directory all the same')
        self.assertIn('/水浒传108将/',rows['a4']['cloud_path']);self.assertIn('04x',rows['a5']['cloud_path'])
        self.assertFalse(any('/01_角色创作档案/三国志/' in a['cloud_path'] for a in self.cloud.rows['assets']),'no 三国志 series is left in the index')
        # Sessions about her are filed to the role where it is now, and the commission is told by its directory.
        from desktop import contribution_auto,history
        catalog=history.Catalog(dict(projects=self.cloud.rows['projects'],characters=[dict(id='c',project_id='p2',name='蔡文姬',code='001',aliases=[])]))
        self.assertEqual(contribution_auto.targets(root,catalog)[('商业约稿','蔡文姬')],self.new)
        self.assertIn(('商业约稿','貂蝉',('貂蟬',)),catalog.roles.values(),'the built-in names stay with the directory that holds them')
        self.assertTrue(self.stages.contract(root,self.new))
        # Done once: nothing is left to do, and doing the index again changes nothing.
        self.assertEqual(rename.unfinished(root,self.snapshot()),[])
        self.assertEqual(rename.database(self.cloud,root,'三国志','商业约稿'),(0,0))
        # A new private series under the old name later is itself, not the commission.
        (root/'01_角色创作档案'/'三国志'/'002貂蝉').mkdir(parents=True)
        self.assertEqual((drive.renames(root,fresh=True),drive.current(root,'三国志/002貂蝉')),({},'三国志/002貂蝉'))

    def test_a_rename_that_cannot_be_done_changes_nothing_and_an_unfinished_index_is_taken_up_again(self):
        rename,root=self.rename,self.root
        before=self.inside(root/'01_角色创作档案')
        (root/'01_角色创作档案'/'约稿').mkdir()
        self.assertIsNone(rename.proposal(root),'a directory for commissions is there already: nothing is proposed')
        with self.assertRaisesRegex(ValueError,'已经有'):drive.rename_series(root,'三国志','约稿')
        with self.assertRaisesRegex(ValueError,'找不到'):drive.rename_series(root,'封神榜','商业约稿')
        for bad in ('a/b','..','三国志'):
            with self.assertRaises(ValueError):drive.rename_series(root,'三国志',bad)
        (root/'01_角色创作档案'/'约稿').rmdir()
        self.assertEqual((self.inside(root/'01_角色创作档案'),drive.renames(root,fresh=True)),(before,{}))
        # No network while the directory is renamed: the links follow at once, the index the next time.
        old=self.snapshot();self.cloud.fail=True
        report=rename.run(root,self.cloud,'三国志','商业约稿')
        self.assertIn('下次打开时会自动继续',report['database'])
        self.assertEqual([d['role'] for d in self.c.links(root,'owner')],[self.new])
        self.assertEqual(rename.unfinished(root,old),[('三国志','商业约稿')])
        self.cloud.fail=False
        # Another computer indexed one file under its new path in the meantime: that row stands, the old one stays.
        taken='drive:'+sha256(('01_角色创作档案/'+self.new+'/001蔡文姬（定稿）.png').encode()).hexdigest()
        self.cloud.rows['assets'].append(dict(id='a9',owner='o',cloud_path='/ArtArchiveData/ArtArchive/01_角色创作档案/'+self.new+'/001蔡文姬（定稿）.png',pc_file_id=taken,bytes=1))
        self.assertEqual(rename.database(self.cloud,root,'三国志','商业约稿'),(2,1))
        self.assertEqual([p['name'] for p in self.cloud.rows['projects']],['水浒传108将','商业约稿'])
        # A computer that remembers a commission source under the old name files it where the role is now.
        self.assertEqual(self.offered(True)[:2],(['正在把索引指向新的目录名…'],[]),'the one row left is tried once a start; she is never asked')
        from desktop import commission
        from unittest.mock import patch
        store=SimpleNamespace(get=lambda key,default=None:dict(role=['三国志','001','蔡文姬'],files={}))
        with patch.object(commission.drive,'locate',return_value=root),patch.object(commission,'profile_key',return_value='k'):
            self.assertEqual(commission.remembered(SimpleNamespace(store=store),'link')['role'],['商业约稿','001','蔡文姬'])


@unittest.skipUnless(__import__('os').name=='nt','dropping files from Explorer is a Windows matter')
class DroppedPicture(unittest.TestCase):
    def test_a_file_dropped_on_a_stage_arrives_with_its_whole_path(self):
        import ctypes,tkinter as tk
        from ctypes import wintypes
        from desktop import drops
        root=tk.Tk();self.addCleanup(root.destroy)
        canvas=tk.Canvas(root,width=200,height=200);canvas.pack();root.update()
        got=[]
        self.assertTrue(drops.accept(canvas,got.append))
        names=['C:\\Users\\画师\\Downloads\\ChatGPT Image 武松.png','D:\\导出\\二稿.jpg']
        text=('\0'.join(names)+'\0\0').encode('utf-16-le')
        head=(20).to_bytes(4,'little')+bytes(12)+(1).to_bytes(4,'little')            # DROPFILES: the list follows, as wide text
        kernel=ctypes.WinDLL('kernel32');user=ctypes.WinDLL('user32')
        kernel.GlobalAlloc.restype=kernel.GlobalLock.restype=ctypes.c_void_p
        kernel.GlobalAlloc.argtypes=(wintypes.UINT,ctypes.c_size_t)
        kernel.GlobalLock.argtypes=kernel.GlobalUnlock.argtypes=(ctypes.c_void_p,)
        user.SendMessageW.argtypes=(wintypes.HWND,wintypes.UINT,ctypes.c_void_p,ctypes.c_void_p)
        block=kernel.GlobalAlloc(0x42,len(head)+len(text))
        ctypes.memmove(kernel.GlobalLock(block),head+text,len(head)+len(text));kernel.GlobalUnlock(block)
        user.SendMessageW(canvas.winfo_id(),drops.WM_DROPFILES,block,None)
        for _ in range(50):
            root.update()
            if got:break
            root.after(20)
        self.assertEqual(got,[names])
        canvas.event_generate('<Configure>');root.update()          # every other message still reaches the widget
