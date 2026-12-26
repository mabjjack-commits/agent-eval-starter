"""Exercise archive checks without contacting a network."""

import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import locked_tools as tools


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.stage = Path(directory.name)
        self.pin = {"commit": "a" * 40, "files": {"LICENSE": tools.sha(b"license")}}

    def archive(self, body, kind=tarfile.REGTYPE):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            root = tools.SPLIT + "-" + self.pin["commit"]
            member = tarfile.TarInfo(root + "/LICENSE")
            member.type = kind
            member.size = len(body)
            archive.addfile(member, io.BytesIO(body))
            archive.addfile(tarfile.TarInfo(root + "/unexpected.py"))
        stream.seek(0)
        return stream

    def simulate(self, stream):
        with patch.object(tools, "build_opener") as opener:
            opener.return_value.open.return_value = stream
            tools.download(tools.SPLIT, self.pin, self.stage)

    def test_only_listed_regular_files(self):
        self.simulate(self.archive(b"license"))
        self.assertEqual(list((self.stage / tools.SPLIT).iterdir()),
                         [self.stage / tools.SPLIT / "LICENSE"])

    def test_bad_hash_or_link_refused(self):
        for stream in (self.archive(b"wrong"), self.archive(b"", tarfile.SYMTYPE)):
            with self.assertRaises(tools.DependencyError):
                self.simulate(stream)
        self.assertFalse((self.stage / tools.SPLIT).exists())
