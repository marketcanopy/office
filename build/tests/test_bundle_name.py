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

NAME = SETTINGS["identity"]["macos"]["bundleName"]

# As upstream ships them: most languages keep ONLYOFFICE, some translate it.
UPSTREAM = {
    "de": '/* Bundle name */\n"CFBundleName" = "ONLYOFFICE";\n\n'
    '/* Copyright (human-readable) */\n"NSHumanReadableCopyright" = "Copyright © 2026 Ascensio System SIA.";\n',
    "si": '/* Bundle name */\n"CFBundleName" = "ඔන්ලිඔෆිස්";\n',
    "ur-PK": '/* Bundle name */\n"CFBundleName" = "صرف آفس";\n',
    "ja-JP": '"CFBundleDisplayName" = "ONLYOFFICE";\n"CFBundleName" = "ONLYOFFICE";\n',
    "Base": "\n",
}


class LocalizedBundleName(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.paths = {}
        for folder in make.MACOS_RESOURCES:
            for language, text in UPSTREAM.items():
                path = os.path.join(self.workspace.name, folder, language + ".lproj", "InfoPlist.strings")
                os.makedirs(os.path.dirname(path))
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
                self.paths[(folder, language)] = path

    def name(self):
        with mock.patch.object(make, "WORKSPACE", self.workspace.name), mock.patch.object(make, "log"):
            make.name_macos_bundle(SETTINGS)

    def read(self, folder, language):
        with open(self.paths[(folder, language)], encoding="utf-8") as handle:
            return handle.read()

    def test_every_language_takes_the_branding_name(self):
        self.name()
        for folder in make.MACOS_RESOURCES:
            for language in ("de", "si", "ur-PK", "ja-JP"):
                text = self.read(folder, language)
                self.assertIn('"CFBundleName" = "%s";' % NAME, text, language)
                self.assertNotIn("ONLYOFFICE", text, language)
            self.assertNotIn("ඔන්ලිඔෆිස්", self.read(folder, "si"))
            self.assertNotIn("صرف آفس", self.read(folder, "ur-PK"))
            self.assertIn('"CFBundleDisplayName" = "%s";' % NAME, self.read(folder, "ja-JP"))

    def test_other_strings_and_files_without_a_name_are_kept(self):
        self.name()
        folder = make.MACOS_RESOURCES[0]
        self.assertIn("Copyright © 2026 Ascensio System SIA.", self.read(folder, "de"))
        self.assertEqual(self.read(folder, "Base"), "\n")

    def test_running_twice_changes_nothing_more(self):
        self.name()
        first = {key: self.read(*key) for key in self.paths}
        self.name()
        self.assertEqual(first, {key: self.read(*key) for key in self.paths})


if __name__ == "__main__":
    unittest.main()
