#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对拍 examples/algo/bottles.jol 与 Python 参考实现。"""

import os
import random
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOLT = os.path.join(ROOT, "jolt.py")
SCRIPT = os.path.join(ROOT, "examples", "algo", "bottles.jol")


def run(inp):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    t0 = time.time()
    p = subprocess.run(
        [sys.executable, "-X", "utf8", JOLT, SCRIPT],
        input=inp.encode("utf-8"),
        capture_output=True,
        cwd=ROOT,
        env=env,
    )
    return p.stdout.decode("utf-8"), p.stderr.decode("utf-8"), p.returncode, time.time() - t0


def expected(n, vals, queries):
    table = {v: i + 1 for i, v in enumerate(vals)}
    return "".join(f"{table.get(m, 0)}\n" for m in queries)


def build(n, vals, queries):
    body = f"{n}\n{' '.join(map(str, vals))}\n{len(queries)}\n"
    body += "".join(f"{m}\n" for m in queries)
    return body


def main():
    # 1. 题面样例
    sample = "5\n1 2 4 3 5\n2\n4\n7\n"
    out, err, rc, _ = run(sample)
    if out != "3\n0\n" or rc != 0:
        print(f"FAIL sample: out={out!r} err={err!r} rc={rc}")
        return 1
    print("PASS sample")

    # 2. 随机对拍
    random.seed(20261202)
    for trial in range(40):
        n = random.randint(1, 200)
        vals = random.sample(range(1, 20000), n)
        q = random.randint(0, 40)
        queries = [
            random.choice(vals) if random.random() < 0.6 else random.randint(1, 30000)
            for _ in range(q)
        ]
        inp = build(n, vals, queries)
        out, err, rc, _ = run(inp)
        exp = expected(n, vals, queries)
        if out != exp or rc != 0:
            print(f"FAIL random trial {trial}: rc={rc} err={err!r}")
            print(f"  expected {exp!r}")
            print(f"  actual   {out!r}")
            return 1
    print("PASS 40 random cases")

    # 3. 大数据性能
    n = 100000
    vals = random.sample(range(1, 10_000_000), n)
    queries = [random.choice(vals) for _ in range(100000)]
    inp = build(n, vals, queries)
    out, err, rc, secs = run(inp)
    exp = expected(n, vals, queries)
    if out != exp or rc != 0:
        print(f"FAIL big case: rc={rc} err={err[:200]!r}")
        return 1
    print(f"PASS n=Q=100000 in {secs:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
