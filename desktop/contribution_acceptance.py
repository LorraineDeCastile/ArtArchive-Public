"""Regression checks for source isolation, append parsing, adoption and immutable archives."""
import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image
from desktop import contribution_sources as sources,contribution_analysis as analysis,contributions,history,library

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

if __name__=='__main__':unittest.main()
