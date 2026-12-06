#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: exhaustive executable model for docs/gfx_state_machines.md.
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import test_gfx_state_machine as model  # noqa: E402


def main():
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(model)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        print("GFX_STATE_MACHINE: FAIL")
        return 1
    print("GFX_STATE_MACHINE: PASS "
          f"frame_states={len(model.FRAME_STATES)} "
          f"reload_states={len(model.RELOAD_STATES)} "
          f"display_states={len(model.DISPLAY_STATES)} "
          f"tests={result.testsRun}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
