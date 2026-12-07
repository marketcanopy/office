import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "branding", "marketcanopy", "build_tools"))

import make  # noqa: E402

with open(os.path.join(ROOT, "branding", "marketcanopy", "settings.json"), encoding="utf-8") as handle:
    SETTINGS = json.load(handle)

PRODUCT = SETTINGS["identity"]["productName"]

# As upstream 10.0.0.176 ships them.
EN_TS = """<?xml version="1.0" encoding="utf-8"?>
<TS version="2.1" language="en">
<context>
    <name>CFileDialogWrapper</name>
    <message>
        <location filename="../src/components/cfiledialog.cpp" line="87"/>
        <source>ONLYOFFICE Form Document</source>
        <translation>ONLYOFFICE PDF Form</translation>
    </message>
    <message>
        <source>Are you sure you want to uninstall ONLYOFFICE AI Tools?</source>
        <translation type="unfinished"></translation>
    </message>
    <message>
        <source>Save</source>
        <translation>Save</translation>
    </message>
</context>
</TS>
"""
DE_TS = EN_TS.replace("ONLYOFFICE PDF Form", "ONLYOFFICE PDF-Formular")
LOCALIZABLE = '"ONLYOFFICE Form Document" = "ONLYOFFICE PDF Form";\n"Save" = "Save";\n'
MAIN_STRINGS = (
    '/* Class = "NSMenuItem"; title = "About ONLYOFFICE"; */\n"5kV-Vb-QxS.title" = "Informazioni su ONLYOFFICE";\n'
)
STORYBOARD = '<menuItem title="Quit ONLYOFFICE" keyEquivalent="q" id="4sb-4s-VLi">\n<!-- ONLYOFFICE header -->\n'


class AppText(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.files = {
            os.path.join(make.QT_LANGS, "en.ts"): EN_TS,
            os.path.join(make.QT_LANGS, "de.ts"): DE_TS,
            os.path.join(make.MACOS_TEXT, "en.lproj", "Localizable.strings"): LOCALIZABLE,
            os.path.join(make.MACOS_TEXT, "it.lproj", "Main.strings"): MAIN_STRINGS,
            make.MACOS_STORYBOARD: STORYBOARD,
        }
        for path, text in self.files.items():
            full = os.path.join(self.workspace.name, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as handle:
                handle.write(text)

    def run_step(self, qt_dir=""):
        with mock.patch.object(make, "WORKSPACE", self.workspace.name), mock.patch.object(make, "log"):
            make.rebrand_app_text(SETTINGS, qt_dir)

    def read(self, path):
        with open(os.path.join(self.workspace.name, path), encoding="utf-8") as handle:
            return handle.read()

    def test_save_as_file_type_names_the_product(self):
        self.run_step()
        en = self.read(os.path.join(make.QT_LANGS, "en.ts"))
        self.assertIn("<translation>%s PDF Form</translation>" % PRODUCT, en)
        self.assertIn("%s PDF-Formular" % PRODUCT, self.read(os.path.join(make.QT_LANGS, "de.ts")))
        self.assertIn(
            '"ONLYOFFICE Form Document" = "%s PDF Form";' % PRODUCT,
            self.read(os.path.join(make.MACOS_TEXT, "en.lproj", "Localizable.strings")),
        )

    def test_lookup_keys_stay_upstream(self):
        self.run_step()
        en = self.read(os.path.join(make.QT_LANGS, "en.ts"))
        self.assertIn("<source>ONLYOFFICE Form Document</source>", en)
        self.assertIn(
            '"5kV-Vb-QxS.title" = "Informazioni su %s";' % PRODUCT,
            self.read(os.path.join(make.MACOS_TEXT, "it.lproj", "Main.strings")),
        )

    def test_untranslated_source_gets_the_product_name(self):
        self.run_step()
        en = self.read(os.path.join(make.QT_LANGS, "en.ts"))
        self.assertIn("<translation>Are you sure you want to uninstall %s AI Tools?</translation>" % PRODUCT, en)
        self.assertIn("<translation>Save</translation>", en)

    def test_macos_menu_titles(self):
        self.run_step()
        storyboard = self.read(make.MACOS_STORYBOARD)
        self.assertIn('title="Quit %s"' % PRODUCT, storyboard)
        self.assertIn("<!-- ONLYOFFICE header -->", storyboard)

    def test_compiles_changed_translations(self):
        with mock.patch.object(make, "find_lrelease", return_value="/qt/bin/lrelease"), mock.patch.object(
            make.subprocess, "run"
        ) as run:
            self.run_step("/qt")
        compiled = sorted(os.path.basename(call.args[0][-1]) for call in run.call_args_list)
        self.assertEqual(compiled, ["de.qm", "en.qm"])

    def test_utf16_strings_stay_utf16(self):
        path = os.path.join(self.workspace.name, make.MACOS_TEXT, "ru.lproj", "Main.strings")
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as handle:
            handle.write('"a.title" = "О ONLYOFFICE";\n'.encode("utf-16"))
        self.run_step()
        with open(path, "rb") as handle:
            data = handle.read()
        self.assertEqual(data[:2], "\n".encode("utf-16")[:2])
        self.assertEqual(data.decode("utf-16"), '"a.title" = "О %s";\n' % PRODUCT)

    def test_running_twice_changes_nothing_more(self):
        self.run_step()
        first = {path: self.read(path) for path in self.files}
        self.run_step()
        self.assertEqual(first, {path: self.read(path) for path in self.files})


if __name__ == "__main__":
    unittest.main()
