#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本机体检：把 tests/ 和 examples/ 里的每个 .jol 都跑一遍两个后端。

只看「能不能跑通」，不做输出比对（输出比对在 run_tests / check_jit 里）。
目的是拿到一张全景表，看清哪个后端缺哪一块。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
ENV = dict(os.environ)
ENV["PYTHONIOENCODING"] = "utf-8"
ENV["JOLT_MOCK"] = "1"


def collect():
    files = []
    for sub in ("tests", "examples/algo", "examples"):
        d = os.path.join(ROOT, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".jol") and not fn.startswith("_"):
                p = os.path.join(d, fn)
                rel = os.path.relpath(p, ROOT).replace("\\", "/")
                if rel not in files:
                    files.append(rel)
    return files


def run(script, rel):
    p = subprocess.run([PY, "-X", "utf8", script, rel],
                       capture_output=True, cwd=ROOT, env=ENV, timeout=120)
    err = p.stderr.decode("utf-8", "replace").strip().splitlines()
    first = err[-1] if err else ""
    return p.returncode, first


def main():
    files = collect()
    rows = []
    for rel in files:
        rc_i, err_i = run("jolt.py", rel)
        rc_c, err_c = run("joltcc.py", rel)
        rows.append((rel, rc_i, err_i, rc_c, err_c))

    def mark(rc):
        return "ok" if rc == 0 else "FAIL"

    print(f"{'文件':<34}{'解释器':<10}{'编译器':<10}编译器备注")
    print("-" * 78)
    ok_i = ok_c = 0
    for rel, rc_i, err_i, rc_c, err_c in rows:
        ok_i += rc_i == 0
        ok_c += rc_c == 0
        note = ""
        if rc_c != 0:
            note = err_c
            for prefix in ("joltcc: ", "jolt: "):
                if note.startswith(prefix):
                    note = note[len(prefix):]
            note = note[:38]
        print(f"{rel:<34}{mark(rc_i):<10}{mark(rc_c):<10}{note}")

    print("-" * 78)
    print(f"解释器 {ok_i}/{len(rows)}    编译器 {ok_c}/{len(rows)}")
    return 0 if ok_i == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
