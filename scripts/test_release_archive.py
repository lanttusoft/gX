#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I169 release archive label/ref agreement controls.
import io
from pathlib import Path
import tarfile
import unittest
from unittest import mock

import release_archive


README = "gX\n===\n\nv0.46.0 (beta)\n"


class ReleaseArchiveTests(unittest.TestCase):
    def test_label_from_readme(self):
        self.assertEqual(release_archive.label_from_readme(README), "v0.46.0")
        self.assertEqual(
            release_archive.label_from_readme("gX\n===\n\nv1.2.3_rc1\n"),
            "v1.2.3_rc1")
        with self.assertRaises(RuntimeError):
            release_archive.label_from_readme("no version here\n")

    def test_version_label_reads_selected_ref(self):
        def fake_run(command, cwd=None):
            self.assertIn("show", command)
            if command[-1] == "HEAD:readme.txt":
                return README
            if command[-1] == "v0.45.0:readme.txt":
                return "gX\n===\n\nv0.45.0 (beta)\n"
            raise AssertionError(command)

        with mock.patch.object(release_archive, "run", side_effect=fake_run):
            self.assertEqual(release_archive.version_label("HEAD"), "v0.46.0")
            self.assertEqual(
                release_archive.version_label("v0.45.0"), "v0.45.0")

    def test_archive_prefix_uses_selected_label(self):
        result = mock.Mock(returncode=0, stdout=b"archive", stderr=b"")
        with mock.patch.object(release_archive.subprocess, "run",
                               return_value=result) as run:
            data, prefix = release_archive.archive_bytes("v0.45.0", "v0.45.0")
        self.assertEqual(data, b"archive")
        self.assertEqual(prefix, "gX-v0.45.0/")
        self.assertIn("--prefix=gX-v0.45.0/", run.call_args.args[0])

    def test_check_rejects_readme_from_another_version(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            content = b"gX\n===\n\nv0.45.0 (beta)\n"
            info = tarfile.TarInfo("gX-v0.46.0/readme.txt")
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
        with mock.patch.object(release_archive, "version_label",
                               return_value="v0.46.0"), \
                mock.patch.object(release_archive, "archive_bytes",
                                  return_value=(data.getvalue(),
                                                "gX-v0.46.0/")), \
                mock.patch.object(release_archive, "write_outputs") as write:
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                release_archive.check("HEAD", Path("/tmp/unused"))
        write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
