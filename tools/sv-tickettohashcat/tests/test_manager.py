from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
import uuid


HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('tickettohashcat_manager', HERE / 'files/tickettohashcat-manager.py')
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)


class TicketToHashcatTests(unittest.TestCase):
    def setUp(self):
        self.folder = HERE / ('.test-tickettohashcat-' + uuid.uuid4().hex)
        self.folder.mkdir()
        self.addCleanup(shutil.rmtree, self.folder)
        self.root = self.folder / 'opt'
        self.root_patch = patch.object(manager, 'ROOT', self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.state_patch = patch.object(manager, 'STATE', self.folder / 'state/managed.json')
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)

    def entry(self):
        return {'category': 'tickettohashcat', 'filename': 'TicketToHashcat.py', 'type': 'file',
                'url': 'https://example.test/TicketToHashcat.py'}

    def test_tool_is_downloaded_and_pinned(self):
        data = b'print("hashcat me")\n'
        entry = self.entry()
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), \
             patch.object(manager, 'fetch', return_value=data) as fetch:
            manager.configure([entry])
            target = self.root / 'TicketToHashcat.py'
            self.assertEqual(target.read_bytes(), data)
            manager.check([entry])
            manager.configure([entry])
        fetch.assert_called_once()

    def test_failed_download_leaves_no_partial_file(self):
        self.root.mkdir(parents=True)
        target = self.root / 'TicketToHashcat.py'
        target.touch()
        entry = self.entry()
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), \
             patch.object(manager, 'fetch', side_effect=RuntimeError('connection failed')):
            with self.assertRaisesRegex(RuntimeError, 'connection failed'):
                manager.configure([entry])
        self.assertEqual(target.read_bytes(), b'')
        self.assertFalse(manager.STATE.exists())
        self.assertEqual(list(self.root.iterdir()), [target])

    def test_configure_requires_root(self):
        with patch.object(manager.os, 'geteuid', return_value=1000, create=True):
            with self.assertRaisesRegex(RuntimeError, 'requires root'):
                manager.configure([self.entry()])

    def test_path_cannot_escape_root(self):
        with self.assertRaises(RuntimeError):
            manager.safe_path('../etc/passwd')
        with self.assertRaises(RuntimeError):
            manager.safe_path('sub/TicketToHashcat.py')

    def test_check_reports_missing_file(self):
        with self.assertRaisesRegex(RuntimeError, 'TicketToHashcat.py'):
            manager.check([self.entry()])

    def test_manifest_is_pinned_and_wrapper_uses_sv_impacket(self):
        manifest = json.loads((HERE / 'tickettohashcat.json').read_text())
        resources = manifest['resources']
        self.assertEqual({entry['filename'] for entry in resources}, {'TicketToHashcat.py'})
        for entry in resources:
            self.assertTrue(entry['url'].startswith('https://raw.githubusercontent.com/'))
            self.assertNotIn('/master/', entry['url'])
            self.assertNotIn('/main/', entry['url'])
            self.assertRegex(entry['version'], r'^[0-9a-f]{40}$')
        wrapper = (HERE / 'files/tickettohashcat').read_text()
        self.assertIn('/opt/sv-impacket/bin/python3', wrapper)
        self.assertIn('/opt/sv-tickettohashcat/TicketToHashcat.py', wrapper)
        self.assertNotIn('/usr/bin/python3', wrapper)
        self.assertNotIn('/usr/share/tools', wrapper)
        control = (HERE / 'debian/control').read_text()
        self.assertIn('sv-impacket', control)
        self.assertNotIn('python3-impacket', control)
        self.assertNotIn('python3-pyasn1', control)
        catalog = json.loads((HERE / 'catalog.d/tickettohashcat.json').read_text())
        self.assertEqual(catalog['executables'], ['tickettohashcat'])
        self.assertEqual(catalog['isolation']['prefix'], '/opt/sv-tickettohashcat')

    def test_wrapper_handles_help_and_bad_arguments_without_a_traceback(self):
        wrapper = str(HERE / 'files/tickettohashcat')
        no_args = subprocess.run(['sh', wrapper], capture_output=True, text=True)
        self.assertEqual(no_args.returncode, 1)
        self.assertIn('Usage:', no_args.stdout)
        for flag in ('-h', '--help'):
            result = subprocess.run(['sh', wrapper, flag], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0)
            self.assertIn('Usage:', result.stdout)
        missing = subprocess.run(['sh', wrapper, '/nonexistent/ticket.enc'], capture_output=True, text=True)
        self.assertEqual(missing.returncode, 1)
        self.assertIn('ticket file not found', missing.stderr)
        self.assertNotIn('Traceback', missing.stdout + missing.stderr)
        too_many = subprocess.run(['sh', wrapper, 'a', 'b'], capture_output=True, text=True)
        self.assertEqual(too_many.returncode, 1)
        self.assertNotIn('Traceback', too_many.stdout + too_many.stderr)


if __name__ == '__main__':
    unittest.main()
