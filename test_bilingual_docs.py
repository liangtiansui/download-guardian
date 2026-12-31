"""Check language navigation and the two release payloads, with no network calls."""

import re
import unittest
from zipfile import ZipFile

import build_portable
import package_scripts
import release


class DocumentationTests(unittest.TestCase):
    def test_language_switch_is_reciprocal(self):
        for stem in ("README", "BUILDING"):
            zh, en = stem + ".md", stem + ".en.md"
            for source, target in ((zh, en), (en, zh)):
                with self.subTest(source=source):
                    text = (release.ROOT / source).read_text("utf-8")
                    self.assertIn(f"](./{target})", text.splitlines()[0])
                    self.assertNotIn("私有内测", text)
                    self.assertNotIn("私有发布页", text)
                    for link in re.findall(r"\]\(\./([^)]+)\)", text):
                        self.assertIn(link, package_scripts.DOC_FILES)
                        self.assertTrue((release.ROOT / link).is_file())

    def test_download_links_in_both_languages(self):
        base = "https://github.com/liangtiansui/download-guardian/releases/"
        for name in ("README.md", "README.en.md"):
            doc = (release.ROOT / name).read_text("utf-8")
            self.assertIn(base + "tag/" + release.TAG, doc)
            for item in [p[1] for p in release.PACKAGES.values()] + ["Verify-Download.cmd"]:
                self.assertIn(base + f"download/{release.TAG}/{item}", doc)

    def test_documentation_allowlists(self):
        for doc in package_scripts.DOC_FILES:
            self.assertIn(doc, build_portable.APP_SOURCES)
            for sources in package_scripts.SOURCES.values():
                self.assertIn(doc, sources)

    @unittest.skipUnless(release.OUTPUT.is_dir(), "Build both signed packages first")
    def test_signed_packages_include_both_languages(self):
        for name, archive in release.PACKAGES.values():
            with ZipFile(release.OUTPUT / archive) as z:
                inventory = z.read(name + "/FILES.sha256").decode("utf-8").splitlines()
                for doc in package_scripts.DOC_FILES:
                    path = release.ROOT / doc
                    self.assertEqual(z.read(name + "/" + doc), path.read_bytes())
                    self.assertIn(release.digest(path) + "  " + doc, inventory)
