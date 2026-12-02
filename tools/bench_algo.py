#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三道算法题：解释器 vs 原生编译器，五次取最小。"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOLT = os.path.join(ROOT, "jolt.py")
JOLTCC = os.path.join(ROOT, "joltcc.py")

CASES = [
    ("瓶子     n=Q=1e5", "examples/algo/bottles.jol", "tests/_big_bottles.txt"),
    ("能量宝石 N=5e5  ", "examples/algo/gems.jol", "tests/_big_gems.txt"),
    ("位与子序列 n=1e5", "examples/algo/subseq.jol", "tests/_big_subseq.txt"),
]


def best(script, src, inp, runs=5):
    t = []
    for _ in range(runs):
        with open(os.path.join(ROOT, inp), "rb") as f:
            t0 = time.perf_counter()
            p = subprocess.run([sys.executable, "-X", "utf8", script, os.path.join(ROOT, src)],
                               stdin=f, capture_output=True, cwd=ROOT)
            t.append(time.perf_counter() - t0)
        if p.returncode != 0:
            return None, p.stderr.decode("utf-8", "replace")[:120]
    return min(t), None


def main():
    print(f"{'题目':<20} {'解释器':>10} {'原生':>10} {'倍数':>8}")
    for label, src, inp in CASES:
        a, ea = best(JOLT, src, inp)
        b, eb = best(JOLTCC, src, inp)
        if a is None or b is None:
            print(f"{label}  FAIL {ea or eb}")
            continue
        print(f"{label} {a:>9.3f}s {b:>9.3f}s {a / b:>7.1f}x")
    return 0


if __name__ == "__main__":
    sys.exit(main())
