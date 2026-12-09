import tempfile
import base64,json
from io import BytesIO
from pathlib import Path
import unittest
from PIL import Image
from desktop import curation,history,artist,evidence,preview_cache
from desktop.store import Store

class ArtistTest(unittest.TestCase):
    def setUp(self):
        self.catalog=history.Catalog({})
    def classify(self,body,previous='',refs=(),cwd=None,speaker='user'):
        return curation.decide(self.catalog,speaker,curation.request_text(body),refs,cwd,previous,bool(previous))
    def test_system_and_code(self):
        for body in ('{"sandbox_permissions":"require_escalated","justification":"画林冲的立绘"}',
                     '帮我制作一份给甲方的表格，整理蔡文姬的草图与线稿',
                     'ArtArchive 首页需要增加林冲的立绘缩略图','<system-reminder>绘制林冲的草图',
                     '## Referenced ChatGPT conversation:\n{"priorConversation":"画林冲的立绘"}'):
            self.assertEqual(self.classify(body)[0],'无关')
        self.assertEqual(self.classify('帮我画林冲的立绘',speaker='assistant')[0],'无关')
        self.assertEqual(self.classify('',previous='roster:006',refs=['v.png'],speaker='attachment')[0],'无关')
    def test_actual_subject_only(self):
        self.assertEqual(self.classify('昨晚读到林冲的故事。请绘制一幅雪景。')[1],'')
        self.assertEqual(self.classify('比如林冲，给我画一张新角色的草图')[1],'')
        self.assertEqual(self.classify('帮我画林冲的立绘')[:2],('有效','roster:006'))
        self.assertEqual(self.classify('林冲和李逵的草图，帮我调整构图')[0],'待确认')
        self.assertEqual(self.classify('这张改成正面',previous='roster:006')[:2],('有效','roster:006'))
        self.assertEqual(self.classify('这张改成正面')[1],'')
        self.assertEqual(self.classify('请重绘衣袖',cwd=r'D:\美术\蔡文姬')[1],'catalog:蔡文姬')
        self.assertEqual(self.classify('帮我画一张雪景')[:2],('有效',''))
        self.assertEqual(self.classify('## Referenced ChatGPT conversation:\n林冲\n## My request:\n帮我画一张雪景')[1],'')
    def test_private_cache_and_filtered_assets(self):
        with tempfile.TemporaryDirectory() as f:
            st=Store(Path(f));b=history.Batch()
            b.rows=[history.Record('key','s','s.jsonl',2,'','user','手绘原稿','','','图片','')]
            preview_cache.save(st,'owner1',b)
            self.assertEqual(len(preview_cache.load(st,'owner1').rows),1)
            self.assertFalse(preview_cache.load(st,'owner2').rows)
            st.clear(logout=True);self.assertFalse(preview_cache.load(st,'owner1').rows)
        self.assertFalse(artist.indexed({'assets':[{'original_name':'ArtArchive-upload-check.png'},{'original_name':'rollout.jsonl'}]},None))
        r=b.rows[0];r.drive_pending=True
        self.assertIn('未确认',evidence.state(r))

    def test_mirrored_attachment_and_workbook_context(self):
        img=BytesIO();Image.new('RGB',(20,24),'red').save(img,format='PNG')
        uri='data:image/png;base64,'+base64.b64encode(img.getvalue()).decode()
        body='# Files mentioned by the user:\n## 林冲.png: C:/unapproved/林冲.png\n## My request:\n请画林冲的立绘'
        rows=[dict(type='session_meta',payload=dict(id='fixture')),
              dict(type='response_item',timestamp='2026-12-01T12:00:00.001Z',payload=dict(type='message',role='user',
                   content=[dict(type='input_text',text=body),dict(type='input_image',image_url=uri)])),
              dict(type='event_msg',timestamp='2026-12-01T12:00:00.011Z',payload=dict(type='user_message',message=body,local_images=['C:/unapproved/林冲.png'])),
              dict(type='event_msg',timestamp='2026-12-01T12:01:00Z',payload=dict(type='user_message',message='做一份甲方的进度表格')),
              dict(type='event_msg',timestamp='2026-12-01T12:02:00Z',payload=dict(type='user_message',message='蔡文姬的草图放大一点'))]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'rollout-fixture.jsonl').write_text('\n'.join(json.dumps(row) for row in rows),encoding='utf8')
            b=history.preview(root,{})
            self.assertEqual((b.stats['有效'],b.stats['已过滤'],b.stats['合并表示']),(1,2,1))
            self.assertTrue(b.rows[0].pictures[0].digest)
