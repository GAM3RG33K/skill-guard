"""The update check uses a supplied release list. These tests never contact GitHub."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/skill-guard/scripts"))
from guardcore import release
from guardcore.artifacts import Refused

FEED = json.loads((ROOT / "docs/releases.json").read_bytes())
VERSION = release.metadata_version(release.read_folder(release.HOME))


def entry(version, **changes):
    return dict(version=version, date="2030-01-02", title="Later", notes=["One change."],
                digest="a" * 64, manifest_sha256="b" * 64, **changes)


def serve(*rows, **top):
    doc = dict({"schema": 1, "releases": list(rows)}, **top)
    return lambda url, limit: json.dumps(doc).encode()


class UpdateCheck(unittest.TestCase):
    def test_published_list_matches_this_copy(self):
        result = release.check(serve(*FEED["releases"]))
        self.assertEqual(result, {"installed": VERSION, "matches_release": True, "status": "current"})

    def test_new_release(self):
        rows = [entry("99.1.0"), entry("99.0.0"), *FEED["releases"]]
        result = release.check(serve(*rows))
        self.assertEqual((result["status"], result["latest"]), ("update_available", "99.1.0"))
        self.assertEqual([c["version"] for c in result["changes"]], ["99.1.0", "99.0.0"])
        self.assertEqual(result["archive"],
                         "https://codeload.github.com/GAM3RG33K/skill-guard/tar.gz/refs/tags/v99.1.0")
        self.assertEqual(result["manifest_sha256"], "b" * 64)

    def test_list_cannot_choose_a_source_or_downgrade(self):
        result = release.check(serve(entry("99.0.0", archive="https://other.invalid/x")))
        self.assertNotIn("other.invalid", json.dumps(result))
        self.assertEqual(release.check(serve(entry("0.0.1")))["status"], "current")

    def test_changed_copy_is_reported(self):
        self.assertFalse(release.check(serve(entry(VERSION)))["matches_release"])

    def test_versions_compare_as_numbers(self):
        self.assertGreater(release.order("0.10.0"), release.order("0.9.0"))
        for value in ("1.0", "v1.0.0", "1.0.0-beta", "01.0.0", None, "1.0.0\n"):
            with self.subTest(value=value), self.assertRaises(Refused):
                release.order(value)

    def test_failure_or_bad_list_does_not_block(self):
        def offline(url, limit):
            raise OSError("private detail")

        bad = [
            offline,
            lambda url, limit: b"<html>",
            lambda url, limit: b"[" * 100_000,
            lambda url, limit: b" " * (limit + 1),
            serve(schema=2),
            serve(),
            serve("text"),
            serve(entry("1.0.0"), entry("2.0.0")),
            serve(entry("2.0.0"), entry("2.0.0")),
            serve(dict(entry("9.0.0"), digest="short")),
            serve(dict(entry("9.0.0"), notes=["Hidden\u202etext"])),
            serve(dict(entry("9.0.0"), title="x" * 500)),
        ]
        for i, fetch in enumerate(bad):
            with self.subTest(case=i):
                result = release.check(fetch)
                self.assertEqual(result["status"], "unknown")
                self.assertNotIn("private detail", json.dumps(result))

    def test_generated_release_files_are_current(self):
        proc = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools/release.py"), "--check"],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_every_agent_is_told_to_check_first(self):
        skill = (ROOT / "skills/skill-guard/SKILL.md").read_text(encoding="utf-8")
        self.assertLess(skill.index("## Check for an update first"), skill.index("## Intake"))
        self.assertIn("update check", (ROOT / "integration/POLICY.md").read_text(encoding="utf-8"))
