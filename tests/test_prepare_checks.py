"""Isolated-check preparation uses only neutral catalogs and preserves source files."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import prepare_checks as checks


class PrepareChecksTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'source'
        self.root.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        (self.root / 'server.py').write_text('# neutral source\n')
        subprocess.run(['git', '-C', str(self.root), 'add', 'server.py'], check=True)
        self.dest = self.base / 'checks'

    def test_fresh_clone_gets_generated_catalog_without_private_data(self):
        for name in checks.PRIVATE:
            (self.root / name).write_text('synthetic private bytes')
        (self.root / '.venv').mkdir()
        before = {name: checks.stamp(self.root / name) for name in checks.PRIVATE}
        checks.prepare(self.dest, self.root)
        self.assertEqual(json.loads((self.dest / 'prompts.json').read_text()), checks.neutral_catalog())
        self.assertEqual((self.dest / 'prompts.json').read_bytes(),
                         (self.dest / 'workspaces/test/prompts.json').read_bytes())
        self.assertFalse((self.dest / 'config.json').exists())
        self.assertFalse((self.dest / 'history.jsonl').exists())
        self.assertTrue((self.dest / '.venv').is_symlink())
        self.assertEqual(json.loads((self.dest / 'model_updates.json').read_text()), {'known': [], 'pending': []})
        for name in checks.PRIVATE:
            self.assertEqual((self.base / 'checks-backup' / name).read_text(), 'synthetic private bytes')
            self.assertEqual(checks.stamp(self.root / name), before[name])
        checks.verify(self.dest)

    def test_existing_neutral_test_catalog_is_copied_without_editing_it(self):
        catalog = self.root / 'workspaces/test/prompts.json'
        catalog.parent.mkdir(parents=True)
        catalog.write_text('[{"id":"example","text":"A ceramic cup on a shelf."}]\n')
        other = self.root / 'workspaces/other/history.jsonl'
        other.parent.mkdir()
        other.write_text('synthetic private history')
        checks.prepare(self.dest, self.root)
        self.assertEqual((self.dest / 'prompts.json').read_bytes(), catalog.read_bytes())
        self.assertFalse((self.dest / 'workspaces/other').exists())
        self.assertEqual((self.base / 'checks-backup/workspaces/other/history.jsonl').read_bytes(), other.read_bytes())
        checks.verify(self.dest)

    def test_refuses_existing_destination_or_source_subfolder(self):
        self.dest.mkdir()
        for dest in (self.dest, self.root, self.root / 'checks', self.base):
            with self.subTest(dest=dest), self.assertRaises(ValueError):
                checks.prepare(dest, self.root)

    def test_verification_detects_new_or_changed_private_files(self):
        checks.prepare(self.dest, self.root)
        (self.root / 'config.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'config.json'):
            checks.verify(self.dest)

    def test_refuses_tracked_private_data(self):
        (self.root / 'config.json').write_text('{}')
        subprocess.run(['git', '-C', str(self.root), 'add', 'config.json'], check=True)
        with self.assertRaisesRegex(ValueError, 'Private data must not be tracked'):
            checks.prepare(self.dest, self.root)

    def track_link(self, name, target):
        link = self.root / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
        subprocess.run(['git', '-C', str(self.root), 'add', name], check=True)

    def test_symlink_inside_the_source_points_at_the_copys_own_files(self):
        skill = self.root / '.agents/skills/example'
        skill.mkdir(parents=True)
        (skill / 'SKILL.md').write_text('neutral skill')
        subprocess.run(['git', '-C', str(self.root), 'add', '.agents'], check=True)
        self.track_link('.claude/skills/example', '../../.agents/skills/example')
        checks.prepare(self.dest, self.root)
        copied = self.dest / '.claude/skills/example'
        self.assertTrue(copied.is_symlink())
        self.assertEqual(copied.resolve(), (self.dest / '.agents/skills/example').resolve())
        self.assertEqual((copied / 'SKILL.md').read_text(), 'neutral skill')

    def test_refuses_symlinks_that_leave_the_source_or_reach_private_data(self):
        (self.base / 'outside.txt').write_text('outside')
        (self.root / 'secrets').mkdir()
        for i, (target, message) in enumerate((('../outside.txt', 'leaves the source'),
                                               (str(self.root / 'server.py'), 'leaves the source'),
                                               ('secrets', 'Private data'), ('config.json', 'Private data'))):
            with self.subTest(target=target):
                self.track_link('link', target)
                with self.assertRaisesRegex(ValueError, message):
                    checks.prepare(self.base / f'checks-{i}', self.root)
                (self.root / 'link').unlink()


if __name__ == '__main__':
    unittest.main()
