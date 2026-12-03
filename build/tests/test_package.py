import os
import plistlib
import shutil
import tempfile
import unittest
from unittest import mock

from officebuild import package, util


class LinuxInstallers(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.package_dir = os.path.join(self.work.name, "desktop-apps", "package")
        patcher = mock.patch.object(util, "run")
        patcher.start()
        self.addCleanup(patcher.stop)

    def context(self):
        return package.Context(
            work_root=self.work.name,
            out_root=os.path.join(self.work.name, "out"),
            target="linux-arm64",
            version="10.0.0-mc.0",
            product_version="10.0.0",
            build_number="0",
            branded=True,
            sign=False,
            dry_run=False,
        )

    def touch(self, *parts):
        path = os.path.join(self.package_dir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()

    def test_the_branding_packages_tar_deb_and_rpm(self):
        # The branding's package_branding.py makes tar, deb and rpm, no SUSE rpm.
        self.touch("deb", "marketcanopy-office_10.0.0-0_arm64.deb")
        self.touch("rpm", "build", "RPMS", "aarch64", "marketcanopy-office-10.0.0-0.aarch64.rpm")
        self.touch("tar", "marketcanopy-office-10.0.0-0-aarch64.tar.xz")
        self.touch("tar", "marketcanopy-office-help-10.0.0-0-any.tar.xz")
        self.assertEqual(
            package.linux_installers(self.context()),
            [
                "MarketCanopyOffice-10.0.0-mc.0-linux-arm64-development.deb",
                "MarketCanopyOffice-10.0.0-mc.0-linux-arm64-development.rpm",
                "MarketCanopyOffice-10.0.0-mc.0-linux-arm64-development.tar.xz",
            ],
        )

    def test_a_missing_rpm_fails(self):
        self.touch("deb", "marketcanopy-office_10.0.0-0_arm64.deb")
        self.touch("tar", "marketcanopy-office-10.0.0-0-aarch64.tar.xz")
        with self.assertRaises(util.BuildError) as raised:
            package.linux_installers(self.context())
        self.assertIn("no .rpm", str(raised.exception))


UNOFFICIAL = "https://raw.githubusercontent.com/jrsoftware/issrc/is-6_7_1/Files/Languages/Unofficial/%s"
COMMON_ISS = """[Languages]
Name: en; MessagesFile: compiler:Default.isl;
Name: bg; MessagesFile: compiler:Languages\\Bulgarian.isl;
Name: el; MessagesFile: compiler:Languages\\Greek.isl;
;Name: et; MessagesFile: compiler:Languages\\Estonian.isl;
#if Int(DecodeVer(PREPROCVER,1)) < 6
Name: vi; MessagesFile: compiler:Languages\\Vietnamese.islu;
#else
Name: vi; MessagesFile: compiler:Languages\\Vietnamese.isl;
#endif
Name: si; MessagesFile: compiler:Languages\\Sinhala.islu;
"""


class WindowsInstallers(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.inno = os.path.join(self.work.name, "Inno Setup 6")
        os.makedirs(os.path.join(self.inno, "Languages"))
        open(os.path.join(self.inno, "ISCC.exe"), "w").close()
        open(os.path.join(self.inno, "Languages", "Bulgarian.isl"), "w").close()
        self.inno_dir = os.path.join(self.work.name, "desktop-apps", "package", "inno")
        os.makedirs(self.inno_dir)
        with open(os.path.join(self.inno_dir, "common.iss"), "w") as handle:
            handle.write(COMMON_ISS)
        os.makedirs(os.path.join(self.work.name, "desktop-apps", "package", "build", "x64", "desktop"))
        self.runs = []
        patcher = mock.patch.object(util, "run", side_effect=lambda args, **kw: self.runs.append((args, kw)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fetched = []

        def fetch(url, path):
            self.fetched.append(url)
            open(path, "w").close()

        patcher = mock.patch.object(package, "_download", side_effect=fetch, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.dict(os.environ, {"INNOPATH": self.inno})
        patcher.start()
        self.addCleanup(patcher.stop)

    def context(self):
        return package.Context(
            work_root=self.work.name,
            out_root=os.path.join(self.work.name, "out"),
            target="win-x64",
            version="10.0.0-mc.0",
            product_version="10.0.0",
            build_number="0",
            branded=True,
            sign=False,
            dry_run=False,
        )

    def test_inno_gets_the_unofficial_languages_common_iss_names(self):
        # common.iss names Greek and Vietnamese, which Inno Setup ships only
        # in its source tree's Unofficial folder; the compiler stops at Greek.
        with self.assertRaises(util.BuildError):  # no installers collected
            package.windows_installers(self.context())
        inno_args, inno_kw = [run for run in self.runs if "make_inno.ps1" in run[0]][0]
        innopath = inno_kw["env"]["INNOPATH"]
        self.assertNotEqual(innopath, self.inno)
        self.assertEqual(
            sorted(os.listdir(os.path.join(innopath, "Languages"))),
            ["Bulgarian.isl", "Greek.isl", "Sinhala.islu", "Vietnamese.isl"],
        )
        self.assertTrue(os.path.isfile(os.path.join(innopath, "ISCC.exe")))
        self.assertEqual(
            self.fetched,
            [UNOFFICIAL % "Greek.isl", UNOFFICIAL % "Sinhala.islu", UNOFFICIAL % "Vietnamese.isl"],
        )
        self.assertEqual(os.listdir(os.path.join(self.inno, "Languages")), ["Bulgarian.isl"])

    def test_the_chocolatey_shim_on_path_is_not_taken_for_inno_setup(self):
        # Chocolatey puts an iscc.exe shim in its bin folder, which has no
        # Languages folder; run 40299651728 copied that and failed on Albanian.
        shim = os.path.join(self.work.name, "chocolatey", "bin")
        os.makedirs(shim)
        os.environ.pop("INNOPATH")
        with mock.patch.object(shutil, "which", return_value=os.path.join(shim, "iscc.exe")):
            with mock.patch.object(package, "INNO_SETUP_DIR", self.inno):
                innopath = package.inno_setup(self.context())
        self.assertTrue(os.path.isfile(os.path.join(innopath, "ISCC.exe")))
        self.assertTrue(os.path.isfile(os.path.join(innopath, "Languages", "Greek.isl")))

    def test_the_other_archs_leftover_installers_are_not_collected(self):
        # The work folder persists on the runner VMs, which swap arches between
        # runs; run 40358761103 found arm64's zip beside x64's and stopped.
        package_dir = os.path.join(self.work.name, "desktop-apps", "package")
        for arch in ("x64", "arm64"):
            for folder, extension in (("zip", "zip"), ("inno", "exe")):
                path = os.path.join(package_dir, folder, "MarketCanopy-Office-10.0.0.0-%s.%s" % (arch, extension))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as handle:
                    handle.write(arch)
        self.assertEqual(
            package.windows_installers(self.context()),
            [
                "MarketCanopyOffice-10.0.0-mc.0-win-x64-development.zip",
                "MarketCanopyOffice-10.0.0-mc.0-win-x64-setup-development.exe",
            ],
        )
        for name in os.listdir(os.path.join(self.work.name, "out", "win-x64")):
            with open(os.path.join(self.work.name, "out", "win-x64", name)) as handle:
                self.assertEqual(handle.read(), "x64")

    def test_an_earlier_builds_leftover_installers_are_not_collected(self):
        # Run 40382287299 built 10.0.0.1 and found run 36's 10.0.0.0 zip
        # beside it in the persistent work folder.
        package_dir = os.path.join(self.work.name, "desktop-apps", "package")
        for version in ("10.0.0.0", "10.0.0.7"):
            for folder, extension in (("zip", "zip"), ("inno", "exe")):
                path = os.path.join(package_dir, folder, "MarketCanopy-Office-%s-x64.%s" % (version, extension))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as handle:
                    handle.write(version)
        package.windows_installers(self.context())
        for name in os.listdir(os.path.join(self.work.name, "out", "win-x64")):
            with open(os.path.join(self.work.name, "out", "win-x64", name)) as handle:
                self.assertEqual(handle.read(), "10.0.0.0")

    def test_an_earlier_builds_release_files_are_not_sealed(self):
        # Run 40412615217 (mc.1) sealed and uploaded run 36's mc.0 files, which
        # the runner's persistent out folder still held.
        stale = os.path.join(self.work.name, "out", "win-x64", "MarketCanopyOffice-10.0.0-mc.9-win-x64-development.zip")
        os.makedirs(os.path.dirname(stale))
        open(stale, "w").close()
        package_dir = os.path.join(self.work.name, "desktop-apps", "package")
        for folder, extension in (("zip", "zip"), ("inno", "exe")):
            path = os.path.join(package_dir, folder, "MarketCanopy-Office-10.0.0.0-x64.%s" % extension)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()
        package.installers(self.context())
        self.assertEqual(
            sorted(os.listdir(os.path.join(self.work.name, "out", "win-x64"))),
            [
                "MarketCanopyOffice-10.0.0-mc.0-win-x64-development.zip",
                "MarketCanopyOffice-10.0.0-mc.0-win-x64-setup-development.exe",
            ],
        )


class WindowsStageThemes(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        app = os.path.join(self.work.name, "build_tools", "out", "win_arm64", "marketcanopy", "Office")
        os.makedirs(os.path.join(app, "editors"))
        self.sdkjs = os.path.join(
            self.work.name, "desktop-apps", "package", "build", "arm64", "desktop", "editors", "sdkjs"
        )
        self.write(os.path.join(self.sdkjs, "slide", "themes", "themes.js"), "arm64")
        self.x64 = os.path.join(self.work.name, "x64-sdkjs")
        self.write(os.path.join(self.x64, "slide", "themes", "themes.js"), "x64")
        self.write(os.path.join(self.x64, "slide", "themes", "theme1", "thumbnail.png"), "x64")
        self.write(os.path.join(self.x64, "common", "Images", "themes_thumbnail.png"), "x64")
        self.write(os.path.join(self.x64, "word", "sdk-all.cache"), "x64 snapshot")
        patcher = mock.patch.object(util, "run")
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)

    def read(self, *parts):
        with open(os.path.join(self.sdkjs, *parts)) as handle:
            return handle.read()

    def test_arm64_takes_x64s_theme_previews_but_not_its_snapshots(self):
        # An x64 host cannot run arm64's allthemesgen or x2t, so the staged
        # arm64 app gets x64's generated editor files; V8 snapshots are per CPU.
        ctx = package.Context(
            work_root=self.work.name,
            out_root=os.path.join(self.work.name, "out"),
            target="win-arm64",
            version="10.0.0-mc.0",
            product_version="10.0.0",
            build_number="0",
            branded=True,
            sign=False,
            dry_run=False,
            themes_from=self.x64,
        )
        package.windows_stage(ctx)
        self.assertEqual(self.read("slide", "themes", "themes.js"), "x64")
        self.assertEqual(self.read("slide", "themes", "theme1", "thumbnail.png"), "x64")
        self.assertEqual(self.read("common", "Images", "themes_thumbnail.png"), "x64")
        self.assertFalse(os.path.exists(os.path.join(self.sdkjs, "word", "sdk-all.cache")))


if __name__ == "__main__":
    unittest.main()


class MacSigning(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.app = os.path.join(self.work.name, "Market Canopy Office.app")
        frameworks = os.path.join(self.app, "Contents", "Frameworks")
        for helper in ("editors_helper.app", "editors_helper (GPU).app", "editors_helper (Renderer).app"):
            os.makedirs(os.path.join(frameworks, helper, "Contents", "MacOS"))
        os.makedirs(os.path.join(frameworks, "Sparkle.framework", "Versions", "B", "Updater.app"))

    def test_the_chromium_helpers_are_found_but_not_sparkles_apps(self):
        self.assertEqual(
            [os.path.basename(path) for path in package._mac_helper_apps(self.app)],
            ["editors_helper (GPU).app", "editors_helper (Renderer).app", "editors_helper.app"],
        )

    def test_the_helpers_are_signed_with_the_release_entitlements_before_the_app(self):
        # 10.0.0-mc.4 and mc.5 signed the helpers without entitlements, so
        # every renderer stopped at a CHECK under the hardened runtime.
        macos = os.path.join(self.work.name, "desktop-apps", "macos")
        entitlements = os.path.join(macos, "ONLYOFFICE", "Resources", "ONLYOFFICE-arm", "ONLYOFFICE.entitlements")
        os.makedirs(os.path.dirname(entitlements))
        with open(entitlements, "wb") as handle:
            plistlib.dump({"com.apple.security.cs.allow-jit": True, "com.apple.security.get-task-allow": True}, handle)
        signed = []

        def codesign(ctx, path, entitlements=""):
            granted = {}
            if entitlements:
                with open(entitlements, "rb") as handle:
                    granted = plistlib.load(handle)
            signed.append((os.path.basename(path), granted))

        ctx = package.Context(
            work_root=self.work.name,
            out_root=os.path.join(self.work.name, "out"),
            target="mac-arm64",
            version="10.0.0-mc.5",
            product_version="10.0.0",
            build_number="5",
            branded=True,
            sign=True,
            dry_run=False,
        )
        environment = {
            "APPLE_SIGNING_IDENTITY": "Developer ID Application: Test (TEAMID)",
            "APPLE_API_KEY_PATH": "key.p8",
            "APPLE_API_KEY_ID": "KEY",
            "APPLE_API_ISSUER": "issuer",
        }
        with mock.patch.dict(os.environ, environment), mock.patch.object(util, "run"), mock.patch.object(
            package, "_mac_dirs", return_value={"macos": macos}
        ), mock.patch.object(package, "mac_app", return_value=self.app), mock.patch.object(
            package, "_mach_o_files", return_value=[]
        ), mock.patch.object(package, "_notarize"), mock.patch.object(package, "_codesign", side_effect=codesign):
            package.mac_installers(ctx)
        release = {"com.apple.security.cs.allow-jit": True}
        self.assertEqual(
            signed[:4],
            [
                ("editors_helper (GPU).app", release),
                ("editors_helper (Renderer).app", release),
                ("editors_helper.app", release),
                ("Market Canopy Office.app", release),
            ],
        )
