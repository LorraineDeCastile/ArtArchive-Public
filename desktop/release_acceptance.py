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

from desktop import drive, preview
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
        return {p.relative_to(self.root).as_posix(): storage.file_hash(p) for p in self.root.rglob('*') if p.is_file()}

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
        sources = self.previous()
        if sources is None:
            self.skipTest('the 0.5.1 commit is not in this checkout')
        from desktop.store import Store
        Store(self.tmp / 'profile').set_theme('奶油樱粉')            # this computer's settings as 0.5.1 left them
        before = self.seen_by_previous(sources)
        self.assertGreater(len(before['files']), 5)
        self.use_everything()
        Store(self.tmp / 'profile').set_pref('skills', 'on')         # a choice only 0.6.0 knows
        tree = self.tree()
        after = self.seen_by_previous(sources)          # 0.5.1 reading an archive that 0.6.0 has been used on
        self.assertEqual(after.pop('settings')['theme'], before.pop('settings')['theme'], '0.5.1 still reads this computer\'s settings')
        self.assertEqual(after, before, '0.5.1 lists the same roles and files, with no new issues')
        self.assertEqual(self.tree(), tree, '0.5.1 scanning does not alter what 0.6.0 wrote')
        # ...and going forward again, 0.6.0 finds its own data intact.
        from desktop.style import bible, collect, layers, model
        self.assertGreater(collect.saved(self.root, preview.SERIES)['counts']['verified'], 5)
        self.assertEqual(len(model.exemplars(self.root, preview.SERIES)), 3)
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


if __name__ == '__main__':
    unittest.main()
