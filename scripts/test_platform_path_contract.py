#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I138 — path canonicalization must be portable (MinGW _fullpath) and
#   capacity-checked; no raw POSIX realpath into fixed schema buffers.

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
PLATFORM_H = ROOT / "src/common/platform.h"
PLATFORM_C = ROOT / "src/common/platform.c"
PATH_C = ROOT / "src/common/path.c"
ADMISSION_H = ROOT / "src/common/admission.h"
ADMISSION_C = ROOT / "src/common/admission.c"
SCHEMA_C = ROOT / "src/renderer/gfx/schema.c"
CMAKE = ROOT / "CMakeLists.txt"
API = ROOT / "docs/api_reference.md"
MAKEFILE = ROOT / "Makefile"


class PlatformPathContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.platform_h = PLATFORM_H.read_text()
        cls.platform_c = PLATFORM_C.read_text()
        cls.path_c = PATH_C.read_text()
        cls.admission_h = ADMISSION_H.read_text()
        cls.admission_c = ADMISSION_C.read_text()
        cls.schema_c = SCHEMA_C.read_text()
        cls.cmake = CMAKE.read_text()
        cls.api = API.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_helper_is_portable_and_capacity_checked(self):
        self.assertIn("gX_Platform_RealPath", self.platform_h)
        self.assertIn("gX_Platform_RealPath", self.platform_c)
        self.assertIn("_fullpath(NULL", self.platform_c)
        self.assertIn("realpath((const char *)path, NULL)", self.platform_c)
        self.assertIn("stat((const char *)path, &info)", self.platform_c)
        self.assertIn("length < (size_t)size", self.platform_c)
        self.assertIn("free(resolved)", self.platform_c)

    def test_callers_use_helper(self):
        self.assertIn("gX_Platform_RealPath", self.admission_c)
        self.assertIn("gX_Admission_RegularFile", self.admission_h)
        self.assertIn("gX_Admission_InRoot", self.admission_h)
        for name, source in (("admission", self.admission_c),
                             ("path", self.path_c),
                             ("schema", self.schema_c)):
            self.assertIsNone(re.search(r"\brealpath\s*\(", source), name)

    def test_build_and_docs_register_the_helper(self):
        self.assertIn("src/common/platform.c", self.cmake)
        self.assertIn("src/common/admission.c", self.cmake)
        self.assertIn("RealPath", self.api)
        self.assertIn("gX_Admission_", self.api)
        self.assertIn("test_platform_path_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
