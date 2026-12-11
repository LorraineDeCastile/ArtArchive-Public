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
        for parts in ([drive.ROLES, 'x'], ['05_软件程序', 'a'], [storage.STYLE_ROOT], ['00_待处理导入资料', 'x', 'y'],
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
        (self.root / drive.ROLES / '卡牌系列/001 甲').mkdir(parents=True)
        self.assertEqual(model.series_names(self.root), ['卡牌系列', '水浒写实版'])
        model.ensure_library(self.root, '水浒写实版'); model.ensure_library(self.root, '卡牌系列')
        self.assertIn('# 卡牌系列 风格规范', model.current_style(self.root, '卡牌系列'))
        with self.assertRaises(ValueError):model.library(self.root, '不存在的系列')
        # Water Margin and Three Kingdoms are the owner's character illustration and share one library.
        self.assertEqual(model.family(self.root, '三国'), ['水浒写实版', '三国'])
        self.assertEqual((model.home(self.root, '三国'), model.home(self.root, '卡牌系列')), ('水浒写实版', '卡牌系列'))
        with self.assertRaises(ValueError):model.library(self.root, '三国')
        (self.root / drive.ROLES / '三国/001 关羽/关羽 定稿.png').write_bytes(b'\x89PNG synthetic')
        self.assertEqual(sorted(w['path'].split('/')[1] for w in model.suggested_exemplars(self.root, '水浒写实版')), ['三国', '水浒写实版'])
        self.assertEqual(model.suggested_exemplars(self.root, '卡牌系列'), [])

    def old_library(self, series='三国'):
        """A library the series kept for itself before it shared one, as an earlier version wrote it."""
        from desktop.style import bible, rules
        old = self.root / storage.STYLE_ROOT / series; (old / 'roles').mkdir(parents=True)
        text = rules.replace_section(model.template(series).decode('utf-8'), 'face',
                                     '- 五官立体，眼神带出性格（依据：001 关羽 · 2026-11-01；本人确认）\n- 胡须要有分量，不画成一片')
        (old / model.STYLE).write_text(rules.replace_section(text, 'brushwork', '金属要有磨损。'), encoding='utf-8')
        dump = lambda name, doc: (old / name).write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
        dump(rules.CONFIRMED, dict(schema=rules.CONFIRMED_SCHEMA, series=series, messages=['m1', 'm2']))
        dump(bible.DECISIONS, dict(schema=bible.SCHEMA, series=series, rules={
            'brushwork.brush': dict(status='accepted', statement='笔触要看得见'), 'depth.mist': dict(status='rejected'),
            'face.skin': dict(status='accepted', statement='三国的说法')}))
        picture = self.root / drive.ROLES / series / '001 关羽/关羽 定稿.png'; picture.write_bytes(b'\x89PNG guan yu')
        rel = picture.relative_to(self.root).as_posix()
        dump(model.EXEMPLARS, dict(schema=model.EXEMPLAR_SCHEMA, series=series, items=[
            dict(path=rel, sha256=storage.file_hash(picture), bytes=picture.stat().st_size, note='三国代表作'),
            dict(path=f'{drive.ROLES}/{series}/001 关羽/已不存在.png', sha256='0' * 64, bytes=1, note='')]))
        (old / 'roles/001 关羽.md').write_text('# 001 关羽\n\n本人已填写', encoding='utf-8')
        return old, rel

    def test_norms_of_the_library_a_series_kept_for_itself_are_taken_into_the_shared_one_once(self):
        from desktop.style import bible, collect, rules
        water = '水浒写实版'
        old, rel = self.old_library()
        before = {p.relative_to(old).as_posix(): p.read_bytes() for p in old.rglob('*') if p.is_file()}
        model.ensure_library(self.root, water)
        rules.save_section(self.root, water, 'face', '- 五官立体、眼神带出性格。（依据：024 武松 · 2026-10-01；已核实采用）')
        rules.set_confirmed(self.root, water, 'm1')
        bible.decide(self.root, water, 'face.skin', statement='皮肤不磨皮')
        mine = f'{drive.ROLES}/水浒写实版/001 宋江/定稿.png'
        model.set_exemplars(self.root, water, [mine])
        self.assertEqual(collect.absorb(self.root, water), {'三国': 6})
        parts = rules.sections(model.current_style(self.root, water))
        self.assertEqual(parts['face'].splitlines(), ['- 五官立体、眼神带出性格。（依据：024 武松 · 2026-10-01；已核实采用）', '- 胡须要有分量，不画成一片'],
                         'the same rule in other words of punctuation or with other evidence is not added twice')
        self.assertEqual((parts['brushwork'], parts['depth']), ('金属要有磨损。', rules.PENDING))
        self.assertEqual(rules.confirmed(self.root, water), {'m1', 'm2'})
        self.assertEqual(bible.decisions(self.root, water), {'face.skin': dict(statement='皮肤不磨皮'),
                                                              'brushwork.brush': dict(status='accepted', statement='笔触要看得见')},
                         'the shared library keeps its own; a refusal is not carried over')
        self.assertEqual([(i['path'], i['note']) for i in model.exemplars(self.root, water)], [(mine, ''), (rel, '三国代表作')])
        dossier = model.role_dossier(self.root, '三国/001 关羽')
        self.assertEqual((dossier.parent.parent.name, dossier.read_text(encoding='utf-8')), (water, '# 001 关羽\n\n本人已填写'))
        self.assertEqual({p.relative_to(old).as_posix(): p.read_bytes() for p in old.rglob('*') if p.is_file()}, before,
                         'the old folder is only read')
        self.assertEqual(collect.merged(self.root, water)['三国']['rules'], 2)
        # Once: what she removes from the shared library afterwards stays removed, and nothing is doubled.
        rules.save_section(self.root, water, 'brushwork', '')
        self.assertEqual(collect.absorb(self.root, water), {})
        self.assertEqual(rules.sections(model.current_style(self.root, water))['brushwork'], rules.PENDING)
        self.assertEqual(len(model.exemplars(self.root, water)), 2)

    def test_a_shared_library_without_chosen_exemplars_keeps_suggesting_and_a_dossier_is_found_without_the_merge(self):
        from desktop.style import collect
        water = '水浒写实版'
        old, rel = self.old_library()
        self.assertEqual(model.role_dossier(self.root, '三国/001 关羽').read_text(encoding='utf-8'), '# 001 关羽\n\n本人已填写',
                         'her dossier is used even before anything was merged')
        self.assertEqual(collect.absorb(self.root, water), {'三国': 7})       # 3 rule lines, 2 confirmations, 2 decisions
        self.assertEqual(model.exemplars(self.root, water), [], 'three picks of one series do not replace the automatic choice for both')
        self.assertEqual(sorted(w['path'].split('/')[1] for w in model.suggested_exemplars(self.root, water)), ['三国', '水浒写实版'])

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
        for bad in (['05_软件程序/a.png'], [f'{drive.ROLES}/水浒写实版/001 宋江/无此文件.png'], [rel, rel]):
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
            with self.assertRaises(ValueError):metrics.for_work(root, '水浒写实版', '05_软件程序/x.png')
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
        (self.root / drive.SOFTWARE / drive.COMPONENTS).mkdir()          # what only the owner's archive has
        with self.assertRaises(RuntimeError):self.preview.archive()
        (self.root / drive.SOFTWARE / drive.COMPONENTS).rmdir()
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
                    adoption=adoption, author='本人设计指导', comparison=f'01_角色创作档案/{role}/c{n[0]}.png' if adoption == 'verified' else '')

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
            with self.assertRaises(ValueError):thumbs.thumbnail(root, '05_软件程序/x.png', 320, cache)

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


class RealArchiveInPreview(unittest.TestCase):
    """The preview may read the owner's archive, and writes only into its own folder."""
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.real, self.base = Path(tmp.name) / 'real', Path(tmp.name) / 'runtime'
        from desktop import preview
        self.preview = preview
        with unittest.mock.patch.dict(os.environ, {'ARTARCHIVE_PROFILE': '', 'ARTARCHIVE_PREVIEW_SOURCE': ''}):
            self.real.mkdir()
            preview.build(self.real)             # stands in for the real library, built outside preview mode
        import shutil
        shutil.rmtree(self.real / storage.STYLE_ROOT); shutil.rmtree(self.real / storage.PACK_ROOT)
        patcher = unittest.mock.patch.dict(os.environ, {'ARTARCHIVE_PROFILE': 'preview', 'ARTARCHIVE_PREVIEW_ROOT': str(self.base),
                                                        'ARTARCHIVE_PREVIEW_SOURCE': str(self.real)})
        patcher.start(); self.addCleanup(patcher.stop)

    def tree(self):
        return {p.relative_to(self.real).as_posix(): (storage.file_hash(p), p.stat().st_mtime_ns)
                for p in self.real.rglob('*') if p.is_file()}

    def test_every_write_lands_in_the_preview_folder(self):
        from desktop.style import analysis, bible, collect, thumbs
        series, before = self.preview.SERIES, self.tree()
        self.assertEqual(self.preview.source(), self.real)
        doc, skipped = collect.refresh(self.real, None, series)      # no account: read whichever owner folder exists
        self.assertEqual(skipped, [])
        self.assertGreater(doc['counts']['verified'], 5)
        works = model.suggested_exemplars(self.real, series)
        self.assertEqual(len(works), 4, 'three Water Margin roles and the Three Kingdoms role that shares the library')
        self.assertTrue(all('定稿' in w['path'] and w['suggested'] for w in works), 'finals are preferred over sketches')
        model.set_exemplars(self.real, series, [works[0]['path']])
        bible.decide(self.real, series, 'depth.mist', scope='role')
        folder = analysis.make_pack(self.real, series, doc, works, bible.CHAPTERS, [])
        self.assertTrue(thumbs.thumbnail(self.real, works[0]['path'], 320, self.base / 'cache'))
        self.assertEqual(self.tree(), before, 'the real archive is byte for byte as it was')
        overlay = self.preview.overlay()
        self.assertTrue(folder.is_relative_to(overlay) and overlay.is_relative_to(self.base))
        self.assertTrue((overlay / storage.STYLE_ROOT / series / 'feedback.json').is_file())
        self.assertEqual(collect.saved(self.real, series)['counts'], doc['counts'])

    def test_other_real_folders_are_refused_and_sample_mode_hides_the_archive(self):
        with TemporaryDirectory() as other:
            (Path(other) / drive.ROLES / '系列').mkdir(parents=True)
            with self.assertRaises(ValueError):model.ensure_library(Path(other), '系列')
        self.preview.set_data_mode('sample')
        self.assertIsNone(self.preview.source())
        with self.assertRaises(ValueError):model.ensure_library(self.real, self.preview.SERIES)
        self.preview.set_data_mode('real')
        self.assertEqual(self.preview.source(), self.real)
        self.assertNotEqual(drive.locate(), self.real, 'the rest of the program still sees only the synthetic archive')


class StyleAnalysis(unittest.TestCase):
    """The Codex task pack and what is accepted back from it."""
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        patcher = unittest.mock.patch.dict(os.environ, {'ARTARCHIVE_PROFILE': 'preview', 'ARTARCHIVE_PREVIEW_ROOT': tmp.name,
                                                        'ARTARCHIVE_PREVIEW_SOURCE': ''})
        patcher.start(); self.addCleanup(patcher.stop)
        from desktop import preview
        from desktop.style import analysis, bible, collect
        self.analysis, self.bible, self.series = analysis, bible, preview.SERIES
        self.root = preview.archive()
        self.doc = collect.saved(self.root, self.series)
        self.works = model.exemplars(self.root, self.series)

    def pack(self, stamp):
        from datetime import datetime, timezone
        return self.analysis.make_pack(self.root, self.series, self.doc, self.works, self.bible.CHAPTERS, [],
                                       datetime(2027, 1, stamp, tzinfo=timezone.utc))

    def answer(self, folder, rules, conflicts=()):
        (folder / 'output' / 'analysis.json').write_text(json.dumps(dict(
            schema=self.analysis.SCHEMA, summary='s', rules=rules, conflicts=list(conflicts))), encoding='utf-8')
        found = self.analysis.import_result(self.root, self.series, folder, self.bible.CHAPTERS)
        book = self.bible.build(self.doc, {}, found)
        return found, {r['id']: r for c in book['chapters'] for r in c['rules']}, book

    def test_pack_holds_reduced_copies_and_the_owner_words_only(self):
        folder = self.pack(1)
        comments = json.loads((folder / 'input' / 'comments.json').read_bytes())
        self.assertEqual(len(comments), 18)
        self.assertEqual({c['adoption'] for c in comments}, {'已在定稿中核实保留', '未核实是否采用'})
        paired = [c for c in comments if 'before' in c]
        self.assertTrue(paired and all(c['adoption'] != '未核实是否采用' for c in paired))
        for name in ('AGENTS.md', 'pack.json', 'input/works.json', 'input/roles.json', 'output/示例.json'):
            self.assertTrue((folder / name).is_file(), name)
        pictures = list((folder / 'images').rglob('*.jpg'))
        self.assertEqual(len(pictures), 3 + 2 * len(paired))
        for picture in pictures:
            with Image.open(picture) as image:self.assertLessEqual(max(image.size), self.analysis.WORK_EDGE)
        text = (folder / 'AGENTS.md').read_text(encoding='utf-8')
        for word in ('applies_when', 'not_when', '未核实', 'output/analysis.json'):self.assertIn(word, text)
        self.assertEqual(self.analysis.packs(self.root, self.series)[0], folder)
        # A picture is named after the character it belongs to, not after the subfolder it happens to lie in.
        from desktop.style import model
        works = json.loads((folder / 'input' / 'works.json').read_bytes())
        roles = {role.split('/', 1)[1] for role in drive.role_dirs(self.root) if role.split('/', 1)[0] == self.series}
        self.assertTrue(works and all(work['role'] in roles for work in works), works)
        self.assertEqual(model.work_role('01_角色创作档案/水浒传108将/014 武松/1.源文档/定稿.png'), '014 武松')
        self.assertEqual(model.work_role('01_角色创作档案/水浒传108将/014 武松/3.交付物件/正式/武松.png'), '014 武松')
        self.assertEqual(model.work_role('00_待处理导入资料/某图.png'), '')

    def test_findings_are_checked_against_the_archive(self):
        folder = self.pack(2)
        comments = json.loads((folder / 'input' / 'comments.json').read_bytes())
        pick = lambda word: next(c['id'] for c in comments if word in c['text'])
        base = dict(chapter='face', guidance='g', applies_when='硬汉角色', not_when='年轻俊美的角色', works=['w01', 'w99'])
        found, rules, book = self.answer(folder, [
            {**base, 'id': 'proven', 'title': '风霜', 'scope': 'series', 'evidence': [pick('风霜'), pick('皱纹'), 'q-invented']},
            {**base, 'id': 'one-role', 'title': '魁梧', 'scope': 'series', 'evidence': [pick('魁梧')]},
            {**base, 'id': 'unadopted', 'title': '仰视', 'scope': 'series', 'evidence': [pick('仰视'), pick('枪尖')]},
            {**base, 'id': 'ai-only', 'title': 'AI 自己的想法', 'scope': 'series', 'evidence': [], 'adoption': 'verified',
             'status': 'established', 'chapter': 'not-a-chapter', 'chapter_title': '色彩'},
            {**base, 'id': 'asks', 'title': '雾', 'scope': 'series', 'evidence': [pick('远景的山'), pick('飘动的雾')], 'needs_owner': '室内场景也要雾吗？'},
            {**base, 'id': 'Bad Id!', 'title': 'x', 'evidence': []}, {**base, 'id': 'proven', 'title': 'duplicate', 'evidence': []},
        ], [dict(evidence=[pick('凶狠'), pick('不要太凶')], note='n', question='q'), dict(evidence=[pick('凶狠'), 'q-invented'], note='n')])
        self.assertEqual([r['id'] for r in found['rules']], ['proven', 'one-role', 'unadopted', 'ai-only', 'asks'])
        self.assertEqual(found['dropped'], 3, 'the invented comment and the two unusable rules')
        self.assertEqual(found['rules'][0]['works'], ['w01'])
        proven = rules['ai.proven']
        self.assertEqual((proven['status'], proven['scope'], proven['adopted']), ('established', 'series', 2))
        self.assertEqual((proven['applies_when'], proven['not_when']), ('硬汉角色', '年轻俊美的角色'))
        self.assertTrue(proven['pairs'] and proven['works'])
        self.assertEqual(rules['ai.one-role']['scope'], 'role', 'one character is not a series rule')
        self.assertEqual(rules['ai.unadopted']['status'], 'review', 'comments that were never adopted do not establish a rule')
        self.assertEqual((rules['ai.ai-only']['status'], rules['ai.ai-only']['dimension']), ('review', 'other'))
        self.assertEqual(rules['ai.ai-only']['quotes'], [])
        self.assertEqual((rules['ai.asks']['status'], rules['ai.asks']['question']), ('review', '室内场景也要雾吗？'))
        self.assertEqual(len(book['conflicts']), 1)
        self.assertEqual(book['source'], 'analysis')
        established = [r for r in rules.values() if r['status'] == 'established']
        self.assertTrue(all(r['adopted'] for r in established), 'nothing is established without an adopted comment of the owner')
        # the owner settles a question and a conflict; both stay settled
        self.bible.decide(self.root, self.series, 'ai.ai-only', status='rejected')
        self.bible.decide(self.root, self.series, book['conflicts'][0]['id'], status='accepted')
        again = self.bible.build(self.doc, self.bible.decisions(self.root, self.series), found)
        self.assertEqual(again['conflicts'], [])
        self.assertNotIn('ai.ai-only', [r['id'] for r in again['review']])

    def test_results_are_versioned_and_bad_ones_change_nothing(self):
        folder = self.pack(3)
        first = self.analysis.current(self.root, self.series)
        self.assertIsNone(self.analysis.waiting(self.root, self.series))
        for bad in ('not json', json.dumps(dict(schema='other', rules=[])), json.dumps(dict(schema=self.analysis.SCHEMA))):
            (folder / 'output' / 'analysis.json').write_text(bad, encoding='utf-8')
            with self.assertRaises(ValueError):self.analysis.import_result(self.root, self.series, folder, self.bible.CHAPTERS)
        self.assertEqual(self.analysis.current(self.root, self.series), first)
        (folder / 'output' / 'analysis.json').write_text(json.dumps(dict(schema=self.analysis.SCHEMA, rules=[])), encoding='utf-8')
        self.assertEqual(self.analysis.waiting(self.root, self.series), folder)
        self.analysis.import_result(self.root, self.series, folder, self.bible.CHAPTERS)
        self.assertIsNone(self.analysis.waiting(self.root, self.series), 'a result is taken in once')
        kept = list((self.root / storage.STYLE_ROOT / self.series / 'versions' / 'analysis').glob('*.json'))
        self.assertEqual(len(kept), 2, 'the sample analysis it replaced is kept beside the new one')

    def test_sample_shows_conditions_and_asks_only_what_is_unsettled(self):
        book = self.bible.build(self.doc, {}, self.analysis.current(self.root, self.series))
        rules = {r['id']: r for c in book['chapters'] for r in c['rules']}
        self.assertIn('年轻俊美', rules['ai.weathered-skin']['not_when'])
        self.assertEqual(rules['ai.fierce-eyes']['scope'], 'role')
        self.assertEqual({r['id'] for r in book['review']}, {'ai.detail-hierarchy', 'ai.restrained-effects', 'ai.warm-figure-cool-ground'})
        self.assertEqual(len(book['conflicts']), 1)
        self.assertEqual([c['key'] for c in book['chapters']][-1], 'other')


if __name__ == '__main__':
    unittest.main()
