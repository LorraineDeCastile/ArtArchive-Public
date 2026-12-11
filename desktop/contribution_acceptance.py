"""Regression checks for source isolation, append parsing, adoption and immutable archives."""
import base64
from datetime import datetime,timedelta,timezone
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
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
        self.catalog=history.Catalog(dict(projects=[dict(id='p',name='三国志'),dict(id='q',name='封神榜')],characters=[
            dict(id='c',project_id='p',name='蔡文姬',code='001',aliases=[]),dict(id='d',project_id='q',name='哪吒',code='001',aliases=[])]))
        self.store=MemoryStore()

    def session(self,sid,events):
        path=self.local/('rollout-2026-12-01-'+sid+'.jsonl')
        path.write_text('\n'.join(json.dumps(e,ensure_ascii=False) for e in [
            dict(type='session_meta',payload=dict(id=sid)),*events])+'\n',encoding='utf-8')
        return dict(id=sid,title='会话 '+sid[:4],date='2026-12-01',paths=[str(path)])

class AutomaticLinks(Sessions,unittest.TestCase):
    """Sessions are filed without a dialog, part by part, under the Water Margin and Three Kingdoms roles made in them."""
    def test_each_session_is_linked_to_the_role_made_in_it(self):
        rows=[self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())]),
              self.session(OTHER,[message('武松和林冲放在同一张海报里，调整两人的站位',image())]),
              self.session(THIRD,[message('蔡文姬的衣袖请按我的标注调整',image())]),
              self.session(FOURTH,[message('ArtArchive 软件里武松的封面显示不对',image()),message('整理一下项目排期表格')])]
        before=sorted(p.read_bytes() for p in self.local.iterdir())
        made=auto.run(self.root,'owner',rows,self.catalog,self.store)
        self.assertEqual(made,[(SID,WATER+'/014 武松'),(THIRD,'三国志/001蔡文姬')],'Water Margin and Three Kingdoms alike')
        links=contributions.links(self.root,'owner')
        self.assertEqual(sorted((d['session'],d['role'],d.get('auto')) for d in links),
                         [(SID,WATER+'/014 武松',True),(THIRD,'三国志/001蔡文姬',True)])
        # A request about two roles at once belongs to neither; software talk is not about art at all. Nobody is asked.
        self.assertEqual(auto.pending(self.store,'owner'),{})
        self.assertEqual(sorted(p.read_bytes() for p in self.local.iterdir()),before)      # originals are only read
        self.assertEqual(auto.run(self.root,'owner',rows,self.catalog,self.store),[])       # nothing is linked twice

    def test_one_window_with_several_roles_is_filed_part_by_part(self):
        row=self.session(SID,[
            message('武松的披风请按我的标注调整，保留虎皮纹理',image(),stamp='2026-11-13T08:00:00Z'),
            message('披风的边缘再破损一点，保留虎皮的纹理走向',image('red'),stamp='2026-11-13T08:10:00Z'),
            message('现在做林冲，盔甲参考武松的磨损质感，不要太新',image('blue'),stamp='2026-11-13T08:20:00Z'),
            message('枪缨改成暗红色，枪杆的走向保持不变',image('green'),stamp='2026-11-13T08:30:00Z'),
            message('回到武松，把戒刀再放大一点，不要挡住脸部',image('yellow'),stamp='2026-11-13T08:40:00Z')])
        made=auto.run(self.root,'owner',[row],self.catalog,self.store)
        self.assertEqual(sorted(made),[(SID,WATER+'/006 林冲'),(SID,WATER+'/014 武松')],'both roles made in this window')
        said={}
        for _,role in made:
            doc,_=contributions.process(self.root,'owner',role,{SID:row['paths']},[],self.catalog,MemoryStore())
            said[role.split(' ')[-1]]=[r['instruction'] for r in doc['records']]
        self.assertEqual(said['武松'],['武松的披风请按我的标注调整，保留虎皮纹理','披风的边缘再破损一点，保留虎皮的纹理走向',
                                     '回到武松，把戒刀再放大一点，不要挡住脸部'],'her words go to the role they were about')
        self.assertEqual(said['林冲'],['现在做林冲，盔甲参考武松的磨损质感，不要太新','枪缨改成暗红色，枪杆的走向保持不变'],
                         'the role only referred to receives nothing of it')

    def test_a_role_only_referred_to_is_not_linked(self):
        row=self.session(SID,[message('林冲的盔甲参考武松的磨损质感，不要太新',image()),
                              message('整体像鲁智深那样粗犷一点，保留枪缨',image('red'))])
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[(SID,WATER+'/006 林冲')])
        focus,follow=sources.focus,sources.follow
        self.assertEqual(focus('鲁智深的禅杖换成和武松戒刀同一套金属质感','',['鲁智深','武松']),(['鲁智深'],['武松']))
        self.assertEqual(focus('武松和林冲放在同一张海报里','',['武松','林冲']),(['武松','林冲'],[]))
        self.assertEqual(focus('不要像林冲那么瘦','',['林冲']),([],['林冲']))
        self.assertEqual(focus('武松的披风参考武松旧版的虎皮纹理','',['武松']),(['武松'],[]),'named in its own right as well')
        self.assertEqual(focus('按这张图的配色做林冲','C:/档案/014 武松/定稿.png',['林冲','武松']),(['林冲'],['武松']),
                         'an attached picture of another role is a reference when the words name the role')
        self.assertEqual(focus('按我的标注调整','C:/档案/014 武松/定稿.png',['武松']),(['武松'],[]))
        self.assertEqual([follow(None,['甲']),follow('甲',['甲','乙']),follow('甲',['乙','丙']),follow('甲',[]),follow('甲',['乙'])],
                         ['甲','甲',None,'甲','乙'])

    def test_a_picture_counts_only_for_the_role_whose_part_it_is_in(self):
        rows=[self.session(SID,[message('武松的披风再往右飘一点，保留虎皮纹理'),            # words only
                                message('现在做林冲，枪缨改成暗红色',image())]),
              self.session(OTHER,[message('武松的戒刀再加宽一点，保留磨损'),
                                  message('ArtArchive 软件的缩略图不显示了'),               # ends the part
                                  message('这张再亮一点',image())])]
        self.assertEqual(auto.run(self.root,'owner',rows,self.catalog,self.store),[(SID,WATER+'/006 林冲')])

    def test_a_linked_session_is_read_on_and_a_later_role_is_added(self):
        row=self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image())])
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[(SID,WATER+'/014 武松')])
        with open(row['paths'][0],'a',encoding='utf-8') as f:
            f.write(json.dumps(message('披风再往右飘一点，保留虎皮纹理',image('red')),ensure_ascii=False)+'\n')
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[],'more of the same role: nothing new to link')
        with open(row['paths'][0],'a',encoding='utf-8') as f:
            f.write(json.dumps(message('现在做林冲，枪缨改成暗红色',image('blue')),ensure_ascii=False)+'\n')
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[(SID,WATER+'/006 林冲')])
        self.assertEqual(len(contributions.links(self.root,'owner')),2)
        # A session she linked by hand is read on in the same way.
        hand=self.session(OTHER,[message('蔡文姬的衣袖请按我的标注调整',image())])
        contributions.link(self.root,'owner',OTHER,'三国志/001蔡文姬')
        with open(hand['paths'][0],'a',encoding='utf-8') as f:
            f.write(json.dumps(message('接着做武松，戒刀再放大一点',image('blue')),ensure_ascii=False)+'\n')
        self.assertEqual(auto.run(self.root,'owner',[row,hand],self.catalog,MemoryStore()),[(OTHER,WATER+'/014 武松')])

    def test_text_without_pictures_is_not_asked_about_and_is_linked_once_pictures_arrive(self):
        row=self.session(SID,[message('武松的披风再往右飘一点，保留虎皮纹理')])
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[])
        self.assertEqual(auto.pending(self.store,'owner'),{},'no picture yet: not an art session, nothing to confirm')
        with open(row['paths'][0],'a',encoding='utf-8') as f:
            f.write(json.dumps(message('这是我手绘修改后的武松',image(change=True)),ensure_ascii=False)+'\n')
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[(SID,WATER+'/014 武松')])
        self.assertEqual(auto.pending(self.store,'owner'),{})

    def test_only_a_role_that_cannot_be_placed_waits_for_the_owner(self):
        (self.root/'04_角色创作档案'/'封神榜'/'001哪吒').mkdir(parents=True)
        (self.root/'04_角色创作档案'/WATER/'114 武松').mkdir()
        rows=[self.session(SID,[message('ArtArchive 软件的备份目录整理一下'),message('云端归档的文件夹再核对'),
                                message('顺便看看林冲',image())]),                          # mostly software and filing
              self.session(OTHER,[message('哪吒的混天绫请按我的标注调整',image('white')),
                                  message('混天绫再长一点，保留飘动的走向',image('red'))]),   # a series that is not filed unasked
              self.session(THIRD,[message('今天天气不错，帮我写一封邮件',image())]),              # names no role
              self.session(FOURTH,[message('武松的披风请按我的标注调整',image())])]            # two folders for this role
        rows[1]['date']='2026-12-02';rows[3]['date']='2026-12-05'
        self.assertEqual(auto.run(self.root,'owner',rows,self.catalog,self.store),[])
        self.assertEqual(auto.pending(self.store,'owner'),{OTHER:['哪吒'],FOURTH:['武松']})
        cards=auto.waiting(self.store,'owner',self.root,self.catalog,rows)
        self.assertEqual([c['session'] for c in cards],[FOURTH,OTHER],'newest first')
        self.assertEqual(cards[0]['roles'],[WATER+'/014 武松',WATER+'/114 武松'])
        other=cards[1]
        self.assertEqual((other['people'],other['roles']),(['哪吒'],['封神榜/001哪吒']))
        self.assertEqual(other['summary'],'哪吒的混天绫请按我的标注调整','her first request about that role')
        self.assertEqual(sources.read_picture(other['picture']),image('red'),'the newest picture of that part')
        from desktop.contribution_dialog import card_text
        heading,said=card_text(other)
        self.assertEqual((heading,said),('提到 哪吒','2026-12-02　哪吒的混天绫请按我的标注调整'))
        self.assertNotIn(OTHER[:8],heading+said,'no session ID on the card')
        # She says one is not to be filed, files the other: neither comes back, here or after the next check.
        auto.settle(self.store,'owner',FOURTH,ignored=True)
        contributions.link(self.root,'owner',OTHER,'封神榜/001哪吒');auto.settle(self.store,'owner',OTHER)
        self.assertEqual(auto.waiting(self.store,'owner',self.root,self.catalog,rows),[])
        with open(rows[3]['paths'][0],'a',encoding='utf-8') as f:
            f.write(json.dumps(message('武松的戒刀也改一下',image()),ensure_ascii=False)+'\n')
            f.write(json.dumps(message('现在做林冲，枪缨改成暗红色',image('blue')),ensure_ascii=False)+'\n')
        made=auto.run(self.root,'owner',rows,self.catalog,self.store)
        self.assertEqual(made,[(FOURTH,WATER+'/006 林冲')],'another role made later in that window is still filed')
        self.assertEqual(auto.pending(self.store,'owner'),{})

    def test_art_whose_role_cannot_be_told_is_kept_and_neither_filed_nor_asked_about(self):
        events=[message('把盔甲的金属质感画得更旧一些，保留磨损',image()),                # no role named
                message('武松和林冲的站姿都调整一下，重心放低',image('red')),              # two at once: whose part is it?
                message('ArtArchive 软件今天打不开'),message('好的')]                    # not art: not kept at all
        row=self.session(SID,events)
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[])
        state=self.store.get(auto.key('owner'))['states'][SID]
        self.assertEqual([(part['text'],part['picture'],[n.split('/')[1] for n in part['names']]) for part in state['loose']],
                         [('把盔甲的金属质感画得更旧一些，保留磨损',True,[]),('武松和林冲的站姿都调整一下，重心放低',True,['林冲','武松'])])
        self.assertEqual((auto.unplaced(self.store,'owner'),auto.pending(self.store,'owner'),contributions.links(self.root,'owner')),(2,{},[]),
                         'kept as it is: no link is guessed and she is not asked')
        # The session goes on with one role: that part is filed, what could not be placed stays kept.
        row=self.session(SID,[*events,message('接着做武松，披风请按我的标注调整，保留虎皮纹理',image('blue'))])
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[(SID,WATER+'/014 武松')])
        self.assertEqual(auto.unplaced(self.store,'owner'),2)

    def test_what_an_earlier_version_kept_waiting_is_judged_again(self):
        row=self.session(SID,[message('武松的披风再往右飘一点，保留虎皮纹理')])
        stat=Path(row['paths'][0]).stat()
        self.store.set(auto.key('owner'),dict(notes={SID:['武松']},states={SID:dict(
            format=1,size=stat.st_size,stamp=stat.st_mtime_ns,offset=stat.st_size,names={WATER+'/武松':1},noise=0,pictures=False)}))
        auto.run(self.root,'owner',[row],self.catalog,self.store)
        self.assertEqual(auto.pending(self.store,'owner'),{},'0.6.1 kept sessions without pictures waiting; they are dropped')

    def test_a_role_without_a_folder_is_not_asked_about(self):
        import shutil
        shutil.rmtree(self.root/'04_角色创作档案'/'三国志')
        row=self.session(SID,[message('蔡文姬的衣袖请按我的标注调整',image())])
        auto.run(self.root,'owner',[row],self.catalog,self.store)
        self.assertEqual(auto.waiting(self.store,'owner',self.root,self.catalog,[row]),[],'nowhere to file it yet')
        (self.root/'04_角色创作档案'/'三国志'/'001蔡文姬').mkdir(parents=True)
        self.assertEqual(auto.run(self.root,'owner',[row],self.catalog,self.store),[(SID,'三国志/001蔡文姬')],'filed once its folder exists')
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

class ImportedSession(Sessions,unittest.TestCase):
    """A session the owner names by its ID or title is taken in whole: the roles made in it and what she said of the
    whole series are found for her, from her own words only."""
    def setUp(self):
        super().setUp()
        self.row=self.session(SID,[
            message('ArtArchive 软件的登录页面打不开'),message('整理一下项目排期表格'),message('ArtArchive 的 API 权限怎么设置'),
            message('ArtArchive 软件的封面显示不对'),message('ArtArchive 软件再检查一次'),
            message('分析一下这张图片的美术优缺点',image()),
            message('建议所有角色都改成卡通渲染，统一加上金色粒子特效，不要保留皱纹',role='assistant'),
            message('这个系列统一用电影感的写实光影，不要卡通化',stamp='2026-10-01T08:00:00Z'),
            message('武松的眼神要更凶狠，五官再立体一些，按我的要求修改',stamp='2026-10-01T08:10:00Z'),
            message('披风的边缘再破损一点，保留虎皮的纹理走向',stamp='2026-10-01T08:20:00Z'),
            message('以后所有角色的皮肤都要保留风霜和皱纹，不要磨皮',stamp='2026-10-01T08:30:00Z'),
            message('接着做蔡文姬，衣袖按我的要求调整，保留飘动的走向',stamp='2026-10-01T08:40:00Z'),
            message('好的')])
        self.row['title']='分析图片美术优缺点'
        self.general=['这个系列统一用电影感的写实光影，不要卡通化','以后所有角色的皮肤都要保留风霜和皱纹，不要磨皮']

    def test_roles_and_series_wide_words_are_found_without_her_choosing_anything(self):
        other=self.session(OTHER,[message('武松的披风请按我的标注调整',image())])
        before=sorted(p.read_bytes() for p in self.local.iterdir())
        # Left to itself the background check passes this session by: mostly software talk, and no pictures in the parts.
        self.assertEqual(auto.run(self.root,'owner',[self.row],self.catalog,self.store),[])
        self.assertEqual([r['id'] for r in auto.find([self.row,other],'  分析图片 ')],[SID],'a piece of the title is enough')
        self.assertEqual([r['id'] for r in auto.find([self.row,other],'会话是 '+OTHER.upper()+' 这个')],[OTHER],'or its ID')
        self.assertEqual(auto.find([self.row,other],'没有这个标题'),[])
        self.assertEqual([r['id'] for r in auto.find([other,self.row],'分析圖片美術優缺點')],[SID],'written in traditional characters')
        found=auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        self.assertEqual(found['roles'],[(WATER+'/014 武松',3),('三国志/001蔡文姬',1)])
        self.assertEqual(found['loose'],1,'the request to analyse a picture: kept, counted once, filed nowhere')
        self.assertEqual((found['general'],found['series'],found['waits'],found['elsewhere']),(2,WATER,[],[]))
        links=contributions.links(self.root,'owner')
        self.assertEqual(sorted((d['role'],d.get('auto')) for d in links),[('三国志/001蔡文姬',None),(WATER+'/014 武松',None)],
                         'linked as her own choice')
        kept=contributions.imported(self.root,'owner')[SID]
        self.assertEqual([s['text'] for s in kept['statements']],self.general)
        self.assertNotIn('金色粒子',json.dumps(kept,ensure_ascii=False),'what the AI proposed is never read as hers')
        self.assertEqual(sorted(p.read_bytes() for p in self.local.iterdir()),before)      # the original is only read
        # Her words about each role reach that role's record through the usual path.
        doc,_=contributions.process(self.root,'owner',WATER+'/014 武松',{SID:self.row['paths']},[],self.catalog,MemoryStore())
        self.assertEqual([r['instruction'] for r in doc['records']],['武松的眼神要更凶狠，五官再立体一些，按我的要求修改',
                                                                    '披风的边缘再破损一点，保留虎皮的纹理走向',
                                                                    '以后所有角色的皮肤都要保留风霜和皱纹，不要磨皮'])
        # Importing twice adds nothing twice, and a later background check keeps what she chose.
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        self.assertEqual(auto.run(self.root,'owner',[self.row],self.catalog,self.store),[])
        self.assertEqual(len(contributions.links(self.root,'owner')),2)
        self.assertEqual(auto.pending(self.store,'owner'),{})

    def test_series_wide_words_become_series_rules_she_can_still_withdraw(self):
        from desktop.style import bible,brief,collect,rules
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        doc,_=collect.refresh(self.root,'owner',WATER)
        quotes={q['text']:q for q in bible.quotes_of(doc) if q['role']==WATER+'/'+contributions.GENERAL}
        self.assertEqual(sorted({q['message'] for q in quotes.values()}),sorted(s['id'] for s in contributions.imported(self.root,'owner')[SID]['statements']))
        self.assertEqual({q['adoption'] for q in quotes.values()},{'confirmed'},'importing the session is her confirmation of them')
        book=bible.build(doc)
        ruled=[r for chapter in book['chapters'] for r in chapter['rules'] if any(bible.general(q['role']) for q in r['quotes'])]
        self.assertTrue(ruled);self.assertEqual({(r['status'],r['scope']) for r in ruled},{('established','series')})
        told,_=brief.sync(self.root,WATER)
        self.assertIn('不要磨皮',json.dumps([e['text'] for e in told['experience']],ensure_ascii=False))
        self.assertIn('不要磨皮',json.dumps(brief.for_role(told,WATER+'/006 林冲')['rules'],ensure_ascii=False),'a series rule reaches every role')
        # One she withdraws stays withdrawn, also after the session is imported again.
        gone=next(q['message'] for text,q in quotes.items() if '电影感' in text)
        rules.set_confirmed(self.root,WATER,gone,False)
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        doc,_=collect.refresh(self.root,'owner',WATER)
        state={q['message']:q['adoption'] for q in bible.quotes_of(doc) if bible.general(q['role'])}
        self.assertEqual(state[gone],'unverified');self.assertEqual(sorted(state.values()).count('confirmed'),len(state)-1)

    def test_only_the_computer_that_holds_the_original_imports_and_every_computer_reads_the_result(self):
        from desktop.style import collect
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        away=dict(self.row,paths=[str(self.root/'07_Codex与创作会话'/'copy.jsonl')])
        with self.assertRaisesRegex(ValueError,'不在这台电脑上'):auto.adopt(self.root,'owner',away,self.catalog,MemoryStore())
        self.assertEqual([m['text'] for _,m in collect.general(self.root,'owner',WATER)],self.general)       # read from the Drive
        self.assertEqual(collect.general(self.root,'someone else',WATER),[])

    def test_what_she_is_told_names_roles_and_series_and_asks_for_nothing_else(self):
        from desktop.contribution_dialog import import_report
        (self.root/'04_角色创作档案'/WATER/'106 林冲').mkdir()                  # two folders: only this one waits for her
        row=self.session(OTHER,[message('林冲的盔甲按我的要求调整，保留磨损'),message('以后所有角色都要保留手绘笔触，不要抹平')])
        told=import_report(auto.adopt(self.root,'owner',row,self.catalog,self.store))
        self.assertIn('没有读到针对某个已建档角色的创作要求',told);self.assertIn('系列通用：1条',told);self.assertIn('林冲有多个目录',told)
        self.assertEqual(auto.pending(self.store,'owner'),{OTHER:['林冲']})
        told=import_report(auto.adopt(self.root,'owner',self.row,self.catalog,self.store))
        self.assertIn('武松（3段要求）、蔡文姬（1段要求）',told);self.assertIn('系列通用：2条',told)
        self.assertIn('创作记录只记你自己的发言',told);self.assertNotIn(SID,told)

AI=lambda text,stamp:message(text,stamp=stamp,role='assistant')

class WholeConversation(Sessions,unittest.TestCase):
    """One import, two readers. The creation record keeps the owner's own words, judgments and decisions and nothing
    the AI said. The style library reads the whole conversation and sorts what the AI said by her answer to it."""
    KNOWLEDGE='电影感写实的关键在于光影和虚实：主光方向统一，视觉中心的对比度最高，远景降低对比并适当虚化，材质的高光要按金属、皮革、布料分别控制。'
    AGREED='我的分析是这张图的面相缺少辨识度，五官的体积没有立起来，眼神偏平。可以加强眉弓和鼻梁的结构，让眼神更锋利，同时保留皮肤的皱纹和风霜感。'
    REFUSED='建议把构图改成人物居中、对称的正面视角，并在背景加入发光的金色粒子特效，这样画面更华丽，质感也更统一。'
    OPEN='建议后续可以尝试把披风的材质换成丝绸，增加高光和细节刻画，让布料的质感更精细。需要我直接生成一版吗？'
    def setUp(self):
        super().setUp()
        self.row=self.session(SID,[
            message('分析一下这张图片的美术优缺点',image(),stamp='2026-10-01T08:00:00Z'),
            AI(self.KNOWLEDGE,'2026-10-01T08:01:00Z'),
            message('武松的脸再看一下，现在的面相太普通了',stamp='2026-10-01T08:02:00Z'),
            AI(self.AGREED,'2026-10-01T08:03:00Z'),
            message('对，就按这个方向修改',stamp='2026-10-01T08:04:00Z'),
            AI('已经按要求生成了新的图片，文件保存在输出目录。','2026-10-01T08:05:00Z'),
            AI(self.REFUSED,'2026-10-01T08:06:00Z'),
            message('不要，这不是我想要的，太AI了',stamp='2026-10-01T08:07:00Z'),
            AI(self.OPEN,'2026-10-01T08:08:00Z'),
            message('武松的披风边缘再破损一点，保留虎皮的纹理走向',stamp='2026-10-01T08:09:00Z'),
            AI('ArtArchive 软件的 API 权限需要在设置里打开，构图和光影的设置项在高级设置页面，材质和质感的选项也在那里。','2026-10-01T08:10:00Z'),
            message('这版可以，定稿',stamp='2026-10-01T08:11:00Z')])
        self.row['title']='分析图片美术优缺点'

    def test_the_style_library_sorts_what_the_ai_said_by_her_answer(self):
        from desktop.style import brief,collect,material
        found=auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        self.assertEqual(found['dialogue'],dict(confirmed=1,knowledge=1,unverified=1,rejected=1))
        collect.refresh(self.root,'owner',WATER)
        doc=material.saved(self.root,WATER)
        by={item['state']:item for item in doc['items']}
        self.assertEqual({state:item['text'] for state,item in by.items()},
                         dict(confirmed=self.AGREED,knowledge=self.KNOWLEDGE,unverified=self.OPEN,rejected=self.REFUSED))
        self.assertEqual((by['confirmed']['reply'],by['confirmed']['role']),('对，就按这个方向修改','武松'))
        self.assertEqual(by['rejected']['reply'],'不要，这不是我想要的，太AI了')
        self.assertEqual(len(doc['items']),4,'a report of work done and software talk are not learning material')
        # What the AI said never becomes her words: no comment, no rule and no experience of hers comes from it.
        mine=json.dumps(collect.saved(self.root,WATER),ensure_ascii=False)
        for text in (self.KNOWLEDGE,self.AGREED,self.REFUSED,self.OPEN):self.assertNotIn(text[:20],mine)
        told,_=brief.sync(self.root,WATER)
        self.assertNotIn(self.KNOWLEDGE[:20],json.dumps([told['rules'],told['experience']],ensure_ascii=False))
        # An agent reads three headings, each under its own name; a suggestion she never answered is only counted.
        learned=told['material']
        self.assertEqual(([m['text'] for m in learned['confirmed']],[m['text'] for m in learned['knowledge']],
                          [m['text'] for m in learned['rejected']],learned['unverified']),([self.AGREED],[self.KNOWLEDGE],[self.REFUSED],1))
        self.assertEqual(brief.for_role(told,WATER+'/006 林冲')['material']['confirmed'],[],'said while making 武松: not 林冲\'s')
        self.assertEqual(len(brief.for_role(told,WATER+'/006 林冲')['material']['knowledge']),1,'said of no role: everyone\'s')
        # She can move an item that was sorted wrongly, and her sorting stays when the session is read again.
        material.decide(self.root,WATER,by['unverified']['id'],'rejected')
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        collect.refresh(self.root,'owner',WATER)
        again={item['id']:item for item in material.saved(self.root,WATER)['items']}
        self.assertEqual((again[by['unverified']['id']]['state'],again[by['unverified']['id']]['by_owner'],len(again)),('rejected',True,4))
        with self.assertRaises(ValueError):material.decide(self.root,WATER,by['unverified']['id'],'her-taste')

    def test_her_answer_decides_and_a_mixed_answer_decides_nothing(self):
        for reply,expected in (('对，就按这个方向修改','confirmed'),('好的','confirmed'),('分析得很好，以后都按这个来','confirmed'),
                               ('不要，这不是我想要的','rejected'),('不对','rejected'),('还是改回之前那版','rejected'),
                               ('可以，但是眼神不要太凶','') ,('好不好看要看整体',''),('武松的披风再破一点',''),('','')):
            self.assertEqual(auto.verdict(reply),expected,reply)

    def test_the_creation_record_holds_her_own_contribution_only(self):
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        role=WATER+'/014 武松'
        doc,_=contributions.process(self.root,'owner',role,{SID:self.row['paths']},[],self.catalog,MemoryStore())
        self.assertEqual([(r['instruction'],r['kind']) for r in doc['records']],[
            ('武松的脸再看一下，现在的面相太普通了','本人设计判断'),
            ('对，就按这个方向修改','本人设计指导'),
            ('不要，这不是我想要的，太AI了','本人设计指导'),
            ('武松的披风边缘再破损一点，保留虎皮的纹理走向','本人设计指导'),
            ('这版可以，定稿','本人采用决策')],'her judgments and her decision to adopt are hers; a plain question is not kept')
        whole=json.dumps(doc,ensure_ascii=False)
        for text in (self.KNOWLEDGE,self.AGREED,self.REFUSED,self.OPEN):self.assertNotIn(text[:20],whole)

    def test_a_session_imported_by_the_earlier_version_is_read_again_by_itself(self):
        from desktop.style import collect,material
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        memory=self.store.get(auto.key('owner'));memory['whole']=[SID];self.store.set(auto.key('owner'),memory)      # as 0.6.4 kept it
        for path in (self.root/'02_Codex原始记录'/'ArtArchive会话索引'/contributions.owner_key('owner')/'imported').iterdir():path.unlink()
        self.assertEqual(contributions.imported(self.root,'owner'),{})
        auto.run(self.root,'owner',[self.row],self.catalog,self.store)             # the background check: no click of hers
        self.assertEqual(len(contributions.imported(self.root,'owner')[SID]['dialogue']),4)
        self.assertEqual(self.store.get(auto.key('owner'))['whole'],{SID:auto.IMPORT})
        names=contributions.imported_names(self.root,'owner')
        auto.run(self.root,'owner',[self.row],self.catalog,self.store)
        self.assertEqual(contributions.imported_names(self.root,'owner'),names,'once is enough')
        collect.refresh(self.root,'owner',WATER)
        self.assertEqual(material.saved(self.root,WATER)['counts'],dict(confirmed=1,knowledge=1,unverified=1,rejected=1))

    def test_what_is_said_after_the_import_reaches_the_style_library_by_itself(self):
        """Her main session goes on after she imported it: the import is done once, the reading goes on."""
        from desktop.style import collect,material
        path=Path(self.row['paths'][0])
        path.write_text(path.read_text(encoding='utf-8')+json.dumps(AI(self.OPEN,'2026-10-01T08:12:00Z'),ensure_ascii=False)+'\n',encoding='utf-8')
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        files=lambda:sorted(p.name for p in (self.root/'02_Codex原始记录').rglob('*.json'))
        first=contributions.imported(self.root,'owner')[SID]
        open_id=first['dialogue'][-1]['id']
        self.assertEqual((first['dialogue'][-1]['state'],first['dialogue'][-1]['reply']),('unverified',''),'she has not answered it yet')
        self.assertEqual(auto.run(self.root,'owner',[self.row],self.catalog,self.store,now=1000),[])
        count=len(files())
        # She goes on in the same session: answers the open proposal, sets a rule for the series, turns a new idea down.
        more=[message('可以，就按这个方向',stamp='2026-10-02T08:00:00Z'),
              message('以后所有角色的盔甲都要保留磨损的质感，不要做新',stamp='2026-10-02T08:01:00Z'),
              AI('建议把所有角色的皮肤磨平，统一提高饱和度，再加上边缘光和发光特效，这样画面更干净，质感更统一。','2026-10-02T08:02:00Z'),
              message('不要，这不是我想要的，太AI了',stamp='2026-10-02T08:03:00Z'),
              AI(self.KNOWLEDGE.replace('电影感写实','厚涂'),'2026-10-02T08:04:00Z')]
        path.write_text(path.read_text(encoding='utf-8')+'\n'.join(json.dumps(e,ensure_ascii=False) for e in more)+'\n',encoding='utf-8')
        auto.run(self.root,'owner',[self.row],self.catalog,self.store,now=2000)
        self.assertEqual(len(files()),count,'held on this computer first: the Drive is not written at every check')
        auto.run(self.root,'owner',[self.row],self.catalog,self.store,now=2000+auto.HOLD)
        self.assertEqual(len(files()),count+1,'one small record for what was added')
        grown=contributions.imported(self.root,'owner')[SID]
        self.assertEqual([s['text'] for s in grown['statements']][-1],'以后所有角色的盔甲都要保留磨损的质感，不要做新')
        states={d['id']:(d['state'],d['reply']) for d in grown['dialogue']}
        self.assertEqual(states[open_id],('confirmed','可以，就按这个方向'),'her answer arrived later and is kept with what it answers')
        self.assertEqual([d['state'] for d in grown['dialogue']][len(first['dialogue']):],['rejected','knowledge'])
        self.assertEqual(len(grown['dialogue']),len(first['dialogue'])+2,'nothing is kept twice')
        self.assertGreater(grown['offset'],first['offset'])
        # Nothing new: nothing more is written, however often the check runs.
        auto.run(self.root,'owner',[self.row],self.catalog,self.store,now=9000+auto.HOLD)
        self.assertEqual(len(files()),count+1)
        doc,_=collect.refresh(self.root,'owner',WATER)
        self.assertIn('盔甲都要保留磨损的质感',json.dumps(doc,ensure_ascii=False))
        self.assertEqual(material.saved(self.root,WATER)['counts']['rejected'],2)
        # Importing it again reads it whole once more: the same content, kept once.
        auto.adopt(self.root,'owner',self.row,self.catalog,self.store)
        again=contributions.imported(self.root,'owner')[SID]
        self.assertEqual(([s['id'] for s in again['statements']],sorted(d['id'] for d in again['dialogue'])),
                         ([s['id'] for s in grown['statements']],sorted(d['id'] for d in grown['dialogue'])))
        self.assertEqual({d['id']:d['state'] for d in again['dialogue']},{d['id']:d['state'] for d in grown['dialogue']})

    def test_a_real_session_can_be_rehearsed_without_touching_the_archive(self):
        """The release computer counts what an import of one of its own sessions would find. Nothing is filed."""
        from unittest import mock
        from maintenance import release_check
        home=Path(self.tmp.name)/'home';(home/'.codex/sessions').mkdir(parents=True)
        path=Path(self.row['paths'][0]);kept=home/'.codex/sessions'/path.name
        kept.write_bytes(path.read_bytes())
        (home/'.codex/session_index.jsonl').write_text(json.dumps(dict(id=SID,thread_name='分析图片美术优缺点',updated_at='2026-10-01T09:00:00Z'),ensure_ascii=False)+'\n',encoding='utf-8')
        scratch=Path(self.tmp.name)/'scratch';scratch.mkdir()
        before=sorted(str(p) for p in self.root.rglob('*'))
        with mock.patch.object(Path,'home',return_value=home):
            found=release_check.rehearsal(self.root,'分析圖片美術優缺點',['武松','孙二娘'],scratch)
            other=release_check.rehearsal(self.root,'没有这个标题的会话',[],scratch)
        self.assertEqual(sorted(str(p) for p in self.root.rglob('*')),before,'the archive is only read')
        self.assertEqual((other['matched'],other.get('roles_filed')),(0,None))
        self.assertEqual((found['matched'],found['certain'],found['roles_filed'],found['requests_per_filed_role']),(1,True,1,[5]))
        self.assertEqual(found['expected'],{'武松':'filed','孙二娘':'not found'})
        self.assertEqual(found['ai_art_replies'],dict(knowledge=1,confirmed=1,rejected=1,unverified=1))
        self.assertEqual(found['creation_record']['kept_by_kind'],{'本人设计判断':1,'本人采用决策':1,'本人设计指导':3})
        self.assertEqual((found['stage'],sorted(found['seconds']),found['lines'],found['lines_too_long_to_read']),
                         ('done',['creation_record','find','import_twice','measure','read'],13,0))
        twice=found['import_twice']
        self.assertEqual((twice['files_after_first'],twice['files_after_second'],twice['same_report'],twice['links']),(2,2,True,1))
        text=json.dumps(found,ensure_ascii=False)
        for word in ('分析图片','披风','眉弓','金色粒子',SID):self.assertNotIn(word,text)      # counts only
        # Out of time: what was found until then is still told, with the stage it stopped in.
        saved=[]
        with mock.patch.object(Path,'home',return_value=home):
            late=release_check.rehearsal(self.root,SID,[],scratch,lambda out:saved.append(dict(out)),deadline=0)
        self.assertEqual((late['ran_out_of_time_in'],late['stage'],late['lines'],'roles_filed' in late),('read','stopped',13,False))
        self.assertEqual([item['stage'] for item in saved],['measure','read','stopped'])
        self.assertEqual(release_check.frames('  File "C:\\Users\\x\\repo\\desktop\\contribution_auto.py", line 12 in read\n'
                                              '  File "/home/y/desktop/history.py", line 7, in parts\n'),
                         ['contribution_auto.py:12 read','history.py:7 parts'])

    @unittest.skipUnless(os.name=='nt','the rehearsal runs as a process of its own, which needs Windows modules')
    def test_the_rehearsal_runs_in_a_process_of_its_own_and_reports(self):
        from argparse import Namespace
        from unittest import mock
        from maintenance import release_check
        home=Path(self.tmp.name)/'home';(home/'.codex/sessions').mkdir(parents=True)
        path=Path(self.row['paths'][0]);(home/'.codex/sessions'/path.name).write_bytes(path.read_bytes())
        scratch=Path(self.tmp.name)/'scratch';scratch.mkdir()
        with mock.patch.dict(os.environ,USERPROFILE=str(home)):
            found=release_check.rehearse(self.root,Namespace(session=SID,expect=['武松']),scratch)
        self.assertEqual((found.get('stage'),found.get('roles_filed'),found.get('expected'),found.get('error')),('done',1,{'武松':'filed'},None))
        self.assertEqual(found['import_twice']['files_after_first'],found['import_twice']['files_after_second'])

class AskedElsewhere(Sessions,unittest.TestCase):
    """She types the ID or title wherever she is; the computer holding the original imports it in the background."""
    def setUp(self):
        super().setUp()
        self.row=self.session(SID,[
            message('这个系列统一用电影感的写实光影，不要卡通化',stamp='2026-10-01T08:00:00Z'),
            message('武松的眼神要更凶狠，五官再立体一些，按我的要求修改',stamp='2026-10-01T08:10:00Z'),
            message('这张图的面相缺少辨识度，五官的体积没有立起来。可以加强眉弓和鼻梁的结构，让眼神更锋利，保留皮肤的皱纹。',role='assistant'),
            message('对，就按这个方向修改',stamp='2026-10-01T08:20:00Z')])
        self.row['title']='分析图片美术优缺点'
        self.other=self.session(OTHER,[message('整理一下项目排期表格')])
        self.files=lambda:sorted(p.name for p in (self.root/'02_Codex原始记录').rglob('*.json'))

    def at(self,name):
        from desktop import contribution_requests as requests
        return patch.object(requests.platform,'node',return_value=name)

    def test_the_computer_holding_the_original_imports_what_was_asked_for_elsewhere(self):
        from desktop import contribution_requests as requests
        from desktop.contribution_dialog import request_report
        before=sorted(p.read_bytes() for p in self.local.iterdir())
        office=MemoryStore()
        with self.at('OFFICE'):
            asked,sent=requests.send(self.root,office,'owner','  分析圖片美術優缺點 ')
            self.assertTrue(sent);self.assertEqual((asked['state'],asked['words']),('waiting','分析圖片美術優缺點'))
            self.assertEqual(requests.send(self.root,office,'owner','分析圖片美術優缺點')[0]['id'],asked['id'],'the same words are asked once')
            # The office computer holds no original of it: it says so once and imports nothing.
            self.assertEqual(requests.serve(self.root,'owner',[],self.catalog,office),[])
            self.assertEqual(requests.serve(self.root,'owner',[],self.catalog,office),[])
        waiting,=requests.listing(self.root,'owner')
        self.assertEqual((waiting['state'],waiting['looked']),('waiting',['OFFICE']))
        self.assertIn('已经查过、没有这个会话原件的电脑：OFFICE',request_report([waiting])[0])
        self.assertEqual(contributions.links(self.root,'owner'),[])
        # A copy on the Drive is not an original this computer holds: reading it would pull it through the Drive.
        copied=dict(self.row,paths=[str(self.root/'02_Codex原始记录'/'x.jsonl')])
        with self.at('LAPTOP'):self.assertEqual(requests.serve(self.root,'owner',[copied],self.catalog,MemoryStore()),[])
        with self.at('HOME'):
            made=requests.serve(self.root,'owner',[self.other,self.row],self.catalog,self.store)
            self.assertEqual([(item['id'],report['session']) for item,report in made],[(asked['id'],SID)])
            count=len(self.files())
            self.assertEqual(requests.serve(self.root,'owner',[self.other,self.row],self.catalog,self.store),[],'imported once')
            self.assertEqual(len(self.files()),count)
        done,=requests.listing(self.root,'owner')
        self.assertEqual((done['state'],done['answer']['device']),('done','HOME'))
        text,choose=request_report([done])
        self.assertIsNone(choose)
        for part in ('HOME已在后台完成导入','武松（2段要求）','系列通用：1条','你认可过的分析与方案1条'):self.assertIn(part,text)
        # It is the same import as at that computer itself: roles linked as her own choice, both kinds of record kept.
        self.assertEqual([(d['role'],d.get('auto')) for d in contributions.links(self.root,'owner')],[(WATER+'/014 武松',None)])
        kept=contributions.imported(self.root,'owner')[SID]
        self.assertEqual(([s['text'] for s in kept['statements']],[d['state'] for d in kept['dialogue']]),
                         (['这个系列统一用电影感的写实光影，不要卡通化'],['confirmed']))
        self.assertEqual(sorted(p.read_bytes() for p in self.local.iterdir()),before)      # the original is only read
        # The release check counts what real imports left, so the result on her archive is seen without her help.
        from maintenance import release_check
        self.assertEqual(release_check.imports(self.root/'02_Codex原始记录'/'ArtArchive会话索引'),dict(
            imported_sessions=[dict(form=2,readings=1,own_words_about_series=1,ai_replies=dict(confirmed=1),ai_replies_left_out=0,roles_linked=1)],
            import_requests=dict(asked=1,absent=2,done=1)))

    def test_a_request_waits_for_the_drive_and_close_titles_are_offered_not_taken(self):
        from desktop import contribution_requests as requests
        from desktop.contribution_dialog import request_report
        laptop=MemoryStore()
        with self.at('LAPTOP'):
            asked,sent=requests.send(None,laptop,'owner','分析图片的美术优点和缺点')
            self.assertFalse(sent);self.assertEqual(asked['state'],'unsent')
            requests.send(None,laptop,'owner','分析图片的美术优点和缺点')
            self.assertEqual(len(requests.unsent(laptop,'owner')),1)
            self.assertIn('pCloud Drive 恢复后自动发出',request_report(requests.unsent(laptop,'owner'))[0])
            self.assertEqual(requests.listing(self.root,'owner'),[])
            self.assertEqual(requests.flush(self.root,laptop,'owner'),1)       # the Drive is back
            self.assertEqual((requests.unsent(laptop,'owner'),requests.flush(self.root,laptop,'owner')),([],0))
        first,=requests.listing(self.root,'owner')
        self.assertEqual((first['words'],first['device'],first['state']),('分析图片的美术优点和缺点','LAPTOP','waiting'))
        # No title holds these very words. The close one is offered to her; nothing is imported behind her back.
        with self.at('HOME'):
            self.assertEqual(requests.serve(self.root,'owner',[self.other,self.row],self.catalog,self.store),[])
        offered,=requests.listing(self.root,'owner')
        self.assertEqual((offered['state'],[c['id'] for c in offered['answer']['candidates']]),('choose',[SID]))
        self.assertEqual(contributions.links(self.root,'owner'),[])
        text,choose=request_report([offered])
        self.assertIn('请点要导入的那一个',text);self.assertEqual(choose['id'],offered['id'])
        # Her click asks for that session by its ID, in place of the first request.
        with self.at('LAPTOP'):picked,_=requests.send(self.root,laptop,'owner',SID,instead=offered['id'])
        with self.at('HOME'):
            self.assertEqual(len(requests.serve(self.root,'owner',[self.other,self.row],self.catalog,self.store)),1)
        left=requests.listing(self.root,'owner')
        self.assertEqual([(item['id'],item['state']) for item in left],[(picked['id'],'done')],'the replaced request is not shown again')
        # Two sessions whose titles both hold her words: she chooses, also when one of them is asked for by title.
        twin=dict(self.other,title='分析图片美术优缺点（续）')
        with self.at('LAPTOP'):both,_=requests.send(self.root,laptop,'owner','分析图片美术')
        with self.at('HOME'):self.assertEqual(requests.serve(self.root,'owner',[twin,self.row],self.catalog,self.store),[])
        self.assertEqual({i['id']:i['state'] for i in requests.listing(self.root,'owner')}[both['id']],'choose')
        # A request nobody could answer for weeks is neither looked at nor shown any more.
        later=datetime.now(timezone.utc)+timedelta(days=requests.DAYS+1)
        self.assertEqual(requests.listing(self.root,'owner',now=later),[])

    def test_an_original_that_cannot_be_read_is_reported_and_tried_again_after_a_restart(self):
        from desktop import contribution_requests as requests
        from desktop.contribution_dialog import request_report
        with self.at('OFFICE'):asked,_=requests.send(self.root,MemoryStore(),'owner',SID)
        Path(self.row['paths'][0]).unlink()
        tried=set()
        with self.at('HOME'),patch.object(auto,'adopt',wraps=auto.adopt) as adopt:
            self.assertEqual(requests.serve(self.root,'owner',[self.row],self.catalog,self.store,tried=tried),[])
            self.assertEqual(requests.serve(self.root,'owner',[self.row],self.catalog,self.store,tried=tried),[])
            self.assertEqual(adopt.call_count,1)
        item,=requests.listing(self.root,'owner')
        self.assertEqual((item['state'],item['looked'],tried),('waiting',['HOME'],{asked['id']}))
        self.assertIn('HOME读取时遇到问题',request_report([item])[0])

class SeveralComputers(Sessions,unittest.TestCase):
    """A session's original stays on the computer it was held on. Each computer reads what it holds; none
    replaces what another one read, and none writes when nothing of its own has changed."""
    def setUp(self):
        super().setUp()
        self.stores={}

    def on(self,device,sessions,assets=()):
        """One background check of the role on that computer: {session: its local paths there}."""
        from unittest import mock
        with mock.patch.object(contributions.platform,'node',return_value=device):
            return contributions.process(self.root,'owner',ROLE,sessions,list(assets),self.catalog,
                                         self.stores.setdefault(device,MemoryStore()),
                                         refused=contributions.index(self.root,'owner')[1].get(ROLE,()))

    def stored(self):
        return sorted((self.root/'04_角色创作档案'/ROLE/'2.创作档案'/'人工设计贡献'/contributions.owner_key('owner')/'versions').glob('*.json'))

    def test_a_computer_without_the_session_writes_nothing_and_still_shows_the_record(self):
        row=self.session(SID,[message('蔡文姬的衣袖边缘，请调整颜色并保留结构',image())])
        doc,path=self.on('office',{SID:row['paths']})
        self.assertEqual([r['instruction'] for r in doc['records']],['蔡文姬的衣袖边缘，请调整颜色并保留结构'])
        for _ in range(3):                                    # both switched on, checking in turns
            seen,written=self.on('home',{SID:[]})
            self.assertEqual((seen['records'],written),(doc['records'],None))
            self.assertEqual(self.on('office',{SID:row['paths']})[1],path)
        self.assertEqual(self.stored(),[path],'one version, however often the two look')

    def test_the_work_is_read_only_when_something_changed_and_only_where_a_session_is_held(self):
        from unittest import mock
        folder=self.root/'04_角色创作档案'/ROLE/'1.psd';folder.mkdir(parents=True)
        current=folder/'001蔡文姬.png';current.write_bytes(image(change=True))
        row=self.session(SID,[message('蔡文姬的衣袖边缘，请调整颜色并保留结构',image()),
                              message('我改了一版衣袖边缘，请保留我画过的位置',image(change=True),'2026-11-13T09:00:00Z')])
        assets=lambda:library.inventory(library.scan(self.root,[])[0],{},[])
        doc,path=self.on('office',{SID:row['paths']},assets())
        self.assertEqual(doc['statistics']['effective'],1)
        with mock.patch.object(contributions,'current_work',side_effect=AssertionError('nothing changed: the work is not read')):
            for _ in range(2):self.assertEqual(self.on('office',{SID:row['paths']},assets())[1],path)
            # The computer that holds none of the role's sessions has nothing to check the work for.
            seen,written=self.on('home',{SID:[]},assets())
            self.assertEqual((seen['statistics']['effective'],written),(1,None))
        current.write_bytes(image('blue'))                    # painted on: read again, once
        with mock.patch.object(contributions,'current_work',wraps=contributions.current_work) as read:
            again,second=self.on('office',{SID:row['paths']},assets())
            self.on('office',{SID:row['paths']},assets())
        self.assertEqual((read.call_count,again['current']['sha256'],again['statistics']['effective']),(1,analysis.digest(image('blue')),0))
        self.assertNotEqual(second,path)

    def test_the_empty_versions_an_earlier_release_left_no_longer_hide_or_restart_anything(self):
        from unittest import mock
        row=self.session(SID,[message('蔡文姬的衣袖边缘，请调整颜色并保留结构',image())])
        doc,path=self.on('office',{SID:row['paths']})
        with mock.patch.object(contributions.platform,'node',return_value='home'):          # as 0.6.0 wrote it, and later
            empty=contributions.document('owner',ROLE,'what home computed',doc['current'],[],{},[],[SID],{},0)
        empty['checked_at']='2999-01-01T00:00:00+00:00'                                     # its clock is ahead, too
        data=contributions.packed(empty)
        contributions.immutable(self.root,[*contributions.archive_base(self.root,ROLE,'owner'),'versions',
                                           analysis.digest(data)+'.json'],data)
        self.assertEqual(self.on('office',{SID:row['paths']})[1],path,'office does not answer it with another version')
        self.assertEqual(len(self.stored()),2)
        shown=contributions.latest(self.root,ROLE,'owner')
        self.assertEqual(([r['instruction'] for r in shown['records']],shown['missing_sessions']),
                         (['蔡文姬的衣袖边缘，请调整颜色并保留结构'],[]))
        self.assertEqual(self.on('home',{SID:[]})[1],None)
        self.assertEqual(len(self.stored()),2)

    def test_sessions_held_on_different_computers_add_up(self):
        from desktop.style import collect
        first=self.session(SID,[message('蔡文姬的衣袖边缘，请调整颜色并保留结构',image())])
        second=self.session(OTHER,[message('蔡文姬的发髻请按我的标注调整，保留发簪的走向',image('blue'))])
        for sid in (SID,OTHER):contributions.link(self.root,'owner',sid,ROLE)
        office,_=self.on('office',{SID:first['paths'],OTHER:[]})
        self.assertEqual((len(office['records']),office['missing_sessions']),(1,[OTHER]))
        home,_=self.on('home',{SID:[],OTHER:second['paths']})
        self.assertEqual(sorted(r['instruction'] for r in home['records']),
                         ['蔡文姬的发髻请按我的标注调整，保留发簪的走向','蔡文姬的衣袖边缘，请调整颜色并保留结构'])
        self.assertEqual((home['missing_sessions'],home['devices'],home['statistics']['unverified']),([],['office','home'],2))
        files=self.stored()
        for _ in range(3):
            self.assertEqual(self.on('office',{SID:first['paths'],OTHER:[]})[0],home)
            self.assertEqual(self.on('home',{SID:[],OTHER:second['paths']})[0],home)
        self.assertEqual((self.stored(),len(files)),(files,2),'each computer wrote once')
        rows,_,_=collect.entries(self.root,'owner','三国志')
        self.assertEqual(len(rows),2,'the style library reads both')
        # A session both computers hold is one record, cited once per original.
        both,_=self.on('home',{SID:first['paths'],OTHER:second['paths']})
        self.assertEqual((len(both['records']),both['missing_sessions']),(2,[]))

    def test_a_link_taken_back_is_gone_from_the_record_on_every_computer_at_once(self):
        from desktop.style import collect
        first=self.session(SID,[message('蔡文姬的衣袖边缘，请调整颜色并保留结构',image())])
        second=self.session(OTHER,[message('蔡文姬的发髻请按我的标注调整，保留发簪的走向',image('blue'))])
        contributions.link(self.root,'owner',SID,ROLE,auto=True);contributions.link(self.root,'owner',OTHER,ROLE,auto=True)
        whole,_=self.on('office',{SID:first['paths'],OTHER:second['paths']})
        files=self.stored()
        # Taken back on the home computer while the office computer, which holds both sessions, is switched off.
        contributions.dismiss(self.root,'owner',OTHER,ROLE)
        shown,written=self.on('home',{SID:[]})
        self.assertEqual(([r['instruction'] for r in shown['records']],written),(['蔡文姬的衣袖边缘，请调整颜色并保留结构'],None))
        self.assertNotEqual(shown['input_signature'],whole['input_signature'],'what is on screen follows')
        self.assertEqual(len(collect.entries(self.root,'owner','三国志')[0]),1,'and so does the style library')
        contributions.dismiss(self.root,'owner',SID,ROLE)
        taken=contributions.index(self.root,'owner')[1]
        self.assertEqual(taken,{ROLE:{SID,OTHER}})
        self.assertIsNone(contributions.latest(self.root,ROLE,'owner',taken[ROLE]),'nothing of it is left to show')
        self.assertEqual(collect.entries(self.root,'owner','三国志')[0],[])
        contributions.link(self.root,'owner',OTHER,ROLE)                 # her own choice counts again
        self.assertEqual(len(collect.entries(self.root,'owner','三国志')[0]),1)
        self.assertEqual(self.stored(),files,'none of this wrote a version')

    def test_a_check_against_an_earlier_state_of_the_work_is_not_claimed_as_confirmed(self):
        folder=self.root/'04_角色创作档案'/ROLE/'1.psd';folder.mkdir(parents=True)
        current=folder/'001蔡文姬.png';current.write_bytes(image(change=True))
        first=self.session(SID,[message('蔡文姬的衣袖边缘，请调整颜色并保留结构',image()),
                                message('我改了一版衣袖边缘，请保留我画过的位置',image(change=True),'2026-11-13T09:00:00Z')])
        second=self.session(OTHER,[message('蔡文姬的发髻请按我的标注调整，保留发簪的走向',image('blue'))])
        assets=lambda:library.inventory(library.scan(self.root,[])[0],{},[])
        office,_=self.on('office',{SID:first['paths'],OTHER:[]},assets())
        self.assertEqual(office['statistics']['effective'],1)
        current.write_bytes(image('blue'))                    # she paints on at home; the office computer is off
        home,_=self.on('home',{SID:[],OTHER:second['paths']},assets())
        self.assertEqual((home['statistics']['effective'],len(home['records'])),(0,3))
        self.assertIn('等待持有会话原件的电脑重新核对',json.dumps(home['records'],ensure_ascii=False))
        self.assertEqual(home['current']['sha256'],analysis.digest(image('blue')))

class Hands:
    """Stands in for the window: the monitor only schedules itself and reports a status line."""
    def __init__(self):self.text=''
    def after(self,*_):return 'timer'
    def after_cancel(self,*_):pass
    def bind(self,*_,**__):pass
    def set(self,text):self.text=text

class PrefStore(MemoryStore):
    light=False
    def pref(self):return self.data.get('pref',{})

class MonitorFlow(Sessions,unittest.TestCase):
    def test_new_session_reaches_the_role_record_and_the_style_library_without_a_click(self):
        from unittest import mock
        from desktop import contribution_monitor as monitor
        from desktop.style import collect
        home=Path(self.tmp.name)/'home';sessions=home/'.codex/sessions';sessions.mkdir(parents=True)
        self.local=sessions
        self.session(SID,[message('武松的披风请按我的标注调整，保留虎皮纹理',image()),
                          message('接着做蔡文姬，衣袖请按我的标注调整，保留飘动的走向',image('red'))])
        (self.root/'04_角色创作档案'/WATER/'106 林冲').mkdir()                  # two folders: this role has to be placed by her
        self.session(OTHER,[message('林冲的盔甲请按我的标注调整，保留磨损',image())])
        hands=Hands();cloud=type('Cloud',(),dict(session=dict(owner='owner')))()
        known=dict(projects=[dict(id='p',name='三国志')],characters=[dict(id='c',project_id='p',name='蔡文姬',code='001',aliases=[])])
        app=type('App',(),dict(root=hands,status=hands,cloud=cloud,online=True,paused=False,snapshot=known,store=PrefStore()))()
        with mock.patch.object(Path,'home',return_value=home),mock.patch.object(monitor.drive,'locate',return_value=self.root), \
             mock.patch.object(monitor.library,'scan',wraps=library.scan) as listed:
            watch=monitor.ContributionMonitor(app)
            watch.start();watch.future.result(timeout=60);watch.poll()
            role=WATER+'/014 武松'
            self.assertIn('会话自动归入 2 个角色（014 武松、001蔡文姬）',hands.text)
            self.assertIn('1 个会话待确认角色',hands.text)
            self.assertEqual(watch.pending,1,'what the top bar shows: only what really needs her')
            self.assertEqual([r['instruction'] for r in watch.docs[role]['records']],['武松的披风请按我的标注调整，保留虎皮纹理'])
            saved=collect.saved(self.root,WATER)
            self.assertIn('武松的披风请按我的标注调整',json.dumps(saved,ensure_ascii=False))
            # Water Margin and Three Kingdoms share one character-illustration style library.
            from desktop.style import model
            self.assertIn('接着做蔡文姬，衣袖请按我的标注调整',json.dumps(saved,ensure_ascii=False))
            self.assertEqual((model.series_names(self.root),model.home(self.root,'三国志'),model.family(self.root,WATER)),
                             ([WATER],WATER,[WATER,'三国志']))
            self.assertFalse((self.root/'10_系列风格库'/'三国志').exists(),'no second library is kept beside it')
            self.assertNotIn('风格库整理稍后重试',hands.text)
            self.assertEqual(model.role_dossier(self.root,'三国志/001蔡文姬').parent.parent.name,WATER)
            # Switched off on this computer: a later session is left for the owner.
            app.store.data['pref']=dict(auto_link='off')
            self.session(THIRD,[message('林冲的枪缨请按我的标注调整，保留红色',image())])
            (self.root/'04_角色创作档案'/role/'014 武松.png').write_bytes(image())
            watch.start();watch.future.result(timeout=60);watch.poll()
            self.assertEqual({d['session'] for d in contributions.links(self.root,'owner')},{SID})
            watch.start();watch.future.result(timeout=60);watch.poll()
            self.assertEqual([len(call.args[1]) for call in listed.call_args_list],[0,0,1],
                             'the archive listing is kept between checks, so a file that did not change is not opened again')
            # The automatic link was wrong: taken back, it leaves the role's record and the style library by itself.
            contributions.dismiss(self.root,'owner',SID,role)
            watch.start();watch.future.result(timeout=60);watch.poll()
            self.assertIsNone(watch.document(role))
            self.assertNotIn('武松的披风请按我的标注调整',json.dumps(collect.saved(self.root,WATER),ensure_ascii=False))
            watch.pool.shutdown(wait=True)

    def test_an_import_asked_for_elsewhere_is_done_filed_and_reported_without_a_click(self):
        from unittest import mock
        from desktop import contribution_monitor as monitor,contribution_requests as requests
        from desktop.style import collect,material
        home=Path(self.tmp.name)/'home';sessions=home/'.codex/sessions';sessions.mkdir(parents=True)
        office=Path(self.tmp.name)/'office';(office/'.codex/sessions').mkdir(parents=True)
        self.local=sessions
        self.session(SID,[message('这个系列统一用电影感的写实光影，不要卡通化',stamp='2026-10-01T08:00:00Z'),
                          message('武松的眼神要更凶狠，五官再立体一些，按我的要求修改',stamp='2026-10-01T08:10:00Z'),
                          message('这张图的面相缺少辨识度，五官的体积没有立起来。可以加强眉弓和鼻梁的结构，让眼神更锋利，保留皮肤的皱纹。',role='assistant'),
                          message('对，就按这个方向修改',stamp='2026-10-01T08:20:00Z')])
        (home/'.codex/session_index.jsonl').write_text(json.dumps(dict(id=SID,thread_name='分析图片美术优缺点',updated_at='2026-10-01T09:00:00Z'),ensure_ascii=False)+'\n',encoding='utf-8')
        known=dict(projects=[],characters=[])
        def computer(name,folder):
            hands=Hands();cloud=type('Cloud',(),dict(session=dict(owner='owner')))()
            app=type('App',(),dict(root=hands,status=hands,cloud=cloud,online=True,paused=False,snapshot=known,store=PrefStore()))()
            def check():
                with mock.patch.object(Path,'home',return_value=folder),mock.patch.object(monitor.drive,'locate',return_value=self.root), \
                     mock.patch.object(requests.platform,'node',return_value=name):
                    watch=monitor.ContributionMonitor(app)
                    watch.start();watch.future.result(timeout=60);watch.poll();watch.pool.shutdown(wait=True)
                return watch,hands
            return app,check
        desk,at_office=computer('OFFICE',office);_,at_home=computer('HOME',home)
        desk.store.data['pref']=dict(auto_link='off')                          # no setting stands in the way of what she asked for
        with mock.patch.object(requests.platform,'node',return_value='OFFICE'):
            requests.send(None,desk.store,'owner','分析圖片美術優缺點')            # typed while the Drive was away
        watch,_=at_office()
        self.assertEqual((watch.news,requests.unsent(desk.store,'owner'),[i['state'] for i in requests.listing(self.root,'owner')]),([],[],['waiting']))
        watch,hands=at_home()
        self.assertIn('已按OFFICE的要求导入 「分析图片美术优缺点」',hands.text)
        role=WATER+'/014 武松'
        self.assertEqual([r['instruction'] for r in watch.docs[role]['records']],['武松的眼神要更凶狠，五官再立体一些，按我的要求修改','对，就按这个方向修改'])
        self.assertIn('电影感的写实光影',json.dumps(collect.saved(self.root,WATER),ensure_ascii=False))
        self.assertEqual([n['state'] for n in material.saved(self.root,WATER)['items']],['confirmed'])
        self.assertEqual(watch.news,[],'the computer that did it has nothing to be told')
        watch,_=at_office()
        self.assertEqual([(item['state'],item['answer']['device']) for item in watch.news],[('done','HOME')])
        # She has looked: the top bar is quiet again.
        desk.store.set(requests.seen_key('owner'),[item['id'] for item in watch.news])
        self.assertEqual(at_office()[0].news,[])

    def test_a_lightweight_computer_files_its_sessions_like_any_other_and_reads_no_psd(self):
        from unittest import mock
        from desktop import contribution_monitor as monitor
        home=Path(self.tmp.name)/'home';sessions=home/'.codex/sessions';sessions.mkdir(parents=True)
        self.local=sessions
        wu=WATER+'/014 武松';lin=WATER+'/006 林冲'
        folder=self.root/'04_角色创作档案'/wu/'1.psd';folder.mkdir()
        (folder/'014 武松.psd').write_bytes(b'8BPS a working file nobody opens');(folder/'014 武松.png').write_bytes(image(change=True))
        (self.root/'04_角色创作档案'/lin/'006 林冲.psd').write_bytes(b'8BPS no PNG exported yet')
        self.session(SID,[message('武松的披风边缘，请调整颜色并保留结构',image()),
                          message('我改了一版披风边缘，请保留我画过的位置',image(change=True),'2026-11-13T09:00:00Z')])
        self.session(OTHER,[message('林冲的盔甲请按我的标注调整，保留磨损',image())])
        # A session another computer holds and linked: only its copy on the Drive can be seen from here.
        self.local=self.root/'02_Codex原始记录';self.local.mkdir()
        self.session(THIRD,[message('武松的戒刀请按我的标注调整，保留缺口',image('red'))])
        contributions.link(self.root,'owner',THIRD,wu)
        cloud=type('Cloud',(),dict(session=dict(owner='owner')))()
        def check(light,device):
            store=PrefStore();store.light=light;hands=Hands();opened=[];real=library.preview
            def preview(asset,*rest,**more):
                if asset.ext in library.LAYERED:opened.append(asset.name)
                return real(asset,*rest,**more)
            app=type('App',(),dict(root=hands,status=hands,cloud=cloud,online=True,paused=False,snapshot={},store=store))()
            with mock.patch.object(monitor.library,'preview',preview),mock.patch.object(monitor.contributions.platform,'node',return_value=device):
                watch=monitor.ContributionMonitor(app)
                watch.start();watch.future.result(timeout=60);watch.poll();watch.pool.shutdown(wait=True)
            return watch,hands.text,opened
        with mock.patch.object(Path,'home',return_value=home),mock.patch.object(monitor.drive,'locate',return_value=self.root):
            laptop,said,opened=check(True,'laptop')
            # Recognised and filed exactly as on the other computers: no "lightweight" way of doing it.
            self.assertIn('会话自动归入 2 个角色（014 武松、006 林冲）',said)
            self.assertNotIn('显示其他电脑整理',said)
            self.assertEqual({(d['session'],d['role']) for d in contributions.links(self.root,'owner') if d.get('auto')},{(SID,wu),(OTHER,lin)})
            doc=laptop.docs[wu]
            self.assertEqual((doc['current']['basis'],doc['current']['sha256'],doc['statistics']['effective']),
                             ('当前 PNG',analysis.digest(image(change=True)),1),'the exported PNG is what the work is checked against')
            self.assertEqual([f['path'].rsplit('/',1)[-1] for f in doc['current']['files']],['014 武松.png'])
            self.assertEqual(opened,[],'no PSD is read on a lightweight computer')
            self.assertEqual(laptop.docs[lin]['current'],dict(reason=contributions.LIGHT_NOTE,files=[]))
            self.assertEqual((laptop.docs[lin]['statistics']['effective'],len(laptop.docs[lin]['records'])),(0,1),'kept, and claimed only once it can be checked')
            self.assertEqual(([s['session'] for s in doc['sources']],doc['missing_sessions']),([SID],[THIRD]),
                             'a copy held by another computer is not pulled through the Drive')
            # An ordinary computer, same archive: the same PNG; a PSD is read only for the role that has no PNG.
            desk,said,opened=check(False,'desk')
            self.assertEqual((desk.docs[wu]['current']['basis'],desk.docs[wu]['current']['sha256']),('当前 PNG',doc['current']['sha256']))
            self.assertEqual(opened,['006 林冲.psd'])
            self.assertEqual(sorted(s['session'] for s in desk.docs[wu]['sources'] if s['device']=='desk'),[SID,THIRD])

class SessionWindow(unittest.TestCase):
    """The session window says what each line is and what the owner can do with it on this computer."""
    def test_each_line_says_where_the_original_is_and_what_is_missing(self):
        from desktop.contribution_dialog import shown_state,shown_title
        here=dict(id=SID,title='武松披风',paths=['x.jsonl']);away=dict(id=OTHER,title='蔡文姬',paths=[])
        self.assertEqual(shown_state(here,[],None),'未关联 · 本机可读取')
        self.assertEqual(shown_state(away,[],None),'未关联 · 原件在其他电脑')
        self.assertEqual(shown_state(here,[],['武松','林冲']),'待确认 · 提到 武松、林冲')
        self.assertEqual(shown_state(here,[(WATER+'/014 武松',True)],None),'已自动关联 · 014 武松')
        self.assertEqual(shown_state(away,[('三国/001蔡文姬',False)],None),'已关联 · 001蔡文姬 · 原件在其他电脑')
        # Linked long ago without a role: said plainly; once a role is chosen the empty link no longer shows.
        self.assertEqual(shown_state(here,[('',False)],None),'已关联 · 还没有指定角色')
        self.assertEqual(shown_state(here,[('',False),(WATER+'/014 武松',False)],None),'已关联 · 014 武松')
        name='rollout-2026-11-17T23-35-43-01a1ea26-55f8-7dd3-afe0-68a2928c2601.jsonl'
        self.assertEqual(shown_title(dict(id='x',title=name)),'未命名会话（2026-11-17 23:35）')
        self.assertEqual(shown_title(dict(id='x',title='武松披风')),'武松披风')
        self.assertEqual(shown_title(dict(id='abc',title='')),'abc')

if __name__=='__main__':unittest.main()
