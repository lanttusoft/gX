#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I184 — controls for the checked CPU test manifest and runner.
import unittest

import check_cpu_runner as runner


class CheckCpuRunnerTests(unittest.TestCase):
    def test_manifest_is_valid(self):
        commands = runner.manifest_commands(runner.DEFAULT_MANIFEST)
        runner.validate_commands(commands)
        self.assertGreaterEqual(len(commands), 60)

    def test_duplicate_manifest_entry_is_rejected(self):
        commands = runner.manifest_commands(runner.DEFAULT_MANIFEST)
        with self.assertRaises(RuntimeError):
            runner.validate_commands(commands + [commands[0]])



if __name__ == "__main__":
    unittest.main()
