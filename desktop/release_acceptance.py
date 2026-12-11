"""0.6.0 in release mode: the style library works on the owner's archive, leaves every existing file alone,
and what it adds does not disturb 0.5.1 after a rollback (synthetic folders only)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import unittest.mock

from desktop import arrangement, drive, preview
from desktop.style import storage

PREVIOUS = '6838c15'        # the commit released as 0.5.1
REPO = Path(__file__).resolve().parents[1]
SCAN = """import json, os, sys, types
from pathlib import Path
if os.name != 'nt':            # the program is Windows-only; off Windows the tests stand in for its file locking
    for name in ('msvcrt', 'winreg'):
        sys.modules[name] = types.ModuleType(name)
    sys.modules['msvcrt'].locking = lambda *a: None
    sys.modules['msvcrt'].LK_NBLCK = sys.modules['msvcrt'].LK_UNLCK = sys.modules['msvcrt'].LK_LOCK = 0
from desktop import drive, library
root = Path(sys.argv[1])
rows, issues = library.scan(root)
from desktop.store import Store
print(json.dumps({'roles': drive.role_dirs(root), 'issues': issues, 'settings': Store(Path(sys.argv[2])).pref(),
                  'files': sorted((r['rel'], r.get('sha256') or r.get('hash') or '', r.get('state', '')) for r in rows)},
                 ensure_ascii=False))
"""


class ReleaseMode(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / 'library'
        patcher = unittest.mock.patch.dict(os.environ, {'ARTARCHIVE_PROFILE': '', 'ARTARCHIVE_PREVIEW_ROOT': '',
                                                        'ARTARCHIVE_PREVIEW_SOURCE': '', 'ARTARCHIVE_RUNTIME_ROOT': ''})
        patcher.start(); self.addCleanup(patcher.stop)
        self.assertFalse(preview.active())
        self.root.mkdir()
        preview.build(self.root)          # stands in for the owner's archive as 0.5.1 left it:
        for added in (storage.STYLE_ROOT, storage.PACK_ROOT):       # no style library, no task packs yet
            shutil.rmtree(self.root / added)

    def tree(self):
        return {p.relative_to(self.root).as_posix(): storage.file_hash(p) for p in self.root.rglob('*')
                if p.is_file() and p.name != arrangement.NOTE}

    def use_everything(self):
        """One pass through what the owner does in 0.6.0: organize, exemplars, decisions, analysis, rules, packs."""
        from desktop.style import analysis, bible, brief, collect, creation, layers, model
        series = preview.SERIES
        doc, skipped = collect.refresh(self.root, None, series)
        self.assertEqual(skipped, [])
        self.assertGreater(doc['counts']['verified'], 5, "the owner's adopted comments are found in release mode")
        works = model.suggested_exemplars(self.root, series)
        model.set_exemplars(self.root, series, [w['path'] for w in works])
        bible.decide(self.root, series, 'depth.mist', scope='role')
        found = preview.sample_analysis(self.root)
        self.assertTrue(found['rules'])
        names = model.series_names(self.root)
        layers.add_rule(self.root, names, dict(layer='personal', text='面部结构先于装饰'))
        layers.add_rule(self.root, names, dict(layer='series', series=series, text='兵器不遮挡面部'))
        brief.sync(self.root, series)
        role = next(r for r in drive.role_dirs(self.root) if r.startswith(series + '/'))
        return creation.make_pack(self.root, role), analysis.packs(self.root, series)[0]

    def test_existing_files_are_untouched_and_new_ones_stay_in_the_support_folders(self):
        before = self.tree()
        pack, analysis_pack = self.use_everything()
        after = self.tree()
        self.assertEqual({k: v for k, v in after.items() if k in before}, before, 'no existing file changed or disappeared')
        added = sorted(set(after) - set(before))
        self.assertTrue(added)
        allowed = (storage.STYLE_ROOT + '/', storage.PACK_ROOT + '/', '/'.join(storage.RESULTS) + '/')
        self.assertEqual([path for path in added if not path.startswith(allowed)], [],
                         'everything new is in the style library, the task packs or the results inbox')
        self.assertTrue(pack.is_relative_to(self.root / storage.PACK_ROOT) and analysis_pack.is_dir())
        artwork = [p for p in before if p.startswith(drive.ROLES + '/')]
        self.assertGreater(len(artwork), 10)

    def previous(self):
        """The 0.5.1 sources, or None when this checkout does not have that commit."""
        folder = self.tmp / 'previous'
        folder.mkdir()
        archive = subprocess.run(['git', '-C', str(REPO), 'archive', PREVIOUS, 'desktop', 'app'], capture_output=True)
        if archive.returncode:
            return None
        subprocess.run(['tar', '-x', '-C', str(folder)], input=archive.stdout, check=True)
        return folder

    def seen_by_previous(self, sources):
        done = subprocess.run([sys.executable, '-c', SCAN, str(self.root), str(self.tmp / 'profile')], cwd=sources, capture_output=True,
                              env={**os.environ, 'PYTHONPATH': str(sources), 'PYTHONIOENCODING': 'utf-8'})
        self.assertEqual(done.returncode, 0, done.stderr.decode('utf-8', 'replace')[-600:])
        return json.loads(done.stdout.decode('utf-8'))

    def test_after_a_rollback_0_5_1_sees_the_archive_exactly_as_before(self):
        # A version from before the six folders knows the archive only under its former names, so a rollback
        # that far first undoes the rearrangement (python -m desktop.arrangement --back).
        sources = self.previous()
        if sources is None:
            self.skipTest('the 0.5.1 commit is not in this checkout')
        from desktop.store import Store
        Store(self.tmp / 'profile').set_theme('奶油樱粉')            # this computer's settings as 0.5.1 left them
        arrangement.back(self.root)                     # the archive as 0.5.1 left it
        before = self.seen_by_previous(sources)
        self.assertGreater(len(before['files']), 5)
        arrangement.run(self.root)
        self.assertTrue(drive.arranged(self.root))
        self.use_everything()
        Store(self.tmp / 'profile').set_pref('skills', 'on')         # a choice only 0.6.0 knows
        tree = self.tree()
        arrangement.back(self.root)
        after = self.seen_by_previous(sources)          # 0.5.1 reading an archive that today's version has been used on
        self.assertEqual(after.pop('settings')['theme'], before.pop('settings')['theme'], '0.5.1 still reads this computer\'s settings')
        self.assertEqual(after, before, '0.5.1 lists the same roles and files, with no new issues')
        # ...and going forward again, today's version finds its own data intact.
        arrangement.run(self.root)
        self.assertEqual(self.tree(), tree, 'undoing and repeating the rearrangement loses and alters nothing')
        from desktop.style import bible, collect, layers, model
        self.assertGreater(collect.saved(self.root, preview.SERIES)['counts']['verified'], 5)
        self.assertEqual(len(model.exemplars(self.root, preview.SERIES)), 4)       # three Water Margin roles and 蔡文姬, who shares the library
        rules = layers.read(self.root)
        self.assertIn('面部结构先于装饰', json.dumps(rules, ensure_ascii=False))

class ReleaseNotes(unittest.TestCase):
    def test_the_current_version_has_notes_for_the_owner(self):
        from desktop.cloud import VERSION
        from desktop.release_notes import NOTES
        self.assertEqual(NOTES[0][0], VERSION, 'add a few lines to desktop/release_notes.py when the version changes')
        self.assertTrue(NOTES[0][2] and all(line.strip() for line in NOTES[0][2]))
        changelog = (REPO / 'CHANGELOG.md').read_text(encoding='utf-8') if (REPO / 'CHANGELOG.md').is_file() else '## ' + VERSION
        self.assertIn('## ' + VERSION, changelog)


CHECK = """import os, subprocess, sys, types      # subprocess first: it must see the real platform
from pathlib import Path
if os.name != 'nt':
    for name in ('msvcrt', 'winreg'):
        sys.modules[name] = types.ModuleType(name)
    sys.modules['msvcrt'].locking = lambda *a: None
    sys.modules['msvcrt'].LK_NBLCK = sys.modules['msvcrt'].LK_UNLCK = sys.modules['msvcrt'].LK_LOCK = 0
from desktop import drive
archive = Path(sys.argv[1])
drive.locate = lambda: archive            # stands in for the mounted Drive
sys.argv = ['release_check', '--series', sys.argv[2]]
from maintenance import release_check
release_check.main()
"""


class RealLayout(unittest.TestCase):
    """The owner's archive keeps a role's pictures in sub-folders and may not have any linked session yet."""
    def setUp(self):
        holder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        self.root = self.tmp / 'archive'
        patcher = unittest.mock.patch.dict(os.environ, {'ARTARCHIVE_PROFILE': '', 'ARTARCHIVE_PREVIEW_ROOT': '',
                                                        'ARTARCHIVE_PREVIEW_SOURCE': '', 'ARTARCHIVE_RUNTIME_ROOT': ''})
        patcher.start(); self.addCleanup(patcher.stop)
        self.series = preview.SERIES
        for folder in drive.CREATIVE + drive.MAINTENANCE:
            (self.root / folder).mkdir(parents=True)
        for number, name in (('006', '林冲'), ('014', '武松')):
            role = self.root / drive.ROLES / self.series / (number + name)
            for sub in ('1.源文档', '2.创作档案/过程图', '3.交付物件'):
                (role / sub).mkdir(parents=True)
            (role / '1.源文档' / (name + '.psd')).write_bytes(b'8BPS synthetic')
            preview.picture(role / '1.源文档' / (name + '.png'), name, (90, 80, 70), '成稿')
            preview.picture(role / '1.源文档' / (name + '-局部修改.png'), name, (90, 80, 70), '局部')
            preview.picture(role / '2.创作档案' / '过程图' / (name + '-迭代3.png'), name, (60, 60, 60), '迭代')

    def check(self, root):
        done = subprocess.run([sys.executable, '-c', CHECK, str(root), '水浒'], cwd=REPO, capture_output=True,
                              env={**os.environ, 'PYTHONPATH': str(REPO), 'PYTHONIOENCODING': 'utf-8', 'TMPDIR': str(self.tmp)})
        text = done.stdout.decode('utf-8', 'replace')
        self.assertIn('{', text, done.stderr.decode('utf-8', 'replace')[-800:])
        return done.returncode, json.loads(text[text.index('{'):text.rindex('}') + 1])

    def test_finished_pictures_are_found_in_sub_folders_and_process_material_is_left_out(self):
        from desktop.style import model
        works = model.suggested_exemplars(self.root, self.series)
        self.assertEqual([w['path'].split('/', 2)[2] for w in works], ['006林冲/1.源文档/林冲.png', '014武松/1.源文档/武松.png'])
        role = self.root / drive.ROLES / self.series / '014武松'
        preview.picture(role / '3.交付物件' / '武松-交付.png', '武松', (90, 80, 70), '交付')
        self.assertIn('014武松/3.交付物件/武松-交付.png', [w['path'].split('/', 2)[2] for w in model.suggested_exemplars(self.root, self.series)])
        only = self.root / drive.ROLES / self.series / '023只有过程'
        (only / '2.创作档案').mkdir(parents=True)
        preview.picture(only / '2.创作档案' / '迭代1.png', '过程', (60, 60, 60), '迭代')
        self.assertEqual(len(model.suggested_exemplars(self.root, self.series)), 2, 'process pictures are never suggested')

    def test_check_passes_without_linked_sessions_and_says_so(self):
        before = {p.relative_to(self.root).as_posix(): storage.file_hash(p) for p in self.root.rglob('*') if p.is_file()}
        code, report = self.check(self.root)
        self.assertEqual((code, report['passed'], report['problems']), (0, True, []))
        self.assertEqual(report['suggested_exemplars'], 2)
        self.assertEqual(report['thumbnails_made'], 2)
        self.assertTrue(any('还没有关联过 Codex 会话' in note for note in report['notices']))
        self.assertEqual(report['structure']['roles_with_pictures_in'], {'1.源文档': 2})
        self.assertEqual(report['structure']['records']['record_files'], 0)
        after = {p.relative_to(self.root).as_posix(): storage.file_hash(p) for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(after, before, 'the archive is only read')

    def test_check_passes_on_an_archive_that_is_not_rearranged_yet(self):
        # The release computer checks the real archive before publishing the version that offers the rearrangement.
        for old, new in drive.FORMER.items():
            os.rename(self.root / new, self.root / old)
        for name in drive.RETIRED:
            (self.root / name).mkdir()
        copies = self.root / '02_Codex原始记录' / '完整会话'
        copies.mkdir()
        (copies / 'session.jsonl').write_bytes(b'x' * 4096)
        before = {p.relative_to(self.root).as_posix(): storage.file_hash(p) for p in self.root.rglob('*') if p.is_file()}
        code, report = self.check(self.root)
        self.assertEqual((code, report['passed'], report['problems']), (0, True, []))
        self.assertEqual(report['suggested_exemplars'], 2)
        plan = report['arrangement']
        self.assertEqual((plan['arranged'], plan['former_names'], plan['conflicts']), (False, True, 0))
        self.assertEqual(plan['kinds'], {'drop': 5, 'rename': 6, 'retire': 1})
        self.assertEqual(plan['files_put_away'], 1)
        after = {p.relative_to(self.root).as_posix(): storage.file_hash(p) for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(after, before, 'the archive is only read')
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), sorted((*drive.FORMER, *drive.RETIRED)))

    def test_check_reads_existing_records_and_fails_without_any_finished_picture(self):
        sample = self.tmp / 'sample'
        sample.mkdir()
        preview.build(sample)
        code, report = self.check(sample)
        self.assertEqual((code, report['notices']), (0, []))
        self.assertGreater(report['comments']['verified'], 5)
        self.assertGreater(report['structure']['records']['record_files'], 0)
        for file in list((self.root / drive.ROLES).rglob('*.png')):
            if '2.创作档案' not in file.parts:
                file.unlink()
        code, report = self.check(self.root)
        self.assertEqual(code, 1)
        self.assertEqual(report['problems'], ['没有找到可以展示的成品图'])


if __name__ == '__main__':
    unittest.main()
