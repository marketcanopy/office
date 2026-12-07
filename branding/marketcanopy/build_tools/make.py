#!/usr/bin/env python3
#
# Market Canopy Office: build_tools branding hook.
# Copyright (C) 2026 Market Canopy LLC
#
# This program is free software: you can redistribute it and/or modify it under
# the terms of the GNU Affero General Public License version 3 as published by
# the Free Software Foundation, together with the additional terms in the
# LICENSE file at the root of this repository.
#
# This program is distributed WITHOUT ANY WARRANTY; without even the implied
# warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# AGPL at https://www.gnu.org/licenses/agpl-3.0.html.
#
# SPDX-License-Identifier: AGPL-3.0-only
#
# build_tools' make.py runs this file in place of its own build when the
# branding folder (staged as <workspace>/marketcanopy) holds build_tools/make.py
# (ADR 0529 decision 1). It:
#
#   1. refuses a configuration that would let build_tools check components out
#      again (update=1), since that would discard the patch queue;
#   2. checks every component is at the commit UPSTREAM pins;
#   3. applies the patch queue, the replacement assets and the added files,
#      unless office-build already did (OFFICE_PATCHES_APPLIED=1,
#      OFFICE_OVERLAY_APPLIED=1);
#   4. sets the build-time settings (update feeds, help URL, launcher name,
#      editor publisher strings) and refuses upstream's update feeds;
#   5. writes the notices the About dialogs show (notices.py) and names the
#      macOS bundle in its localized InfoPlist.strings;
#   6. builds the AI agent from source (ai_plugins.py, ADR 0525);
#   7. runs upstream's make.py unchanged;
#   8. bundles the AI agent into the deployed editors and checks the in-editor
#      AI plugin is deployed with the Market Canopy provider;
#   9. deploys Document Builder beside x2t for Canopy's local Docs tools
#      (document_engine.py, ADR 0528).

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

import ai_plugins
import document_engine
import notices

HOOK_DIR = os.path.dirname(os.path.abspath(__file__))
BRANDING_DIR = os.path.dirname(HOOK_DIR)
WORKSPACE = os.path.dirname(BRANDING_DIR)
BUILD_TOOLS = os.path.join(WORKSPACE, "build_tools")
# Xcode targets whose localized InfoPlist.strings override CFBundleName.
MACOS_RESOURCES = (
    "desktop-apps/macos/ONLYOFFICE/Resources/ONLYOFFICE-arm",
    "desktop-apps/macos/ONLYOFFICE/Resources/ONLYOFFICE-x86_64",
)
# Every localized bundle name line. Most say ONLYOFFICE, but some languages
# translate it (si: "ඔන්ලිඔෆිස්", ur and ur-PK: "صرف آفس"), so match the key, not the value.
BUNDLE_NAME_LINE = re.compile(r'^(\s*"CFBundle(?:Display)?Name"\s*=\s*)"[^"\n]*";', re.MULTILINE)
# The text the app shows: Qt translations on Windows and Linux (compiled to the .qm
# files resources.qrc embeds), and the macOS strings and menu. Upstream names the
# product ONLYOFFICE in them ("Save as ONLYOFFICE PDF Form", "Quit ONLYOFFICE").
UPSTREAM_NAME = "ONLYOFFICE"
QT_LANGS = "desktop-apps/win-linux/langs"
MACOS_TEXT = "desktop-apps/macos/ONLYOFFICE"
MACOS_STRINGS_FILES = ("Localizable.strings", "Main.strings")
MACOS_STORYBOARD = "desktop-apps/macos/ONLYOFFICE/Base.lproj/Main.storyboard"
# One Qt message: the source is the lookup key, so only the translation changes.
QT_MESSAGE = re.compile(r"(<source>)(.*?)(</source>.*?<translation)([^>]*)(>)(.*?)(</translation>)", re.DOTALL)
# One "key" = "value"; line of a .strings file: the key is the lookup, so only the value changes.
STRINGS_VALUE = re.compile(r'^(\s*"(?:[^"\\\n]|\\.)*"\s*=\s*")((?:[^"\\\n]|\\.)*)(";)', re.MULTILINE)
STORYBOARD_TITLE = re.compile(r'(\btitle=")([^"]*)(")')


def fail(message):
    sys.stderr.write("marketcanopy branding: " + message + "\n")
    sys.exit(1)


def log(message):
    print("[marketcanopy] " + message, flush=True)


def source_root():
    root = os.environ.get("OFFICE_SOURCE_ROOT", "")
    if root:
        return os.path.abspath(root)
    # Run in place: <repo>/branding/marketcanopy/build_tools/make.py
    candidate = os.path.dirname(os.path.dirname(BRANDING_DIR))
    if os.path.isfile(os.path.join(candidate, "UPSTREAM")):
        return candidate
    fail("set OFFICE_SOURCE_ROOT to the marketcanopy/office checkout (UPSTREAM and patches/ live there)")


def read_key_values(path):
    values = {}
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, _, value = line.partition("=")
            values[name.strip()] = value.strip().strip("'\"")
    return values


def git(cwd, *args, capture=True, check=True):
    result = subprocess.run(
        ["git"] + list(args),
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if result.returncode != 0:
        if not check:
            return ""
        fail("git %s failed in %s: %s" % (" ".join(args), cwd, (result.stderr or "").strip()))
    return (result.stdout or "").strip()


def patch_files(root, repo):
    folder = os.path.join(root, "patches", repo)
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.join(folder, name) for name in os.listdir(folder) if name.endswith(".patch"))


def check_and_patch_components(root, upstream):
    applied_by_office_build = os.environ.get("OFFICE_PATCHES_APPLIED") == "1"
    for key, pinned in sorted(upstream.items()):
        if not key.startswith("commit."):
            continue
        repo = key[len("commit.") :]
        if repo == "build_tools":
            path = BUILD_TOOLS
        else:
            path = os.path.join(WORKSPACE, repo)
        if not os.path.isdir(os.path.join(path, ".git")):
            fail("%s is not checked out at %s; office-build checks out every component at UPSTREAM" % (repo, path))
        patches = patch_files(root, repo)
        if subprocess.run(["git", "merge-base", "--is-ancestor", pinned, "HEAD"], cwd=path).returncode != 0:
            fail("%s is not at the pinned commit %s (UPSTREAM)" % (repo, pinned))
        ahead = int(git(path, "rev-list", "--count", pinned + "..HEAD"))
        if ahead == len(patches) and (ahead > 0 or not patches):
            continue
        if ahead != 0:
            fail(
                "%s has %d commits over %s but the queue holds %d patches; check it out again"
                % (repo, ahead, pinned, len(patches))
            )
        if applied_by_office_build:
            fail("OFFICE_PATCHES_APPLIED=1 but %s has none of its %d patches" % (repo, len(patches)))
        if git(path, "status", "--porcelain", "--untracked-files=no"):
            fail("%s has local changes; the queue applies only to a clean checkout" % repo)
        log("applying %d patch(es) to %s" % (len(patches), repo))
        git(
            path,
            "-c",
            "user.name=Market Canopy Office build",
            "-c",
            "user.email=office-build@marketcanopy.invalid",
            "am",
            "--3way",
            "--committer-date-is-author-date",
            *patches,
            capture=False,
        )


def apply_replacements(root):
    if os.environ.get("OFFICE_OVERLAY_APPLIED") == "1":
        return
    replace_dir = os.path.join(BRANDING_DIR, "replace")
    manifest_path = os.path.join(replace_dir, "MANIFEST.json")
    if not os.path.isfile(manifest_path):
        return
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    count = 0
    # The format office-build reads (build/officebuild/patches.py): path -> sha256.
    for relative, sha256 in sorted(manifest.items()):
        source = os.path.join(replace_dir, relative)
        with open(source, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        if digest != sha256:
            fail("replace/%s does not match MANIFEST.json (run scripts/make-artwork)" % relative)
        target = os.path.join(WORKSPACE, relative)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        count += 1
    log("copied %d replacement file(s)" % count)


def apply_additions():
    # branding/marketcanopy/add/<repo>/<path>: new files only, never an upstream one
    # (build/officebuild/patches.py apply_additions).
    if os.environ.get("OFFICE_OVERLAY_APPLIED") == "1":
        return
    add_dir = os.path.join(BRANDING_DIR, "add")
    count = 0
    for current, _, names in os.walk(add_dir):
        for name in sorted(names):
            source = os.path.join(current, name)
            relative = os.path.relpath(source, add_dir).replace(os.sep, "/")
            repo, _, inner = relative.partition("/")
            folder = os.path.join(WORKSPACE, repo)
            if git(folder, "ls-files", "--", inner):
                fail("add/%s is an upstream file; change it with a patch" % relative)
            target = os.path.join(folder, inner)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(source, target)
            count += 1
    log("added %d file(s)" % count)


def channel_feeds(settings, flavor):
    """settings.json updates.<flavor>, with {channel} replaced by OFFICE_CHANNEL
    (beta or stable): one build is for one channel's feeds."""
    feeds = settings["updates"][flavor]
    if not any("{channel}" in str(value) for value in feeds.values()):
        return feeds
    channel = os.environ.get("OFFICE_CHANNEL", "")
    if channel not in ("beta", "stable"):
        fail("the %s update feeds need OFFICE_CHANNEL beta or stable, not %r" % (flavor, channel))
    return {key: str(value).replace("{channel}", channel) for key, value in feeds.items()}


def resolve_feeds(settings):
    flavor = os.environ.get("OFFICE_FLAVOR", "production")
    if flavor != "production":
        fail("OFFICE_FLAVOR must be production, not %r: Office builds production only" % flavor)
    feeds = channel_feeds(settings, flavor)
    upstream_defaults = set(settings["updates"]["upstreamDefaults"])
    main = os.environ.get("DESKTOP_URL_UPDATES_MAIN_CHANNEL") or feeds["windowsAppcast"]
    dev = os.environ.get("DESKTOP_URL_UPDATES_DEV_CHANNEL") or feeds["windowsAppcastDev"]
    for name, value in (("main", main), ("dev", dev)):
        if not value:
            fail("no %s update feed for the %s flavor (settings.json updates.%s)" % (name, flavor, flavor))
        if value in upstream_defaults or "onlyoffice.com" in value:
            fail(
                "the %s update feed is upstream's (%s); Office must never update from ONLYOFFICE's feed" % (name, value)
            )
    os.environ["DESKTOP_URL_UPDATES_MAIN_CHANNEL"] = main
    os.environ["DESKTOP_URL_UPDATES_DEV_CHANNEL"] = dev
    # desktop-apps patch 0002 puts these in the macOS Info.plist (SUFeedURL,
    # SUPublicEDKey) through the Fastfile.
    for name, key in (("OFFICE_SPARKLE_FEED_ARM", "macosArmFeed"), ("OFFICE_SPARKLE_FEED_X86_64", "macosX64Feed")):
        value = os.environ.get(name) or feeds[key]
        if sys.platform == "darwin" and not value:
            fail("no %s for the %s flavor (settings.json updates.%s.%s)" % (name, flavor, flavor, key))
        if value in upstream_defaults or "onlyoffice.com" in value:
            fail("%s is upstream's feed (%s)" % (name, value))
        os.environ[name] = value
    if sys.platform == "darwin" and flavor == "production" and not os.environ.get("OFFICE_SPARKLE_PUBLIC_KEY"):
        fail("a production macOS build needs OFFICE_SPARKLE_PUBLIC_KEY (P12 owns the Sparkle key)")
    return flavor


def set_build_settings(settings):
    identity = settings["identity"]
    urls = settings["urls"]
    # build_tools patch 0001 reads these two; an empty help URL leaves the
    # editors on their bundled help instead of ONLYOFFICE's help site.
    os.environ["DESKTOP_URL_WEBAPPS_HELP"] = urls["help"]
    os.environ["DESKTOP_LAUNCHER_NAME"] = os.path.splitext(identity["windows"]["executable"])[0]
    # web-apps build/Gruntfile.js replaces these in the editors. Its defaults are
    # ONLYOFFICE's, and an empty value falls back to them, so every one is set.
    editor_strings = {
        "PUBLISHER_NAME": identity["copyrightHolder"],
        "PUBLISHER_URL": urls["site"],
        "COMPANY_NAME": identity["companyName"],
        "APP_TITLE_TEXT": identity["productName"],
        "SUPPORT_URL": urls["support"],
        "HELP_URL": urls["support"],
        "HELP_CENTER_WEB_EDITORS": urls["support"],
        "SUGGEST_URL": urls["support"],
        # web-apps patch 0001 takes the address, mail and phone rows out of
        # About; the editors still name a sales address in license warnings.
        "SALES_EMAIL": urls["supportMail"],
        "SUPPORT_EMAIL": urls["supportMail"],
    }
    for name, value in editor_strings.items():
        if not value:
            fail("settings.json leaves %s empty; web-apps would fall back to ONLYOFFICE's value" % name)
        os.environ[name] = value


def build_fields(root, upstream, flavor):
    commit = git(root, "rev-parse", "HEAD", check=False) or os.environ.get("OFFICE_SOURCE_COMMIT", "unknown")
    dates = git(root, "log", "--format=%cs", "--", "branding", "patches", "UPSTREAM", check=False).split()
    today = datetime.date.today().isoformat()
    return {
        "version": os.environ.get("OFFICE_VERSION") or upstream["version"] + "-mc.0",
        "number": os.environ.get("BUILD_NUMBER", "0"),
        "flavor": flavor,
        "upstreamTag": upstream["tag"],
        "sourceCommit": commit,
        # Additional term 2: the date or dates of modification.
        "modified": {"first": min(dates) if dates else today, "last": max(dates) if dates else today},
    }


def write_notices(build):
    for path in notices.write(WORKSPACE, BRANDING_DIR, build):
        log("wrote " + path)


def name_macos_bundle(settings):
    """142 localized InfoPlist.strings name the bundle ONLYOFFICE, or a
    translation of it; a patch would be 284 changed lines for one value, so the
    build rewrites every CFBundleName and CFBundleDisplayName line."""
    bundle_name = settings["identity"]["macos"]["bundleName"]
    count = 0
    for folder in MACOS_RESOURCES:
        root = os.path.join(WORKSPACE, folder)
        for current, _, files in os.walk(root):
            if "InfoPlist.strings" in files:
                count += name_strings_file(os.path.join(current, "InfoPlist.strings"), bundle_name)
    log("named the macOS bundle in %d InfoPlist.strings" % count)


def name_strings_file(path, bundle_name):
    """Set every bundle name line in one InfoPlist.strings; 1 if it changed."""
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    named = BUNDLE_NAME_LINE.sub(lambda match: '%s"%s";' % (match.group(1), bundle_name), text)
    if named == text:
        return 0
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(named)
    return 1


def rebrand(text, product):
    return text.replace(UPSTREAM_NAME, product)


def rebrand_qt_file(text, product):
    """Every translation that names ONLYOFFICE names the product instead. A message
    with no translation falls back to its source, so one whose source names
    ONLYOFFICE gets the rebranded source as its translation."""

    def message(match):
        source, attributes, translation = match.group(2), match.group(4), match.group(6)
        if translation:
            new = rebrand(translation, product)
        elif UPSTREAM_NAME in source:
            new = rebrand(source, product)
            attributes = attributes.replace(' type="unfinished"', "")
        else:
            return match.group(0)
        return match.group(1) + source + match.group(3) + attributes + match.group(5) + new + match.group(7)

    return QT_MESSAGE.sub(message, text)


def rebrand_strings_file(text, product):
    return STRINGS_VALUE.sub(lambda m: m.group(1) + rebrand(m.group(2), product) + m.group(3), text)


def rebrand_storyboard(text, product):
    return STORYBOARD_TITLE.sub(lambda m: m.group(1) + rebrand(m.group(2), product) + m.group(3), text)


def rewrite(path, change, product):
    """Apply change to one file, kept in its encoding (some .strings are UTF-16); True if it changed."""
    with open(path, "rb") as handle:
        data = handle.read()
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    text = data.decode(encoding)
    new = change(text, product)
    if new == text:
        return False
    with open(path, "wb") as handle:
        handle.write(new.encode(encoding))
    return True


def find_lrelease(qt_dir):
    """A Qt lrelease under the configured Qt that runs on this machine."""
    names = ("lrelease.exe", "lrelease") if os.name == "nt" else ("lrelease",)
    for current, _, files in sorted(os.walk(qt_dir)):
        for name in names:
            if name in files and os.path.basename(current) == "bin":
                candidate = os.path.join(current, name)
                try:
                    subprocess.run([candidate, "-version"], capture_output=True, check=True)
                except (OSError, subprocess.CalledProcessError):
                    continue
                return candidate
    return None


def rebrand_app_text(settings, qt_dir):
    """Name the product in the text the app shows, in every language."""
    product = settings["identity"]["productName"]
    macos = 0
    for current, _, files in os.walk(os.path.join(WORKSPACE, MACOS_TEXT)):
        for name in files:
            if name in MACOS_STRINGS_FILES:
                macos += rewrite(os.path.join(current, name), rebrand_strings_file, product)
    storyboard = os.path.join(WORKSPACE, MACOS_STORYBOARD)
    if os.path.isfile(storyboard):
        macos += rewrite(storyboard, rebrand_storyboard, product)
    log("named the product in %d macOS text files" % macos)

    langs = os.path.join(WORKSPACE, QT_LANGS)
    changed = (
        [
            os.path.join(langs, name)
            for name in sorted(os.listdir(langs))
            if name.endswith(".ts") and rewrite(os.path.join(langs, name), rebrand_qt_file, product)
        ]
        if os.path.isdir(langs)
        else []
    )
    if not changed:
        return
    if not qt_dir:
        log("no Qt configured (a macOS build): the Qt translations are not compiled here")
        return
    lrelease = find_lrelease(qt_dir)
    if not lrelease:
        print(
            "::warning::no runnable lrelease under %s: the Windows and Linux app text still says %s"
            % (qt_dir, UPSTREAM_NAME)
        )
        return
    for path in changed:
        subprocess.run([lrelease, "-silent", path, "-qm", path[: -len(".ts")] + ".qm"], check=True)
    log("named the product in %d Qt translations" % len(changed))


def main():
    root = source_root()
    upstream = read_key_values(os.path.join(root, "UPSTREAM"))
    with open(os.path.join(BRANDING_DIR, "settings.json"), "r", encoding="utf-8") as handle:
        settings = json.load(handle)

    config = read_key_values(os.path.join(BUILD_TOOLS, "config"))
    if config.get("update") == "1":
        fail(
            "configure.py was run with --update 1; office-build checks components out at UPSTREAM and configures with --update 0"
        )
    branch = config.get("branch", "")
    if branch and branch != "tags/" + upstream["tag"]:
        fail("configured branch %s differs from UPSTREAM tag %s" % (branch, upstream["tag"]))
    if config.get("branding-name", "") not in ("", settings["identity"]["brandingName"]):
        fail("branding-name must be %s" % settings["identity"]["brandingName"])

    check_and_patch_components(root, upstream)
    apply_replacements(root)
    apply_additions()
    flavor = resolve_feeds(settings)
    set_build_settings(settings)
    write_notices(build_fields(root, upstream, flavor))
    name_macos_bundle(settings)
    rebrand_app_text(settings, config.get("qt-dir", ""))

    branding = settings["identity"]["brandingName"]
    log("building the AI agent")
    try:
        ai_plugins.build_agent(WORKSPACE)
    except ai_plugins.AiPluginError as error:
        fail(str(error))

    log("flavor %s, upstream %s, running build_tools/make.py" % (flavor, upstream["tag"]))
    env = dict(os.environ, OO_RUNNING_BRANDING="1", OO_BRANDING=branding)
    code = subprocess.run([sys.executable, "make.py"] + sys.argv[1:], cwd=BUILD_TOOLS, env=env).returncode
    if code != 0:
        sys.exit(code)
    try:
        for destination in ai_plugins.deploy(WORKSPACE, branding):
            log("bundled the AI agent in " + destination)
    except ai_plugins.AiPluginError as error:
        fail(str(error))
    try:
        for destination in document_engine.deploy(WORKSPACE, branding):
            log("deployed Document Builder as " + destination)
    except document_engine.DocumentEngineError as error:
        fail(str(error))


if __name__ == "__main__":
    main()
