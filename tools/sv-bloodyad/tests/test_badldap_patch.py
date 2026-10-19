import ast
import importlib.util
from pathlib import Path
import tempfile
import unittest
import warnings
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bloodyad_environment', ROOT / 'debian/environment.py')
environment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(environment)
SOURCE = r'''ERRORS = {
    0x80004017: {"code": "CO_E_RUNAS_SYNTAX", "message": "A RunAs specification must be <domain name>\<user name> or simply <user name>."},
    0x8001012C: {"code": "CO_E_WRONGTRUSTEENAMESYNTAX", "message": "One of the trustee strings did not conform to the <Domain>\<Name> syntax."},
}
'''


class BadldapPatchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'lib/python3.13/site-packages/badldap/wintypes/winerror.py'
        self.path.parent.mkdir(parents=True)
        self.path.write_text(SOURCE, encoding='utf-8')
        setting = patch.object(environment, 'ENVIRONMENT', self.root)
        setting.start()
        self.addCleanup(setting.stop)

    def test_message_values_and_ast_are_preserved_without_warnings(self):
        before_namespace = {}
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)
            before = ast.dump(ast.parse(SOURCE))
            exec(compile(SOURCE, '<original>', 'exec'), before_namespace)
        with patch.object(environment, 'run') as run:
            environment.patch_badldap_source()
        updated = self.path.read_text()
        after_namespace = {}
        with warnings.catch_warnings():
            warnings.simplefilter('error', SyntaxWarning)
            after = ast.dump(ast.parse(updated))
            exec(compile(updated, '<updated>', 'exec'), after_namespace)
        self.assertEqual(before, after)
        self.assertEqual(before_namespace['ERRORS'], after_namespace['ERRORS'])
        self.assertIn('error::SyntaxWarning', run.call_args.args[0])
        self.assertIn(self.path, run.call_args.args[0])

    def test_repeated_repair_is_idempotent(self):
        with patch.object(environment, 'run'):
            environment.patch_badldap_source()
            before = self.path.read_bytes()
            environment.patch_badldap_source()
        self.assertEqual(self.path.read_bytes(), before)

    def test_raw_string_behavior_change_is_rejected_without_writing(self):
        original = r'''message = r"<Domain>\<Name>"''' + '\n'
        self.path.write_text(original)
        with patch.object(environment, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'semantics'):
                environment.patch_badldap_source()
        self.assertEqual(self.path.read_text(), original)
        run.assert_not_called()

    def test_missing_dependency_is_reported(self):
        with patch.object(environment, 'ENVIRONMENT', self.root / 'missing'):
            with self.assertRaisesRegex(RuntimeError, 'one private badldap'):
                environment.patch_badldap_source()

    def test_multiple_dependency_directories_are_rejected(self):
        (self.root / 'lib/python3.12/site-packages/badldap').mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, 'one private badldap'):
            environment.patch_badldap_source()


if __name__ == '__main__':
    unittest.main()
