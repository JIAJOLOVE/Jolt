#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""编译器 vs 解释器 对拍：同一份 .jol，两边输出必须逐字节一致。

用法:
    python tools/check_jit.py            # 跑默认用例集
    python tools/check_jit.py a.jol b.jol
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOLT = os.path.join(ROOT, "jolt.py")
JOLTCC = os.path.join(ROOT, "joltcc.py")

DEFAULT = [
    "tests/t01_hello.jol",
    "tests/t05_loops.jol",
    "tests/t10_sub.jol",
    "tests/t12_bit.jol",
    "tests/t13_strings.jol",
    "tests/t14_list.jol",
]


def run(script, path):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run(
        [sys.executable, "-X", "utf8", script, path],
        capture_output=True,
        cwd=ROOT,
        env=env,
    )
    return (
        p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
        p.stderr.decode("utf-8", "replace"),
        p.returncode,
    )


def main(argv):
    files = argv[1:] or DEFAULT
    ok = 0
    for rel in files:
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            print(f"SKIP {rel} (not found)")
            continue
        a_out, a_err, a_rc = run(JOLT, path)
        b_out, b_err, b_rc = run(JOLTCC, path)
        if b_rc != 0:
            print(f"FAIL {rel}: compiler exit {b_rc}  {b_err.strip().splitlines()[:1]}")
            continue
        if a_rc != 0:
            print(f"SKIP {rel} (interpreter exit {a_rc})")
            continue
        if a_out == b_out:
            print(f"PASS {rel}")
            ok += 1
        else:
            print(f"FAIL {rel}: output mismatch")
            al, bl = a_out.splitlines(), b_out.splitlines()
            for i in range(max(len(al), len(bl))):
                x = al[i] if i < len(al) else "<none>"
                y = bl[i] if i < len(bl) else "<none>"
                if x != y:
                    print(f"   line {i+1}: interp {x!r}  native {y!r}")
                    break
    print(f"\n{ok}/{len(files)} matched")
    return 0 if ok == len(files) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
