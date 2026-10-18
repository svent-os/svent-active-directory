import ast
import importlib.util
from pathlib import Path
import tempfile
import unittest
import warnings
from unittest.mock import patch


HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('netexec_environment', HERE / 'debian/environment.py')
environment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(environment)


class MaskyPatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.package = self.root / 'lib/python3.13/site-packages/masky'
        self.files = {
            'core.py': r'''message = f"Start processing '{domain}\{username}'"''' + '\n',
            'lib/smb.py': r'''binding = f"ncacn_np:{target_host}[\pipe\svcctl]"''' + '\n',
            'lib/cert/auth.py': r'''message = f"User '{domain}\{username}'"''' + '\n',
        }
        for relative, text in self.files.items():
            path = self.package / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        setting = patch.object(environment, 'ENVIRONMENT', self.root)
        setting.start()
        self.addCleanup(setting.stop)

    def test_repair_preserves_ast_and_runtime_windows_path(self):
        with patch.object(environment, 'run') as run:
            environment.patch_masky_sources()
        for relative, original in self.files.items():
            updated = (self.package / relative).read_text()
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', SyntaxWarning)
                before = ast.dump(ast.parse(original))
            with warnings.catch_warnings():
                warnings.simplefilter('error', SyntaxWarning)
                after = ast.dump(ast.parse(updated))
            self.assertEqual(before, after)
        namespace = dict(target_host='server')
        exec((self.package / 'lib/smb.py').read_text(), namespace)
        self.assertEqual(namespace['binding'], r'ncacn_np:server[\pipe\svcctl]')
        self.assertIn('error::SyntaxWarning', run.call_args.args[0])

    def test_second_patch_does_not_change_files(self):
        with patch.object(environment, 'run'):
            environment.patch_masky_sources()
            before = {name: (self.package / name).read_bytes() for name in self.files}
            environment.patch_masky_sources()
        self.assertEqual(before, {name: (self.package / name).read_bytes() for name in self.files})

    def test_raw_string_semantics_change_is_rejected(self):
        path = self.package / 'core.py'
        original = r'''binding = r"\pipe\svcctl"''' + '\n'
        path.write_text(original)
        with patch.object(environment, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'semantics'):
                environment.patch_masky_sources()
        self.assertEqual(path.read_text(), original)
        run.assert_not_called()

    def test_missing_dependency_is_reported(self):
        with patch.object(environment, 'ENVIRONMENT', self.root / 'missing'):
            with self.assertRaisesRegex(RuntimeError, 'one private Masky'):
                environment.patch_masky_sources()


if __name__ == '__main__':
    unittest.main()
