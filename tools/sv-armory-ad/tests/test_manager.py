from contextlib import contextmanager
import importlib.util
import json
import io
import zipfile
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
import uuid


HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('armory_manager', HERE / 'files/manager.py')
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)


class ArmoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = HERE / ('.test-armory-' + uuid.uuid4().hex)
        self.folder.mkdir()
        self.addCleanup(shutil.rmtree, self.folder)
        self.collection = self.folder / 'collection'
        self.collection.mkdir()
        self.root_patch = patch.object(manager, 'ROOT', self.collection)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.state_patch = patch.object(manager, 'STATE', self.folder / 'state/managed.json')
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.legacy = self.folder / 'armory/ad'
        self.legacy_patch = patch.object(manager, 'LEGACY', self.legacy)
        self.legacy_patch.start()
        self.addCleanup(self.legacy_patch.stop)

    def entry(self, category, filename, data):
        return {'category': category, 'filename': filename, 'type': 'file',
                'url': 'https://example.test/' + filename}

    @contextmanager
    def temporary(self, **kwargs):
        folder = self.folder / ('stage-' + uuid.uuid4().hex)
        folder.mkdir()
        yield str(folder)

    def test_scripts_and_licenses_are_installed_without_execution(self):
        data = b'#!/bin/sh\nprintf test\n'
        license_data = b'Original upstream license\n'
        entries = [self.entry('linpeas', 'linpeas.sh', data), self.entry('linpeas', 'LICENSE', license_data)]
        personal = self.collection / 'personal.sh'
        personal.write_bytes(b'personal file')
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), patch.object(manager.tempfile, 'TemporaryDirectory', self.temporary), patch.object(manager, 'fetch', side_effect=[data, license_data]):
            manager.configure(entries)
        self.assertEqual((self.collection / 'linpeas/linpeas.sh').read_bytes(), data)
        self.assertEqual((self.collection / 'linpeas/LICENSE').read_bytes(), license_data)
        self.assertEqual(personal.read_bytes(), b'personal file')
        manager.check(entries)
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), patch.object(manager.tempfile, 'TemporaryDirectory', self.temporary), patch.object(manager, 'fetch') as fetch:
            manager.configure(entries)
        fetch.assert_not_called()

    def test_failed_download_does_not_replace_existing_files(self):
        previous = self.collection / 'lse/lse.exe'
        previous.parent.mkdir()
        previous.write_bytes(b'previous version')
        entries = [self.entry('lse', 'lse.exe', b'MZnew version'), self.entry('lse', 'LICENSE', b'license')]
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), patch.object(manager.tempfile, 'TemporaryDirectory', self.temporary), patch.object(manager, 'fetch', side_effect=[b'MZnew version', RuntimeError('connection failed')]):
            with self.assertRaisesRegex(RuntimeError, 'connection failed'):
                manager.configure(entries)
        self.assertEqual(previous.read_bytes(), b'previous version')
        self.assertFalse(manager.STATE.exists())

    def test_sharpwsus_and_invisi_shell_are_pinned(self):
        manifest = json.loads((HERE / 'armory-manifest.json').read_text())
        resources = {entry['category']: [] for entry in manifest['resources']}
        for entry in manifest['resources']:
            resources[entry['category']].append(entry)
        sharpwsus = resources['sharpwsus']
        self.assertEqual({entry['filename'] for entry in sharpwsus}, {'SharpWSUS.exe'})
        invisi = resources['invisi-shell']
        self.assertEqual({entry['filename'] for entry in invisi},
                          {'InvisiShellProfiler.dll', 'RunWithPathAsAdmin.bat', 'RunWithRegistryNonAdmin.bat', 'LICENSE'})
        for entry in sharpwsus + invisi:
            self.assertTrue(entry['url'].startswith('https://raw.githubusercontent.com/'))
            self.assertNotIn('/master/', entry['url'])
            self.assertNotIn('/main/', entry['url'])
            self.assertRegex(entry['version'], r'^[0-9a-f]{40}$')

    def test_tickettohashcat_is_pinned_and_installed_outside_the_shared_collection(self):
        manifest = json.loads((HERE / 'armory-manifest.json').read_text())
        self.assertTrue(all(entry['category'] != 'tickettohashcat' for entry in manifest['resources']))
        tools = manifest['opt_tools']
        self.assertEqual({tool['filename'] for tool in tools}, {'TicketToHashcat.py'})
        for tool in tools:
            self.assertTrue(tool['url'].startswith('https://raw.githubusercontent.com/'))
            self.assertNotIn('/master/', tool['url'])
            self.assertNotIn('/main/', tool['url'])
            self.assertRegex(tool['version'], r'^[0-9a-f]{40}$')
        wrapper = (HERE / 'files/tickettohashcat').read_text()
        self.assertIn('/opt/tickettohashcat/TicketToHashcat.py', wrapper)
        self.assertIn('/opt/sv-impacket/bin/python3', wrapper)
        self.assertNotIn('/usr/bin/python3', wrapper)
        self.assertNotIn('/usr/share/tools', wrapper)
        armory_list = (HERE / 'armory-ad.list').read_text()
        self.assertNotIn('tickettohashcat', armory_list)
        catalog = json.loads((HERE / 'catalog.d/armory-ad.json').read_text())
        self.assertIn('tickettohashcat', catalog['executables'])
        control = (HERE / 'debian/control').read_text()
        self.assertIn('sv-impacket', control)
        self.assertNotIn('python3-impacket', control)
        self.assertNotIn('python3-pyasn1', control)

    def test_opt_tool_is_downloaded_outside_the_shared_tools_collection(self):
        data = b'print("hashcat me")\n'
        tool = {'name': 'tickettohashcat', 'filename': 'TicketToHashcat.py',
                'url': 'https://example.test/TicketToHashcat.py'}
        opt = self.folder / 'opt'
        with patch.object(manager, 'OPT', opt), \
             patch.object(manager, 'OPT_STATE', self.folder / 'state/opt-tools.json'), \
             patch.object(manager.os, 'geteuid', return_value=0, create=True), \
             patch.object(manager, 'fetch', return_value=data) as fetch:
            manager.configure_opt_tools([tool])
            target = opt / 'tickettohashcat/TicketToHashcat.py'
            self.assertEqual(target.read_bytes(), data)
            manager.check_opt_tools([tool])
            manager.configure_opt_tools([tool])
        fetch.assert_called_once()

    def test_opt_tool_path_cannot_escape_opt(self):
        with self.assertRaises(RuntimeError):
            manager.opt_path({'name': '../etc', 'filename': 'TicketToHashcat.py'})

    def test_linux_resources_have_pinned_origins_and_license_files(self):
        manifest = json.loads((HERE / 'armory-manifest.json').read_text())
        for category, name in [('linpeas', 'linpeas.sh'), ('lse', 'lse.sh')]:
            resources = {entry['filename']: entry for entry in manifest['resources'] if entry['category'] == category}
            self.assertEqual(set(resources), {name, 'LICENSE'})
            for entry in resources.values():
                self.assertNotIn('/latest/', entry['url'])
                self.assertNotIn('/master/', entry['url'])
                self.assertTrue(entry['url'].startswith('https://'))
                self.assertNotIn('sha256', entry)
                self.assertNotIn('size', entry)
                self.assertTrue(entry['license_url'].startswith('https://'))

    def test_changed_upstream_file_is_accepted_and_recorded_for_cleanup(self):
        data = b'MZnew upstream executable'
        entry = self.entry('sysinternals', 'procdump.exe', data)
        entry.update(size=1, sha256='obsolete')
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), patch.object(manager, 'fetch', return_value=data):
            manager.configure([entry])
        self.assertEqual((self.collection / 'sysinternals/procdump.exe').read_bytes(), data)
        state = json.loads(manager.STATE.read_text())
        self.assertNotEqual(state[0]['sha256'], 'obsolete')
        manager.check([entry])

    def test_fetch_reads_whole_changed_file(self):
        data = b'MZlarger than the pinned size'
        response = io.BytesIO(data)
        response.url = 'https://example.test/tool.exe'
        entry = self.entry('test', 'tool.exe', data)
        entry.update(size=1, sha256='obsolete')
        with patch.object(manager.urllib.request, 'urlopen', return_value=response):
            self.assertEqual(manager.fetch(entry), data)

    def test_zip_members_accept_changed_sizes_and_hashes(self):
        data = b'MZupdated executable'
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('tool.exe', data)
        entry = dict(category='test', filename='tools.zip', type='zip',
                     members=[dict(path='tool.exe', size=1, sha256='obsolete')])
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), patch.object(manager, 'fetch', return_value=buffer.getvalue()):
            manager.configure([entry])
        self.assertEqual((self.collection / 'test/tool.exe').read_bytes(), data)

    def test_invalid_executable_is_rejected(self):
        entry = self.entry('test', 'tool.exe', b'HTML error page')
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), patch.object(manager, 'fetch', return_value=b'HTML error page'):
            with self.assertRaisesRegex(RuntimeError, 'Windows binary format'):
                manager.configure([entry])
        self.assertFalse((self.collection / 'test/tool.exe').exists())

    def test_old_collection_is_migrated_and_linked(self):
        (self.legacy / 'rubeus').mkdir(parents=True)
        (self.legacy / 'rubeus/Rubeus.exe').write_bytes(b'MZold')
        (self.legacy / 'linpeas').mkdir()
        (self.legacy / 'linpeas/linpeas.sh').write_bytes(b'script')
        (self.legacy / 'personal.txt').write_bytes(b'mine')
        manager.migrate()
        self.assertEqual((self.collection / 'rubeus/Rubeus.exe').read_bytes(), b'MZold')
        self.assertEqual((self.collection / 'linpeas/linpeas.sh').read_bytes(), b'script')
        self.assertEqual((self.collection / 'personal.txt').read_bytes(), b'mine')
        self.assertTrue(self.legacy.is_symlink())
        self.assertEqual(self.legacy.resolve(), self.collection.resolve())
        manager.migrate()
        self.assertEqual((self.collection / 'rubeus/Rubeus.exe').read_bytes(), b'MZold')

    def test_migration_never_overwrites_existing_files(self):
        (self.legacy / 'rubeus').mkdir(parents=True)
        (self.legacy / 'rubeus/Rubeus.exe').write_bytes(b'MZold')
        (self.collection / 'rubeus').mkdir()
        (self.collection / 'rubeus/Rubeus.exe').write_bytes(b'MZnew')
        manager.migrate()
        self.assertEqual((self.collection / 'rubeus/Rubeus.exe').read_bytes(), b'MZnew')
        self.assertTrue((self.legacy / 'rubeus/Rubeus.exe').exists())
        self.assertFalse(self.legacy.is_symlink())

    def test_other_collections_in_the_shared_directory_are_untouched(self):
        (self.collection / 'chisel').mkdir()
        (self.collection / 'chisel/chisel.exe').write_bytes(b'MZnetwork')
        entry = self.entry('rubeus', 'Rubeus.exe', b'MZrubeus')
        with patch.object(manager.os, 'geteuid', return_value=0, create=True), patch.object(manager, 'fetch', return_value=b'MZrubeus'):
            manager.configure([entry])
        self.assertEqual((self.collection / 'chisel/chisel.exe').read_bytes(), b'MZnetwork')
        self.assertEqual((self.collection / 'rubeus/Rubeus.exe').read_bytes(), b'MZrubeus')
        state = json.loads(manager.STATE.read_text())
        self.assertEqual([item['path'] for item in state], ['rubeus/Rubeus.exe'])

    def test_missing_old_collection_is_ignored(self):
        manager.migrate()
        self.assertFalse(self.legacy.exists())

    def test_install_paths_use_the_new_collection(self):
        text = (HERE / 'debian/armory.py').read_text()
        self.assertIn('usr/share/tools/spoolsample/SpoolSample.exe', text)
        self.assertIn('usr/share/svent/armory/ad.json', text)
        self.assertNotIn('usr/share/armory', text)
        source = (HERE / 'files/manager.py').read_text()
        self.assertIn("ROOT = pathlib.Path('/usr/share/tools')", source)
        self.assertIn("MANIFEST = pathlib.Path('/usr/share/svent/armory/ad.json')", source)

    def test_collection_paths_cannot_escape(self):
        for relative in ['../outside', '/outside', 'lse/../../outside', 'lse\\outside']:
            with self.assertRaises(RuntimeError):
                manager.safe_path(relative)


if __name__ == '__main__':
    unittest.main()
