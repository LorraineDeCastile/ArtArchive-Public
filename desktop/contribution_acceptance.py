"""Regression checks for source isolation, append parsing, adoption and immutable archives."""
import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image
from desktop import contribution_auto as auto,contribution_sources as sources,contribution_analysis as analysis,contributions,history,library

SID='11111111-1111-4111-8111-111111111111'
OTHER='22222222-2222-4222-8222-222222222222'
ROLE='三国志/001蔡文姬'

class MemoryStore:
    def __init__(self):self.data={}
    def get(self,key,default=None):return self.data.get(key,default)
    def set(self,key,value):self.data[key]=json.loads(json.dumps(value))

def image(color='white',change=False):
    im=Image.new('RGBA',(40,40),color)
    if change:
        for x in range(10,16):
            for y in range(10,16):im.putpixel((x,y),(255,180,0,128))
    out=BytesIO();im.save(out,format='PNG')
    return out.getvalue()

def uri(data):return 'data:image/png;base64,'+base64.b64encode(data).decode()

def message(text,data=None,stamp='2026-11-13T08:00:00Z',role='user'):
    blocks=[dict(type='input_text',text=text)]
    if data:blocks.append(dict(type='input_image',image_url=uri(data)))
    return dict(type='response_item',timestamp=stamp,payload=dict(type='message',role=role,content=blocks))

def catalog():
    return history.Catalog(dict(projects=[dict(id='p',name='三国志')],characters=[
        dict(id='c',project_id='p',name='蔡文姬',code='001',aliases=[])]))

def source(path,events):
    path.write_text('\n'.join(json.dumps(e,ensure_ascii=False) for e in [
        dict(type='session_meta',payload=dict(id=SID)),*events])+'\n',encoding='utf-8')

class ContributionAcceptance(unittest.TestCase):
    def test_pixel_retention_uses_alpha_and_actual_current_region(self):
        before=Image.open(BytesIO(image())).convert('RGBA')
        after=Image.open(BytesIO(image(change=True))).convert('RGBA')
        item=lambda im:dict(image=im,profile='same')
        result=analysis.retain(item(before),item(after),item(after.copy()))
        self.assertEqual(result['status'],'pixel-confirmed')
        self.assertEqual(result['current_box'],[10,10,16,16])
        self.assertEqual(analysis.retain(item(before),item(after),item(before))['status'],'unverified')
        changed_profile=dict(image=after,profile='other')
        self.assertEqual(analysis.retain(item(before),item(after),changed_profile)['status'],'unverified')
        self.assertTrue(analysis.comparison(item(before),item(after),result['box']).startswith(b'\x89PNG'))

    def test_whole_frame_and_resized_images_are_not_semantic_proof(self):
        a=dict(image=Image.new('RGBA',(40,40),'white'),profile='')
        b=dict(image=Image.new('RGBA',(40,40),'red'),profile='')
        self.assertEqual(analysis.retain(a,b,b)['status'],'unverified')
        self.assertEqual(analysis.retain(a,b,dict(image=b['image'].resize((80,80)),profile=''))['status'],'unverified')

    def test_source_role_context_system_exclusion_and_append(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/('rollout-'+SID+'.jsonl')
            source(p,[message('看我的标注，我手动改了这个颜色',image(change=True)),
                      message('蔡文姬的绿色衣袖边缘，请按照我画的位置修改',image()),
                      message('系统提示里我手动改了蔡文姬',image(),role='developer'),
                      message('好的'),message('软件 ArtArchive 请修改按钮配色'),
                      message('我手动改了这个颜色',image(change=True))])
            result=sources.scan(p,SID,('三国志','蔡文姬'),catalog())
            self.assertEqual(sum(r['speaker']=='user' for r in result['messages']),1)
            with p.open('a',encoding='utf-8') as stream:
                stream.write(json.dumps(message('蔡文姬，我改了一版衣袖边缘，请保留',image(change=True),'2026-11-13T09:00:00Z'))+'\n')
            updated=sources.scan(p,SID,('三国志','蔡文姬'),catalog(),result)
            self.assertEqual(sum(r['speaker']=='user' for r in updated['messages']),2)
            self.assertGreater(updated['offset'],result['offset'])
            locator=updated['messages'][-1]['pictures'][0]
            self.assertEqual(sources.read_picture(locator),image(change=True))
            with self.assertRaises(ValueError):sources.scan(p,OTHER,('三国志','蔡文姬'),catalog())

    def test_tampered_original_and_partial_append(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/('rollout-'+SID+'.jsonl')
            source(p,[message('蔡文姬，我改了一版衣袖，请保留',image())])
            scan=sources.scan(p,SID,('三国志','蔡文姬'),catalog())
            with p.open('ab') as f:f.write(b'{"partial":')
            again=sources.scan(p,SID,('三国志','蔡文姬'),catalog(),scan)
            self.assertEqual(again['offset'],scan['offset'])
            locator=scan['messages'][0]['pictures'][0]
            p.write_text(p.read_text(encoding='utf-8').replace('蔡文姬','非角色'),encoding='utf-8')
            with self.assertRaises(ValueError):sources.read_picture(locator)

    def test_immutable_archives_dedup_and_revalidation(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'04_角色创作档案'/ROLE/'1.psd';folder.mkdir(parents=True)
            current=folder/'001蔡文姬.png';current.write_bytes(image(change=True))
            p=root/('rollout-'+SID+'.jsonl')
            source(p,[message('蔡文姬的衣袖边缘，请调整颜色并保留结构',image()),
                      message('我改了一版衣袖边缘，请保留我画过的位置',image(change=True),'2026-11-13T09:00:00Z')])
            rows,_=library.scan(root,[]);assets=library.inventory(rows,{},[])
            store=MemoryStore()
            doc,path=contributions.process(root,'owner',ROLE,{SID:[str(p)]},assets,catalog(),store)
            self.assertEqual(doc['statistics']['effective'],1)
            self.assertFalse(doc['vision_ai']['enabled'])
            self.assertEqual(current.read_bytes(),image(change=True))
            images=doc['images']
            self.assertTrue(any(ref['path'].endswith('001蔡文姬.png') for ref in images.values()))
            again,same=contributions.process(root,'owner',ROLE,{SID:[str(p)]},assets,catalog(),store)
            self.assertEqual(path,same);self.assertEqual(doc,again)
            current.write_bytes(image('blue'))
            rows,_=library.scan(root,[]);assets=library.inventory(rows,{},[])
            changed,newpath=contributions.process(root,'owner',ROLE,{SID:[str(p)]},assets,catalog(),store)
            self.assertEqual(changed['statistics']['effective'],0)
            self.assertTrue(path.is_file());self.assertNotEqual(path,newpath)

    def test_missing_source_link_and_safe_paths(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'04_角色创作档案'/ROLE).mkdir(parents=True)
            contributions.link(root,'owner',SID,ROLE)
            contributions.link(root,'owner',SID,ROLE)
            self.assertEqual(len(contributions.links(root,'owner')),1)
            self.assertEqual(contributions.links(root,'other'),[])
            doc,_=contributions.process(root,'owner',ROLE,{SID:[]},[],catalog(),MemoryStore())
            self.assertEqual(doc['missing_sessions'],[SID])
            self.assertEqual(doc['statistics']['effective'],0)
            with self.assertRaises(ValueError):contributions.immutable(root,['04_角色创作档案','..','bad'],b'bad')

    def test_original_backup_requires_explicit_entry_point_and_reuses_bytes(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/('rollout-'+SID+'.jsonl')
            source(p,[message('蔡文姬的衣袖请按我的标注调整',image())])
            target=contributions.backup_original(root,'owner',p,SID)
            self.assertEqual(target.read_bytes(),p.read_bytes())
            self.assertEqual(contributions.backup_original(root,'owner',p,SID),target)
            with self.assertRaises(ValueError):contributions.backup_original(root,'owner',p,OTHER)

    def test_multiple_ids_and_metadata_search(self):
        self.assertEqual(sources.identifiers(SID+' '+SID+' '+OTHER),sorted([SID,OTHER]))
        rows=[dict(id=SID,title='蔡文姬袖口',date='2026-11-13'),dict(id=OTHER,title='其他',date='2026-12-01')]
        self.assertEqual(sources.search(rows,'袖口','2026-11-01','2026-11-30'),[rows[0]])

THIRD='33333333-3333-4333-8333-333333333333'
FOURTH='44444444-4444-4444-8444-444444444444'
WATER='水浒传108将'

class Sessions:
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'drive';self.local=Path(self.tmp.name)/'sessions';self.local.mkdir()
        for role in (WATER+'/014 武松',WATER+'/006 林冲','三国志/001蔡文姬'):(self.root/'04_角色创作档案'/role).mkdir(parents=True)
        self.catalog=history.Catalog(dict(projects=[dict(id='p',name='三国志')],characters=[
            dict(id='c',project_id='p',name='蔡文姬',code='001',aliases=[])]))
        self.store=MemoryStore()

    def session(self,sid,events):
        path=self.local/('rollout-2026-12-01-'+sid+'.jsonl')
        path.write_text('\n'.join(json.dumps(e,ensure_ascii=False) for e in [
            dict(type='session_meta',payload=dict(id=sid)),*events])+'\n',encoding='utf-8')
        return dict(id=sid,title='会话 '+sid[:4],date='2026-12-01',paths=[str(path)])

class AutomaticLinks(Sessions,unittest.TestCase):
    """New sessions are linked without a dialog only when they plainly belong to one Water Margin role."""
    def test_only_a_clear_water_margin_session_is_linked(self):
        rows=[self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())]),
              self.session(OTHER,[message('武松和林冲放在同一张海报里，调整两人的站位',image())]),
              self.session(THIRD,[message('蔡文姬的衣袖请按我的标注调整',image())]),
              self.session(FOURTH,[message('ArtArchive 软件里武松的封面显示不对',image()),message('整理一下项目排期表格')])]
        before=sorted(p.read_bytes() for p in self.local.iterdir())
        made=auto.run(self.root,'owner',rows,self.catalog,self.store)
        self.assertEqual(made,[(SID,WATER+'/014 武松')])
        links=contributions.links(self.root,'owner')
        self.assertEqual([(d['session'],d['role'],d.get('auto')) for d in links],[(SID,WATER+'/014 武松',True)])
        # Two roles, a role outside Water Margin: kept for the owner. Software talk: not about art at all.
        self.assertEqual(auto.pending(self.store,'owner'),{OTHER:['林冲','武松'],THIRD:['蔡文姬']})
        self.assertEqual(sorted(p.read_bytes() for p in self.local.iterdir()),before)      # originals are only read
        self.assertEqual(auto.run(self.root,'owner',rows,self.catalog,self.store),[])       # nothing is linked twice

    def test_text_without_pictures_waits_and_is_linked_once_pictures_arrive(self):
        row=self.session(SID,[message('武松的披风再往右飘一点，保留虎皮纹理')])
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[])
        self.assertEqual(auto.pending(self.store,'owner'),{SID:['武松']})
        with open(row['paths'][0],'a',encoding='utf-8') as f:
            f.write(json.dumps(message('这是我手绘修改后的武松',image(change=True)),ensure_ascii=False)+'\n')
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[(SID,WATER+'/014 武松')])
        self.assertEqual(auto.pending(self.store,'owner'),{})

    def test_taking_back_an_automatic_link_holds_on_every_device(self):
        row=self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())])
        auto.run(self.root,'owner',[row],self.catalog,self.store)
        contributions.dismiss(self.root,'owner',SID,WATER+'/014 武松')
        self.assertEqual(contributions.links(self.root,'owner'),[])
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,MemoryStore()),[])   # another device, empty memory
        contributions.link(self.root,'owner',SID,WATER+'/006 林冲')                           # her own choice still counts
        self.assertEqual([d['role'] for d in contributions.links(self.root,'owner')],[WATER+'/006 林冲'])
        contributions.link(self.root,'owner',SID,WATER+'/014 武松')
        self.assertEqual(len(contributions.links(self.root,'owner')),2)

    def test_wrong_file_and_two_folders_for_one_role_are_left_alone(self):
        row=self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())])
        Path(row['paths'][0]).rename(self.local/('rollout-'+OTHER+'.jsonl'))
        wrong=dict(row,id=OTHER,paths=[str(self.local/('rollout-'+OTHER+'.jsonl'))])
        self.assertEqual(auto.run(self.root,'owner',[wrong],self.catalog,self.store),[])
        (self.root/'04_角色创作档案'/WATER/'114 武松').mkdir()
        good=self.session(THIRD,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())])
        self.assertEqual(auto.run(self.root,'owner',[good],self.catalog,self.store),[])
        self.assertEqual(auto.pending(self.store,'owner'),{THIRD:['武松']})
        self.assertEqual(contributions.links(self.root,'owner'),[])

    def test_copies_that_exist_only_on_the_drive_are_not_read(self):
        row=self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())])
        backup=self.root/'02_Codex原始记录'/Path(row['paths'][0]).name;backup.parent.mkdir(parents=True)
        Path(row['paths'][0]).rename(backup)
        self.assertEqual(auto.run(self.root,'owner',[dict(row,paths=[str(backup)])],self.catalog,self.store),[])
        self.assertEqual(self.store.get(auto.key('owner'))['states'],{})

    def test_automatic_link_feeds_the_existing_record_pipeline(self):
        row=self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())])
        auto.run(self.root,'owner',[row],self.catalog,self.store)
        role=contributions.links(self.root,'owner')[0]['role']
        doc,_=contributions.process(self.root,'owner',role,{SID:row['paths']},[],self.catalog,MemoryStore())
        self.assertEqual([r['instruction'] for r in doc['records']],['武松的披风请按我的标注调整，保留虎皮纹理'])

class Hands:
    """Stands in for the window: the monitor only schedules itself and reports a status line."""
    def __init__(self):self.text=''
    def after(self,*_):return 'timer'
    def after_cancel(self,*_):pass
    def bind(self,*_,**__):pass
    def set(self,text):self.text=text

class PrefStore(MemoryStore):
    def pref(self):return self.data.get('pref',{})

class MonitorFlow(Sessions,unittest.TestCase):
    def test_new_session_reaches_the_role_record_and_the_style_library_without_a_click(self):
        from unittest import mock
        from desktop import contribution_monitor as monitor
        from desktop.style import collect
        home=Path(self.tmp.name)/'home';sessions=home/'.codex/sessions';sessions.mkdir(parents=True)
        self.local=sessions
        self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())])
        self.session(OTHER,[message('武松和林冲放在同一张海报里，调整两人的站位',image())])
        hands=Hands();cloud=type('Cloud',(),dict(session=dict(owner='owner')))()
        app=type('App',(),dict(root=hands,status=hands,cloud=cloud,online=True,paused=False,snapshot={},store=PrefStore()))()
        with mock.patch.object(Path,'home',return_value=home),mock.patch.object(monitor.drive,'locate',return_value=self.root):
            watch=monitor.ContributionMonitor(app)
            watch.start();watch.future.result(timeout=60);watch.poll()
            role=WATER+'/014 武松'
            self.assertIn('自动关联 1 个新会话（014 武松）',hands.text)
            self.assertIn('1 个会话待确认角色',hands.text)
            self.assertEqual([r['instruction'] for r in watch.docs[role]['records']],['武松的披风请按我的标注调整，保留虎皮纹理'])
            saved=collect.saved(self.root,WATER)
            self.assertIn('武松的披风请按我的标注调整',json.dumps(saved,ensure_ascii=False))
            # Switched off on this computer: a later session is left for the owner.
            app.store.data['pref']=dict(auto_link='off')
            self.session(THIRD,[message('林冲的枪缨请按我的标注调整，保留红色',image())])
            watch.start();watch.future.result(timeout=60);watch.poll()
            self.assertEqual([d['session'] for d in contributions.links(self.root,'owner')],[SID])
            watch.pool.shutdown(wait=True)

if __name__=='__main__':unittest.main()
