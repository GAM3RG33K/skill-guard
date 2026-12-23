"""The fallbacks for systems without Unix file calls must be as strict as the originals."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from support import WINDOWS, link_file, link_folder, put
import test_integration  # Adds the engine to the import path.
from guardcore import artifacts, targets

host = test_integration.host


class Portable(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.skill = self.root / "skill"
        (self.skill / "scripts").mkdir(parents=True)
        put(self.skill / "SKILL.md", "text\r\nmore\n")
        put(self.skill / "scripts/run.py", "pass\n")

    def test_both_readers_agree(self):
        if not WINDOWS:
            (self.skill / "scripts/run.py").chmod(0o700)
        files = artifacts.read_folder_by_path(self.skill)
        self.assertEqual(files, artifacts.read_folder(self.skill))
        self.assertEqual(files["SKILL.md"]["text"], "text\r\nmore\n")
        self.assertEqual(files["scripts/run.py"]["executable"], not WINDOWS)
        with patch.object(artifacts.os, "supports_fd", set()):
            self.assertEqual(artifacts.read_folder(self.skill), files)

    def refused(self, folder=None):
        for read in (artifacts.read_folder, artifacts.read_folder_by_path):
            with self.assertRaises((artifacts.Refused, OSError)):
                read(folder or self.skill)

    def test_linked_folder(self):
        link_folder(self.skill / "extra", self.root)
        self.assertTrue(artifacts.redirected(self.skill / "extra"))
        self.refused()

    def test_linked_root(self):
        link_folder(self.root / "alias", self.skill)
        self.refused(self.root / "alias")

    def test_linked_file(self):
        put(self.root / "outside", "private")
        link_file(self.skill / "extra", self.root / "outside")
        self.refused()

    def test_hard_link(self):
        put(self.root / "outside", "private")
        os.link(self.root / "outside", self.skill / "extra")
        self.refused()

    def test_limits(self):
        with patch.object(artifacts, "MAX_FILES", 1):
            self.refused()
        with patch.object(artifacts, "TOTAL_LIMIT", 12):
            self.refused()
        put(self.skill / "large.txt", "x" * (artifacts.FILE_LIMIT + 1))
        self.refused()

    def test_folder_swapped_while_reading(self):
        real, calls = os.lstat, []

        def swapped(path, **kwargs):
            if Path(path) == self.skill:
                calls.append(path)
                if len(calls) == 2:
                    return real(self.root)
            return real(path, **kwargs)

        with patch.object(artifacts.os, "lstat", swapped), self.assertRaises(artifacts.Refused):
            artifacts.read_folder_by_path(self.skill)

    def test_rename_never_replaces(self):
        moves = [targets.exclusive_rename] + ([] if WINDOWS else [targets.claim_and_rename])
        for i, move in enumerate(moves):
            base = self.root / str(i)
            base.mkdir()
            for kind in ("file", "folder"):
                with self.subTest(move=move.__name__, kind=kind):
                    source, taken, free = (base / f"{kind}-{n}" for n in ("source", "taken", "free"))
                    if kind == "file":
                        put(source, "new")
                        put(taken, "old")
                    else:
                        source.mkdir()
                        put(source / "a", "new")
                        taken.mkdir()  # Even an empty folder is never replaced.
                    with self.assertRaises(OSError):
                        move(source, taken)
                    self.assertTrue(source.exists())
                    self.assertEqual(taken.read_bytes() if kind == "file" else list(taken.iterdir()),
                                     b"old" if kind == "file" else [])
                    move(source, free)
                    self.assertFalse(source.exists())
                    self.assertEqual((free if kind == "file" else free / "a").read_bytes(), b"new")

    @unittest.skipUnless(WINDOWS, "Windows paths")
    def test_plain_path_has_no_spaces(self):
        folder = self.root / "Two Words"
        folder.mkdir()
        short = host.plain(folder)
        self.assertNotIn(" ", short)
        self.assertTrue(os.path.samefile(short, folder))
