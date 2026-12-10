"""Synthetic tests for style library storage and task pack layout (no real artwork is read)."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import unittest
import unittest.mock

from desktop import drive
from desktop.style import feedback, metrics, model, storage
from PIL import Image, ImageDraw
from desktop.taskpack import layout


class StyleStorageAcceptance(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for role in ('水浒写实版/001 宋江', '水浒写实版/024 武松', '三国/001 关羽'):
            (self.root / drive.ROLES / role).mkdir(parents=True)
        self.work = self.root / drive.ROLES / '水浒写实版/001 宋江/定稿.png'
        self.work.write_bytes(b'\x89PNG synthetic')

    def test_paths_are_limited_to_support_areas(self):
        for parts in ([drive.ROLES, 'x'], ['08_软件程序', 'a'], [storage.STYLE_ROOT], [drive.INBOX, 'x', 'y'],
                      [storage.STYLE_ROOT, '..', 'x'], [storage.PACK_ROOT, 'a/b']):
            with self.assertRaises(ValueError, msg=parts):storage.support_path(self.root, parts)
        storage.support_path(self.root, [*storage.RESULTS, 'AA20261210T000000Z-abcdef'])

    @unittest.skipUnless(hasattr(os, 'symlink'), 'symlinks unavailable')
    def test_links_are_refused(self):
        outside = self.root / 'outside'; outside.mkdir()
        try:os.symlink(outside, self.root / storage.STYLE_ROOT, target_is_directory=True)
        except OSError:self.skipTest('symlink not permitted')
        with self.assertRaises(ValueError):model.ensure_library(self.root, '水浒写实版')
        self.assertEqual(list(outside.iterdir()), [])

    def test_series_are_independent_and_discovered_from_archive(self):
        self.assertEqual(model.series_names(self.root), ['三国', '水浒写实版'])
        model.ensure_library(self.root, '水浒写实版'); model.ensure_library(self.root, '三国')
        self.assertIn('# 三国 风格规范', model.current_style(self.root, '三国'))
        with self.assertRaises(ValueError):model.library(self.root, '不存在的系列')

    def test_template_has_unified_language_and_variable_parts(self):
        text = model.template('水浒写实版').decode()
        for _, title in model.DIMENSIONS:self.assertIn(title, text)
        self.assertEqual(len(model.DIMENSIONS), 9)
        self.assertIn('## B. 可随角色或场景变化的项目', text)

    def test_owner_edits_are_never_lost(self):
        model.ensure_library(self.root, '水浒写实版')
        path = self.root / storage.STYLE_ROOT / '水浒写实版' / model.STYLE
        path.write_text('# 直接在编辑器修改的规范\n', encoding='utf-8')
        model.ensure_library(self.root, '水浒写实版')                  # must not reset the edit
        self.assertEqual(path.read_text(encoding='utf-8'), '# 直接在编辑器修改的规范\n')
        self.assertTrue(model.unsaved_edit(self.root, '水浒写实版'))
        model.adopt_style(self.root, '水浒写实版', '# 采用的新版本\n')
        self.assertEqual(model.current_style(self.root, '水浒写实版'), '# 采用的新版本\n')
        self.assertFalse(model.unsaved_edit(self.root, '水浒写实版'))
        versions = self.root / storage.STYLE_ROOT / '水浒写实版/versions/style'
        kept = sorted(p.read_text(encoding='utf-8') for p in versions.iterdir())
        self.assertIn('# 直接在编辑器修改的规范\n', kept); self.assertIn('# 采用的新版本\n', kept)
        self.assertEqual(len(kept), 3)                                    # template, edit, adopted
        model.adopt_style(self.root, '水浒写实版', '# 采用的新版本\n')    # idempotent
        self.assertEqual(len(list(versions.iterdir())), 3)

    def test_write_once_never_overwrites(self):
        parts = [storage.STYLE_ROOT, '水浒写实版', 'versions', 'x.md']
        storage.write_once(self.root, parts, b'one'); storage.write_once(self.root, parts, b'one')
        with self.assertRaises(ValueError):storage.write_once(self.root, parts, b'two')
        self.assertEqual(storage.support_path(self.root, parts).read_bytes(), b'one')

    def test_exemplars_record_hash_without_copying_images(self):
        rel = f'{drive.ROLES}/水浒写实版/001 宋江/定稿.png'
        items = model.set_exemplars(self.root, '水浒写实版', [rel], {rel: '正式成品'})
        self.assertEqual(items[0]['sha256'], storage.file_hash(self.work))
        self.assertEqual(model.exemplars(self.root, '水浒写实版')[0]['note'], '正式成品')
        library = self.root / storage.STYLE_ROOT
        self.assertFalse([p for p in library.rglob('*.png')])
        self.assertEqual(self.work.read_bytes(), b'\x89PNG synthetic')
        for bad in (['08_软件程序/a.png'], [f'{drive.ROLES}/水浒写实版/001 宋江/无此文件.png'], [rel, rel]):
            with self.assertRaises(ValueError, msg=bad):model.set_exemplars(self.root, '水浒写实版', bad)
        doc = json.loads((library / '水浒写实版' / model.EXEMPLARS).read_bytes())
        self.assertEqual(doc['schema'], model.EXEMPLAR_SCHEMA)

    def test_role_dossier_is_created_once(self):
        path = model.role_dossier(self.root, '水浒写实版/001 宋江')
        text = path.read_text(encoding='utf-8')
        self.assertIn('姓名：宋江', text); self.assertIn('绰号：及时雨', text); self.assertIn('编号：001', text)
        path.write_text('本人已填写', encoding='utf-8')
        model.role_dossier(self.root, '水浒写实版/001 宋江')
        self.assertEqual(path.read_text(encoding='utf-8'), '本人已填写')
        with self.assertRaises(ValueError):model.role_dossier(self.root, '水浒写实版/999 无名')

    def test_task_pack_layout_and_settings(self):
        self.assertEqual((layout.Settings().max_refs, layout.Settings().long_edge), (8, 2048))
        layout.Settings(max_refs=12, long_edge=3000).checked()
        for bad in (dict(max_refs=0), dict(long_edge=8000), dict(max_pack_bytes=1)):
            with self.assertRaises(ValueError):layout.Settings(**bad).checked()
        pack = layout.new_pack_id()
        self.assertEqual(layout.checked_id(pack), pack)
        self.assertEqual(layout.pack_parts(self.root, '水浒写实版/024 武松', pack),
                         [storage.PACK_ROOT, '水浒写实版', '024 武松', pack])
        self.assertEqual(layout.results_parts(pack)[:2], list(storage.RESULTS))
        for bad in ('../x', 'AA1-abc', pack + '/x'):
            with self.assertRaises(ValueError):layout.checked_id(bad)
        with self.assertRaises(ValueError):layout.pack_parts(self.root, '水浒写实版/999 无名', pack)



def message(ident, text, session='s1', time='2026-01-01T00:00:00Z', line=1, personal=False, pictures=()):
    return dict(id=ident, speaker='user', text=text, session=session, time=time, line=line,
                personal=personal, pictures=list(pictures))


class FeedbackAcceptance(unittest.TestCase):
    def test_classify_maps_words_to_dimensions(self):
        found = feedback.classify('脸部太油腻，不要有AI感')
        self.assertIn('face', found); self.assertIn('effects', found); self.assertIn('decisions', found)
        self.assertEqual(feedback.classify('远景加一点雾气')['depth'], ['远景', '雾'])
        self.assertEqual(feedback.classify('继续'), {})

    def test_repeated_requests_adoption_and_ai_exclusion(self):
        entries = [
            ('水浒写实版/001 宋江', message('m1', '远景的雾再淡一点。脸部不要磨皮', session='s1')),
            ('水浒写实版/024 武松', message('m2', '背景雾太重了，空间层次不够', session='s2', time='2026-02-01T00:00:00Z')),
            ('水浒写实版/024 武松', dict(id='r1', speaker='result', text='AI 输出：雾已加重', session='s2')),
            ('水浒写实版/024 武松', message('m3', '这个故事很好看', session='s2', line=9)),
        ]
        doc = feedback.organize('水浒写实版', entries, verified={'m2'})
        depth = doc['dimensions']['depth']
        fog = next(r for r in depth['repeated'] if r['word'] == '雾')
        self.assertEqual((fog['count'], fog['sessions'], fog['adopted']), (2, 2, 1))
        self.assertEqual(fog['roles'], ['水浒写实版/001 宋江', '水浒写实版/024 武松'])
        texts = [q['text'] for d in doc['dimensions'].values() for q in d['items']]
        self.assertFalse(any('AI 输出' in t for t in texts))              # AI outputs never become feedback
        self.assertEqual([q['text'] for q in doc['other']], ['这个故事很好看'])
        kept = feedback.established(doc)
        self.assertEqual({q['message'] for q in kept['depth']}, {'m2'})  # unverified stays a candidate
        self.assertEqual(feedback.organize('水浒写实版', entries, verified={'m2'}), doc)
        self.assertEqual(doc['counts']['verified'] + doc['counts']['unverified'] + doc['counts']['confirmed'],
                         sum(len(d['items']) for d in doc['dimensions'].values()))

    def test_authorship_needs_own_words_and_picture(self):
        self.assertEqual(feedback.authorship(message('a', '我手改了袖口', personal=True, pictures=[{'x': 1}])), '本人绘制')
        self.assertEqual(feedback.authorship(message('b', '我手改了袖口', personal=True)), '本人设计指导')
        self.assertEqual(feedback.authorship(message('c', '袖口改短')), '本人设计指导')

    def test_saved_snapshots_are_immutable(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); (root / drive.ROLES / '水浒写实版/001 宋江').mkdir(parents=True)
            first = feedback.organize('水浒写实版', [('水浒写实版/001 宋江', message('m1', '构图要有电影感'))])
            second = feedback.organize('水浒写实版', [('水浒写实版/001 宋江', message('m1', '构图要有电影感')),
                                                      ('水浒写实版/001 宋江', message('m2', '剪影要清楚', session='s2'))])
            feedback.save(root, '水浒写实版', first); feedback.save(root, '水浒写实版', second)
            folder = root / storage.STYLE_ROOT / '水浒写实版' / 'feedback'
            self.assertEqual(len(list(folder.iterdir())), 2)
            current = json.loads((folder.parent / 'feedback.json').read_bytes())
            self.assertEqual(current, second)
            with self.assertRaises(ValueError):feedback.save(root, '三国', second)


class MetricsAcceptance(unittest.TestCase):
    def test_values_and_visual_centre_are_reference_numbers(self):
        image = Image.new('RGB', (400, 200), 'black')
        ImageDraw.Draw(image).rectangle((200, 0, 399, 199), fill='white')
        m = metrics.measure(image)
        self.assertAlmostEqual(m['shadows'], 0.5, delta=0.02); self.assertAlmostEqual(m['highlights'], 0.5, delta=0.02)
        self.assertEqual(m['aspect'], 2.0)
        self.assertAlmostEqual(sum(p['share'] for p in m['palette']), 1.0, delta=0.01)
        busy = Image.new('RGB', (300, 300), (90, 90, 90)); draw = ImageDraw.Draw(busy)
        for i in range(0, 80, 6):draw.line((i, 0, i, 80), fill='white')
        cx, cy = metrics.measure(busy)['visual_centre']
        self.assertLess(cx, 0.35); self.assertLess(cy, 0.35)

    def test_cached_by_content_hash_and_limited_to_artwork_areas(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); folder = root / drive.ROLES / '水浒写实版/001 宋江'; folder.mkdir(parents=True)
            Image.new('RGB', (64, 32), (200, 30, 30)).save(folder / 'a.png')
            rel = f'{drive.ROLES}/水浒写实版/001 宋江/a.png'
            first = metrics.for_work(root, '水浒写实版', rel)
            cache = list((root / storage.STYLE_ROOT / '水浒写实版/metrics/works').iterdir())
            self.assertEqual(len(cache), 1); self.assertEqual(metrics.for_work(root, '水浒写实版', rel), first)
            with self.assertRaises(ValueError):metrics.for_work(root, '水浒写实版', '08_软件程序/x.png')
            with self.assertRaises(ValueError):metrics.for_work(root, '三国', rel)



class StyleLibraryPageLogic(unittest.TestCase):
    """Logic behind the style library page and the preview profile (no window is opened here)."""
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        patcher = unittest.mock.patch.dict(os.environ, {'ARTARCHIVE_PROFILE': 'preview', 'ARTARCHIVE_PREVIEW_ROOT': str(self.base)})
        patcher.start(); self.addCleanup(patcher.stop)
        from desktop import preview
        self.preview = preview
        self.root = preview.archive()
        self.series = preview.SERIES

    def test_window_attributes_do_not_hide_its_actions(self):
        # A value stored on the window under the name of one of its actions would silently disable that button.
        import ast
        for file, name in (('ui.py', 'Studio'), ('library_desk.py', 'LibraryDesk'), ('style_desk.py', 'StyleDesk')):
            tree = ast.parse((Path(__file__).with_name(file)).read_text(encoding='utf-8'))
            cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
            methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
            stored = {t.attr for n in ast.walk(cls) if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                      for t in (n.targets if isinstance(n, ast.Assign) else [n.target])
                      for t in ast.walk(t) if isinstance(t, ast.Attribute)
                      and isinstance(t.value, ast.Name) and t.value.id == 'self' and isinstance(t.ctx, ast.Store)}
            self.assertEqual(methods & stored, set(), f'{name} stores a value over its own action')

    def test_preview_uses_only_its_synthetic_archive(self):
        self.assertTrue(self.preview.active())
        self.assertEqual(drive.locate(), self.root)
        self.assertTrue(str(self.root).startswith(str(self.base)))
        self.assertEqual(self.preview.archive(), self.root, 'second start reuses the archive')
        (self.root / '08_软件程序').mkdir()
        with self.assertRaises(RuntimeError):self.preview.archive()
        (self.root / '08_软件程序').rmdir()
        from desktop.cloud import CloudError
        with self.assertRaises(CloudError):self.preview.Offline().get('https://example.invalid')
        with unittest.mock.patch.dict(os.environ, {'ARTARCHIVE_PREVIEW_ROOT': '', 'ARTARCHIVE_RUNTIME_ROOT': ''}):
            with self.assertRaises(RuntimeError):self.preview.base()

    def test_archived_owner_comments_reach_the_nine_dimensions(self):
        from desktop.style import collect
        rows, verified, skipped = collect.entries(self.root, self.preview.OWNER, self.series)
        self.assertEqual(len(rows), sum(len(c) for _, _, c in self.preview.ROLES))
        self.assertTrue(all(m['speaker'] == 'user' for _, m in rows))
        self.assertEqual(skipped, [])
        doc = collect.saved(self.root, self.series)
        self.assertEqual(doc['counts']['verified'], sum(q['adoption'] == 'verified' for d in doc['dimensions'].values() for q in d['items']))
        depth = doc['dimensions']['depth']
        self.assertTrue(any(len(g['roles']) >= 2 for g in depth['repeated']), 'mist and depth requests repeat across roles')
        other, _, _ = collect.entries(self.root, 'someone-else', self.series)
        self.assertEqual(other, [], 'another account sees none of these comments')

    def test_only_proven_or_confirmed_comments_enter_the_rules(self):
        from desktop.style import collect, rules
        doc = collect.saved(self.root, self.series)
        items = doc['dimensions']['depth']['items']
        pending = next(q for q in items if q['adoption'] == 'unverified')
        proven = next(q for q in items if q['adoption'] == 'verified')
        with self.assertRaisesRegex(ValueError, '不能写入'):rules.add_rule(self.root, self.series, 'depth', pending)
        self.assertTrue(rules.add_rule(self.root, self.series, 'depth', proven))
        self.assertFalse(rules.add_rule(self.root, self.series, 'depth', proven), 'the same comment is written once')
        text = model.current_style(self.root, self.series)
        self.assertIn(proven['text'], rules.sections(text)['depth'])
        self.assertIn('依据：', rules.sections(text)['depth'])
        self.assertEqual(rules.sections(text)['face'], rules.PENDING)
        rules.set_confirmed(self.root, self.series, pending['message'])
        doc, _ = collect.refresh(self.root, self.preview.OWNER, self.series)
        confirmed = next(q for q in doc['dimensions']['depth']['items'] if q['message'] == pending['message'])
        self.assertEqual(confirmed['adoption'], 'confirmed')
        self.assertTrue(rules.add_rule(self.root, self.series, 'depth', confirmed))
        rules.set_confirmed(self.root, self.series, pending['message'], False)
        doc, _ = collect.refresh(self.root, self.preview.OWNER, self.series)
        self.assertEqual(next(q for q in doc['dimensions']['depth']['items'] if q['message'] == pending['message'])['adoption'], 'unverified')
        self.assertGreaterEqual(len(model.style_versions(self.root, self.series)), 3, 'every saved state keeps a version')

    def test_section_edits_keep_the_rest_of_the_document(self):
        from desktop.style import rules
        text = model.template(self.series).decode('utf-8')
        edited = rules.replace_section(text, 'focus', '- 视觉中心在脸部')
        self.assertEqual(rules.sections(edited)['focus'], '- 视觉中心在脸部')
        self.assertEqual({k: v for k, v in rules.sections(edited).items() if k != 'focus'},
                         {k: v for k, v in rules.sections(text).items() if k != 'focus'})
        self.assertIn('## B. 可随角色或场景变化的项目', edited)
        last = rules.replace_section(edited, 'decisions', '- 不要磨皮')
        self.assertIn('## B. 可随角色或场景变化的项目', last)
        self.assertEqual(rules.sections(last)['decisions'], '- 不要磨皮')
        self.assertEqual(rules.replace_section(last, 'decisions', '  '), rules.replace_section(last, 'decisions', rules.PENDING))
        with self.assertRaises(ValueError):rules.replace_section(text, 'focus', '## 新标题')
        with self.assertRaises(ValueError):rules.replace_section(text, 'unknown', 'x')
        with self.assertRaises(ValueError):rules.replace_section('# 没有小节', 'focus', 'x')


class ArtBible(unittest.TestCase):
    """Merging by meaning, scopes, what needs the owner, decisions and thumbnails."""
    def quote(self, text, role, session, adoption='verified', n=[0]):
        n[0] += 1
        return dict(text=text, message=f'm{n[0]}', session=session, line=1, time=f'2026-11-{n[0]:02d}', role=role,
                    adoption=adoption, author='本人设计指导', comparison=f'04_角色创作档案/{role}/c{n[0]}.png' if adoption == 'verified' else '')

    def book(self, quotes, decisions=None):
        from desktop.style import bible
        doc = dict(dimensions={'depth': dict(items=quotes)}, other=[])
        return bible.build(doc, decisions)

    def rule(self, book, rule_id):
        return next(r for c in book['chapters'] for r in c['rules'] if r['id'] == rule_id)

    def test_differently_worded_comments_become_one_rule(self):
        book = self.book([self.quote('雾气再多一点', '水浒/006林冲', 'a'), self.quote('背景的烟太均匀了', '水浒/014武松', 'b'),
                          self.quote('加一点空气感', '水浒/013鲁智深', 'c', 'unverified')])
        mist = self.rule(book, 'depth.mist')
        self.assertEqual(len(mist['quotes']), 3)
        self.assertEqual((mist['status'], mist['scope'], mist['auto'], mist['adopted']), ('established', 'series', True, 2))
        self.assertEqual(len(mist['comparisons']), 2)
        depth = next(c for c in book['chapters'] if c['key'] == 'depth')
        self.assertEqual(depth['summary'], mist['title'])
        self.assertNotIn('雾气再多一点', depth['summary'], 'the overview states guidance, not chat quotes')
        self.assertEqual(book['review'], [])

    def test_scopes_and_what_is_asked_of_the_owner(self):
        book = self.book([
            self.quote('身材比例要更魁梧', '水浒/013鲁智深', 'a'), self.quote('体型还是不够魁梧', '水浒/013鲁智深', 'b'),
            self.quote('剪影要更清楚', '水浒/014武松', 'a'),
            self.quote('保留笔触', '水浒/014武松', 'a', 'unverified'), self.quote('笔触不要抹平', '水浒/006林冲', 'b', 'unverified'),
            self.quote('构图改成仰视镜头', '水浒/006林冲', 'a', 'unverified')])
        self.assertEqual(self.rule(book, 'anatomy.build')['scope'], 'role')
        self.assertEqual(self.rule(book, 'silhouette.shape')['scope'], 'once')
        self.assertEqual([r['id'] for r in book['review']], ['brushwork.brush'], 'only repeated, unproven points are asked')
        self.assertEqual(self.rule(book, 'composition.camera')['status'], 'candidate')
        self.assertEqual(book['counts'], dict(series=0, role=1, once=1))
        self.assertEqual(next(c for c in book['chapters'] if c['key'] == 'anatomy')['core'], 0)

    def test_owner_decisions_override_and_are_versioned(self):
        from desktop.style import bible
        with TemporaryDirectory() as tmp:
            root = Path(tmp); (root / drive.ROLES / '水浒/006林冲').mkdir(parents=True)
            quotes = [self.quote('保留笔触', '水浒/014武松', 'a', 'unverified'), self.quote('笔触不要抹平', '水浒/006林冲', 'b', 'unverified')]
            bible.decide(root, '水浒', 'brushwork.brush', status='accepted', statement='  笔触要看得见 ')
            rule = self.rule(self.book(quotes, bible.decisions(root, '水浒')), 'brushwork.brush')
            self.assertEqual((rule['status'], rule['auto'], rule['title'], rule['reworded']), ('established', False, '笔触要看得见', True))
            bible.decide(root, '水浒', 'brushwork.brush', status='rejected', scope='role', statement='')
            rule = self.rule(self.book(quotes, bible.decisions(root, '水浒')), 'brushwork.brush')
            self.assertEqual((rule['status'], rule['scope'], rule['reworded']), ('rejected', 'role', False))
            bible.decide(root, '水浒', 'brushwork.brush', status=None, scope=None)
            self.assertEqual(bible.decisions(root, '水浒'), {})
            self.assertEqual(len(list((root / storage.STYLE_ROOT / '水浒/versions/bible').iterdir())), 3)
            with self.assertRaises(ValueError):bible.decide(root, '水浒', 'depth.unknown', status='accepted')
            with self.assertRaises(ValueError):bible.decide(root, '水浒', 'depth.mist', scope='everyone')

    def test_thumbnails_are_small_cached_and_never_open_a_psd(self):
        from desktop.style import thumbs
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'archive'; folder = root / drive.ROLES / '水浒/006林冲'; folder.mkdir(parents=True)
            cache = Path(tmp) / 'cache'
            Image.new('RGB', (1600, 2400), (90, 60, 60)).save(folder / 'a.png')
            (folder / 'a.psd').write_bytes(b'not a real psd')
            (folder / 'b.psd').write_bytes(b'not a real psd')
            rel = f'{drive.ROLES}/水浒/006林冲/'
            small = thumbs.thumbnail(root, rel + 'a.png', 320, cache)
            self.assertLessEqual(max(small.size), 320)
            files = list(cache.iterdir())
            self.assertEqual(len(files), 1); self.assertLess(files[0].stat().st_size, 60_000)
            self.assertTrue(files[0].name.startswith(thumbs.PREFIX))
            thumbs.thumbnail(root, rel + 'a.png', 320, cache)
            self.assertEqual(list(cache.iterdir()), files, 'second request reuses the cached file')
            self.assertEqual(thumbs.source(root, rel + 'a.psd'), folder / 'a.png', 'the exported picture stands in for the PSD')
            self.assertIsNone(thumbs.thumbnail(root, rel + 'b.psd', 320, cache), 'a PSD without an export shows a placeholder')
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ['a.png', 'a.psd', 'b.psd'], 'nothing is written beside the originals')
            with self.assertRaises(ValueError):thumbs.thumbnail(root, '08_软件程序/x.png', 320, cache)

    def test_preview_archive_feeds_the_overview(self):
        with TemporaryDirectory() as tmp, unittest.mock.patch.dict(os.environ, {'ARTARCHIVE_PROFILE': 'preview', 'ARTARCHIVE_PREVIEW_ROOT': tmp}):
            from desktop import preview
            from desktop.style import bible, collect
            root = preview.archive()
            book = bible.build(collect.saved(root, preview.SERIES))
            depth = next(c for c in book['chapters'] if c['key'] == 'depth')
            self.assertGreaterEqual(depth['core'], 2)
            self.assertTrue(all((root / c).is_file() for c in depth['comparisons']))
            self.assertEqual(len({c.split('/')[2] for c in depth['comparisons']}), len(depth['comparisons']), 'one comparison per character')
            self.assertTrue(book['review'] and book['role_rules'])


if __name__ == '__main__':
    unittest.main()
