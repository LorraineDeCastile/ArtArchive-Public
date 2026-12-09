"""Windows desktop evidence regressions. Every source in these tests is synthetic."""
import base64
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image
from desktop import evidence,history


class MemoryArchive:
    def __init__(self):
        self.files={}
        self.fail=False
        self.scope=True

    def check(self):
        if not self.scope:raise ValueError('未授权')

    def put(self,name,data,kind,role):
        if self.fail and name.endswith('.json'):
            raise OSError('simulated write failure')
        key=sha256(data).hexdigest()
        exists=key in self.files
        self.files[key]=(name,data,kind,role)
        return exists

    def snapshot(self):
        return {'assets':[dict(id=k,sha256=k,original_name=n,created_at='2026',bytes=len(data),kind=kind)
                          for k,(n,data,kind,_) in self.files.items()]}

    def file_bytes(self,asset,limit):
        data=self.files[asset['id']][1]
        assert len(data)<=limit
        return data


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/'sessions';self.root.mkdir()
        self.media=self.root.parent/'media';self.media.mkdir()
        self.photo=self.media/'v2.png';Image.new('RGB',(180,150),'red').save(self.photo)
        img=BytesIO();Image.new('RGB',(180,150),'blue').save(img,format='PNG')
        self.uri='data:image/png;base64,'+base64.b64encode(img.getvalue()).decode()
        self.cloud={'projects':[{'id':'p','name':'商业插画 IL-027'}],
                    'characters':[dict(id='a',project_id='p',name='清河',code='AA-199',aliases=['素衣客'])]}
        self.catalog=history.Catalog(self.cloud)

    def session(self,id,inputs):
        path=self.root/('rollout-'+id+'.jsonl')
        events=[{'type':'session_meta','payload':{'id':id,'hostname':'fixture-device','cwd':str(self.media)}}]
        for i,(text,refs) in enumerate(inputs,1):
            blocks=[{'type':'input_text','text':text}]+[{'type':'input_image','image_url':v} for v in refs]
            events.append({'type':'response_item','timestamp':f'2026-12-01T10:{i:02}:00Z',
                           'payload':{'type':'message','role':'user','content':blocks}})
        path.write_text('\n'.join(json.dumps(e,ensure_ascii=False) for e in events)+'\n',encoding='utf-8')
        return path

    def test_readonly_merge_and_iterations(self):
        one=self.session('first',[('豹子头 提示词 <山>',[self.uri]),('这张再改亮一点',['v2.png']),('林冲和李逵',[])])
        two=self.session('second',[('SH-006 构图',[self.uri]),('项目 IL-027 素衣客',[]),('项目编号 027 下一稿',[])])
        (self.root/'rollout-copy.jsonl').write_bytes(one.read_bytes())
        before={p:p.read_bytes() for p in (one,two,self.photo)}
        restricted=history.preview(self.root,self.cloud)
        self.assertTrue(any(p.missing for r in restricted.rows for p in r.pictures))
        batch=history.preview(self.root,self.cloud,[self.media])
        self.assertEqual(batch.stats['不同图片'],2)
        self.assertEqual(batch.stats['完全重复会话文件'],1)
        self.assertEqual(batch.stats['重复图片'],1)
        self.assertEqual(len(batch.rows),6)
        self.assertEqual(sum(r.role=='roster:006' for r in batch.rows),3)
        self.assertEqual(next(r for r in batch.rows if '李逵' in r.text).reason,'多个候选')
        brief=next(r for r in batch.rows if '素衣客' in r.text)
        self.assertEqual((brief.verdict,brief.role),('待确认',''))
        self.assertEqual(next(r for r in batch.rows if '编号 027' in r.text).project_hint,'商业插画 IL-027')
        self.assertTrue(all(r.time and r.source_hash and not r.backed for r in batch.rows))
        for p,raw in before.items():self.assertEqual(p.read_bytes(),raw)
        self.assertEqual(len(self.catalog.roster),108)

    def test_backup_failure_retry_and_restore(self):
        self.session('first',[('林冲 提示词 <script>',[self.uri]),('这张改成正面',[self.uri])])
        rows=history.preview(self.root,self.cloud).rows
        rows[0].link=history.check_link('https://example.org/art/1')
        rows[0].stage='人工修改'
        storage=MemoryArchive();storage.scope=False
        with self.assertRaises(ValueError):evidence.backup(rows,storage,self.catalog)
        self.assertFalse(storage.files)
        storage.scope=True;storage.fail=True
        stats,_=evidence.backup(rows,storage,self.catalog)
        self.assertEqual(stats['失败'],1)
        self.assertFalse(any(r.backed for r in rows))
        storage.fail=False
        stats,err=evidence.backup(rows,storage,self.catalog)
        self.assertFalse(err);self.assertEqual(stats['已备份记录'],2);self.assertEqual(len(storage.files),3)
        restored=evidence.restore(storage.snapshot(),storage)
        self.assertEqual({r.key for r in rows},{r.key for r in restored})
        self.assertEqual(sorted(r.link for r in rows),sorted(r.link for r in restored))
        self.assertEqual(restored[0].pictures[0].read(),rows[0].pictures[0].read())
        html=evidence.report_bytes(restored,self.catalog,'html')
        self.assertIn(b'&lt;script&gt;',html);self.assertNotIn(b'<script>',html)
        self.assertIn(rows[0].source_hash.encode(),html)
        self.assertTrue(evidence.report_bytes(restored,self.catalog,'pdf').startswith(b'%PDF'))
        with self.assertRaises(ValueError):history.check_link('javascript:alert(1)')

    def test_changed_image_never_marked_backed(self):
        self.session('first',[('林冲',['v2.png'])])
        r=history.preview(self.root,self.cloud,[self.media]).rows[0]
        Image.new('RGB',(80,40),'green').save(self.photo)
        stats,_=evidence.backup([r],MemoryArchive(),self.catalog)
        self.assertEqual(stats['失败'],1);self.assertFalse(r.backed)

    def test_metadata_and_private_blocks(self):
        self.assertEqual(history.parts({'type':'response_item','payload':{'type':'reasoning','content':'x'}}),('',[],[]))
        self.assertEqual(history.parts({'type':'response_item','payload':{'type':'message','role':'assistant','channel':'analysis'}}),('',[],[]))
        self.assertEqual(history.parts({'type':'event_msg','payload':{'type':'item_completed','item':
            {'type':'UserMessage','content':[{'type':'local_image','path':'v2.png'}]}}}),('user',[],['v2.png']))

    def test_raw_source_is_separate_and_incremental(self):
        path=self.session('raw',[('林冲',[])])
        batch=history.preview(self.root,self.cloud)
        key=next(iter(batch.sources))
        self.assertFalse(batch.rows)  # A bare character name is not creative evidence.
        store=MemoryArchive()
        self.assertEqual(evidence.backup_sources(batch,[key],store)['已确认原件'],1)
        self.assertEqual(evidence.backup_sources(batch,[key],store)['已备份跳过'],1)
        self.assertEqual(store.files[key][1],path.read_bytes())
        self.assertFalse(batch.rows)
        batch.uploaded_sources.clear()
        with path.open('ab') as f:f.write(b'\n')
        self.assertEqual(evidence.backup_sources(batch,[key],store)['已变化须重扫'],1)
