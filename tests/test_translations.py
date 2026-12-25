"""Every string in the app has a Dutch translation with the same placeholders."""

import gettext
import pathlib
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import i18n  # noqa: E402


class Dutch(unittest.TestCase):
    def test_complete(self):
        entries = i18n.read_po(i18n.ROOT / "po" / "nl.po")
        self.assertEqual(i18n.source_strings() - set(entries), set())
        for source, translated in entries.items():
            if source:
                self.assertEqual(re.findall(r"{\w+}", source), re.findall(r"{\w+}", translated))

    def test_compiled_catalogue_loads(self):
        with tempfile.TemporaryDirectory() as out:
            i18n.compile_all(out)
            nl = gettext.translation("fansmith", out, languages=["nl_NL"])
            self.assertEqual(nl.gettext("Silent"), "Stil")
