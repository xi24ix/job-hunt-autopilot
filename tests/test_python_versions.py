"""The plugin promises Python 3.9+. These catch what a newer Python on the developer's computer hides.
Run: python3 -m unittest discover -s tests -v"""
import ast, io, os, sys, tempfile, tokenize, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import jh  # noqa: E402


def nested_quotes(src):
    """Lines where an f-string expression reuses the f-string's own quote or holds a backslash: an error before Python 3.12."""
    bad, stack = [], []
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        name = tokenize.tok_name[t.type]
        if name in ('FSTRING_START', 'STRING'):
            text = t.string.lstrip('rRbBfFuU')
            quote = text[:3] if text[:3] in ('"""', "'''") else text[:1]
            if any(quote == q or (len(q) == 1 and q in text) for q in stack) or (stack and '\\' in t.string):
                bad.append(t.start[0])
            if name == 'FSTRING_START':
                stack.append(quote)
        elif name == 'FSTRING_END':
            stack.pop()
    return bad


class OldPython(unittest.TestCase):
    def test_every_script_parses_on_39(self):
        for f in sorted((ROOT / 'scripts').rglob('*.py')):
            with self.subTest(f.name):
                src = f.read_text(encoding='utf-8')
                ast.parse(src, feature_version=(3, 9))
                if sys.version_info >= (3, 12):
                    self.assertEqual(nested_quotes(src), [], 'quotes inside an f-string need Python 3.12; use a variable')

    @unittest.skipIf(sys.version_info < (3, 12), 'older Pythons refuse this by themselves')
    def test_the_check_itself(self):
        self.assertEqual(nested_quotes("x = f'{a(' b')}'\n"), [1])
        self.assertEqual(nested_quotes('x = f"{a(\' b\')}" + f\'{d["k"]}\'\n'), [])


@unittest.skipIf(os.name == 'nt', 'uses shell scripts as stand-ins for Python')
class OtherPython(unittest.TestCase):
    def find(self, code, have=False, env=None):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / 'python3'
            exe.write_text(f'#!/bin/sh\nexit {code}\n'); exe.chmod(0o755)
            with mock.patch.dict(os.environ, {'PATH': d, **(env or {})}), \
                    mock.patch('importlib.util.find_spec', lambda m: object() if have else None):
                if not env:
                    os.environ.pop('JH_PYTHON', None)
                got = jh._python_with_packages()
            return got == str(exe) if got else None

    def test_uses_the_python_that_has_the_packages(self):
        self.assertTrue(self.find(0))

    def test_stays_when_no_other_has_them_or_not_needed(self):
        self.assertIsNone(self.find(1))
        self.assertIsNone(self.find(0, have=True))

    def test_never_switches_twice(self):
        self.assertIsNone(self.find(0, env={'JH_PYTHON': 'x'}))


if __name__ == '__main__':
    unittest.main()
