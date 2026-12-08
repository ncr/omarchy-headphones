"""Helpers that reach python-dbus or PyGObject must run under the system Python.

Those modules exist only for /usr/bin/python3; `env python3` is whatever mise,
pyenv or a venv put first on PATH (issue #39). tools/check greps for direct
imports; this also follows a tool into the helper it loads by file name.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SYSTEM_MODULES = re.compile(r'^\s*(import dbus|import gi|from gi)', re.M)
LOADED_HELPER = re.compile(r"ROOT\s*/\s*['\"]([\w.-]+)['\"]")


def needs_system_python(path):
    text = path.read_text()
    if SYSTEM_MODULES.search(text):
        return True
    for name in LOADED_HELPER.findall(text):
        helper = ROOT / name
        if helper.is_file() and SYSTEM_MODULES.search(helper.read_text()):
            return True
    return False


class SystemPythonTest(unittest.TestCase):
    def test_tools_reaching_dbus_use_system_python(self):
        wrong = [str(p.relative_to(ROOT)) for p in sorted((ROOT / 'tools').glob('*.py'))
                 if needs_system_python(p)
                 and p.read_text().splitlines()[0] != '#!/usr/bin/python3']
        self.assertEqual(wrong, [])


if __name__ == '__main__':
    unittest.main()
