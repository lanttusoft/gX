#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I274] transactional-persistence failure check (Astra A4): compile
#   a small native harness against platform.c and exercise injected write/
#   flush/close/replace failures, old-content preservation, durable and
#   non-durable replacement, temporary-file cleanup and concurrent writers.
"""Compile and run transactional persistence failure-injection checks."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
HARNESS_SOURCE = r'''
#define _POSIX_C_SOURCE 200809L
#include "common/platform.h"
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static int errors = 0;

static void check(int condition, const char *label)
{
    if (!condition) {
        printf("FAIL: %s\n", label);
        errors++;
    }
}

static long read_bytes(const char *path, unsigned char *out, size_t cap)
{
    FILE *file = fopen(path, "rb");
    if (!file) return -1;
    size_t got = fread(out, 1, cap, file);
    int bad = ferror(file) || fclose(file) != 0;
    if (bad) return -1;
    return (long)got;
}

static int temp_leftovers(const char *directory, const char *prefix)
{
    DIR *dir = opendir(directory);
    if (!dir) return 1;
    int found = 0;
    struct dirent *entry;
    while ((entry = readdir(dir)) != NULL) {
        if (strstr(entry->d_name, ".gxtmp.") != NULL
            || strstr(entry->d_name, prefix) != NULL) {
            if (strcmp(entry->d_name, prefix) != 0) found++;
        }
    }
    closedir(dir);
    return found;
}

static void reset_target(const char *path, const char *text)
{
    FILE *file = fopen(path, "wb");
    if (!file) {
        printf("FAIL: cannot create %s\n", path);
        errors++;
        return;
    }
    fwrite(text, 1, strlen(text), file);
    fclose(file);
}

static int write_payload(const char *path, int id, int serial)
{
    unsigned char data[512];
    char tag[32];
    int length = snprintf(tag, sizeof(tag), "writer=%d serial=%d\n",
        id, serial);
    memset(data, (unsigned char)('A' + (id % 26)), sizeof(data));
    memcpy(data, tag, (size_t)length);
    int rc = gX_Platform_WriteFileAtomic((const gX_I8 *)path, data,
        (gX_U64)sizeof(data), 0);
    return rc == 0 && data[sizeof(data) - 1] == (unsigned char)('A'
        + (id % 26));
}

static void concurrent_writers(const char *directory, const char *path)
{
#if !defined(_WIN32)
    const int writers = 6;
    const int rounds = 12;
    pid_t children[6];
    for (int i = 0; i < writers; i++) {
        pid_t pid = fork();
        if (pid == 0) {
            int ok = 1;
            for (int r = 0; r < rounds; r++) {
                if (!write_payload(path, i, r)) {
                    ok = 0;
                    break;
                }
            }
            _exit(ok ? 0 : 1);
        }
        check(pid > 0, "fork failed");
        if (pid > 0) children[i] = pid;
        else return;
    }
    for (int i = 0; i < writers; i++) {
        int status = 0;
        if (waitpid(children[i], &status, 0) < 0 || !WIFEXITED(status)
            || WEXITSTATUS(status) != 0) {
            check(0, "concurrent writer failed");
        }
    }
    unsigned char data[2048];
    long length = read_bytes(path, data, sizeof(data));
    check(length == 512, "concurrent final length is a complete write");
    if (length == 512) {
        unsigned char fill = data[511];
        int uniform = 1;
        for (long i = 0; i < length; i++) {
            if (data[i] != fill && i >= 32) { uniform = 0; break; }
        }
        check(uniform, "concurrent final content is not torn");
        char expected[32];
        int found = 0;
        for (int id = 0; id < writers && !found; id++) {
            for (int serial = 0; serial < rounds && !found; serial++) {
                int n = snprintf(expected, sizeof(expected),
                    "writer=%d serial=%d\n", id, serial);
                if (n > 0 && (long)n <= length
                    && memcmp(data, expected, (size_t)n) == 0) found = 1;
            }
        }
        check(found, "concurrent final content has no complete writer tag");
    }
    (void)directory;
#else
    (void)directory;
    (void)path;
#endif
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        printf("FAIL: usage: harness <directory>\n");
        return 2;
    }
    const char *dir = argv[1];
    char path[1024];
    char expected_old[128];
    unsigned char buffer[2048];
    snprintf(path, sizeof(path), "%s/preset.json", dir);
    snprintf(expected_old, sizeof(expected_old), "{\"name\":\"old\"}");

    reset_target(path, expected_old);
    const char *fresh = "{\"name\":\"fresh\",\"count\":7}";
    check(gX_Platform_WriteFileAtomic((const gX_I8 *)path, fresh,
        strlen(fresh), 1) == 0, "durable atomic write succeeds");
    long read_len = read_bytes(path, buffer, sizeof(buffer));
    check(read_len == (long)strlen(fresh)
        && memcmp(buffer, fresh, (size_t)read_len) == 0,
        "durable atomic write published exact bytes");
    check(temp_leftovers(dir, "preset.json") == 0,
        "durable success leaves no temp");

    const char *stages[] = {"open", "write", "flush", "close", "replace"};
    for (size_t i = 0; i < sizeof(stages) / sizeof(stages[0]); i++) {
        reset_target(path, expected_old);
        setenv("GX_T_PERSIST_FAIL", stages[i], 1);
        int rc = gX_Platform_WriteFileAtomic((const gX_I8 *)path, fresh,
            strlen(fresh), 1);
        unsetenv("GX_T_PERSIST_FAIL");
        check(rc != 0, "injected stage fails the save");
        read_len = read_bytes(path, buffer, sizeof(buffer));
        check(read_len == (long)strlen(expected_old)
            && memcmp(buffer, expected_old, (size_t)read_len) == 0,
            "failed save preserves old content");
        check(temp_leftovers(dir, "preset.json") == 0,
            "failed save removes its private temp");
    }

    reset_target(path, expected_old);
    check(gX_Platform_WriteFileAtomic((const gX_I8 *)path, fresh,
        strlen(fresh), 0) == 0, "non-durable atomic write succeeds");
    read_len = read_bytes(path, buffer, sizeof(buffer));
    check(read_len == (long)strlen(fresh)
        && memcmp(buffer, fresh, (size_t)read_len) == 0,
        "non-durable write published exact bytes");

    reset_target(path, expected_old);
    check(gX_Platform_WriteFileAtomic((const gX_I8 *)path, fresh, 0, 0) == 0,
        "empty atomic write succeeds");
    check(read_bytes(path, buffer, sizeof(buffer)) == 0,
        "empty write truncates/replaces destination");

    concurrent_writers(dir, path);
    check(temp_leftovers(dir, "preset.json") == 0,
        "concurrent writers leave no temp");

    printf("PERSISTENCE_FAILURE_CHECK: %s errors=%d\n",
        errors ? "FAIL" : "PASS", errors);
    return errors ? 1 : 0;
}
'''


def find_compiler():
    for name in ("cc", "gcc"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def run_check(compiler=None):
    compiler = compiler or find_compiler()
    if not compiler:
        return 2, "persistence_failure_check: C compiler (cc/gcc) not found"
    with tempfile.TemporaryDirectory(prefix="gx_persistence_") as directory:
        work = Path(directory)
        source = work / "harness.c"
        binary = work / "harness"
        data_dir = work / "data"
        data_dir.mkdir()
        source.write_text(HARNESS_SOURCE, encoding="utf-8")
        compile_result = subprocess.run(
            [compiler, "-std=gnu11", "-Wall", "-Wextra",
             "-I", str(ROOT / "src"), str(source),
             str(ROOT / "src" / "common" / "platform.c"),
             "-o", str(binary)],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120, check=False)
        if compile_result.returncode != 0:
            return compile_result.returncode, (
                "persistence_failure_check: harness compile failed\n"
                + compile_result.stdout)
        run = subprocess.run(
            [str(binary), str(data_dir)], text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120, check=False)
        return run.returncode, run.stdout or ""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=None)
    args = parser.parse_args(argv)
    try:
        code, output = run_check(args.cc)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"PERSISTENCE_FAILURE_CHECK: FAIL — {error}", file=sys.stderr)
        return 2
    if code != 0:
        print(f"PERSISTENCE_FAILURE_CHECK: FAIL — exit {code}",
              file=sys.stderr)
        if output.strip():
            print(output.rstrip(), file=sys.stderr)
        return 1
    print("PERSISTENCE_FAILURE_CHECK: PASS — write/flush/close/replace/"
          "open failures preserve old content, durable/non-durable replace, "
          "empty write, no temp leftovers, concurrent writers")


if __name__ == "__main__":
    sys.exit(main())
