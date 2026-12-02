#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对拍能量宝石与位与子序列两题。"""

import os
import random
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOLT = os.path.join(ROOT, "jolt.py")
GEMS = os.path.join(ROOT, "examples", "algo", "gems.jol")
SUBSEQ = os.path.join(ROOT, "examples", "algo", "subseq.jol")


def run(script, inp):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    t0 = time.time()
    p = subprocess.run(
        [sys.executable, "-X", "utf8", JOLT, script],
        input=inp.encode("utf-8"),
        capture_output=True,
        cwd=ROOT,
        env=env,
    )
    return p.stdout.decode("utf-8"), p.stderr.decode("utf-8"), p.returncode, time.time() - t0


def ref_gems(cases):
    out = []
    for n, k, a in cases:
        s = sorted(a)
        if k >= n - 1:
            out.append(0)
            continue
        best = s[n - 1] - s[0]
        for j in range(k + 1):
            d = s[n - (k - j) - 1] - s[j]
            best = min(best, d)
        out.append(best)
    return out


def ref_subseq(a):
    best = [0] * 31
    ans = 0
    for x in a:
        mx = 0
        y = x
        b = 0
        while y:
            if y & 1:
                mx = max(mx, best[b])
            y >>= 1
            b += 1
        cur = mx + 1
        y = x
        b = 0
        while y:
            if y & 1:
                best[b] = max(best[b], cur)
            y >>= 1
            b += 1
        ans = max(ans, cur)
    return ans


def main():
    random.seed(20261202)
    mode = sys.argv[1] if len(sys.argv) > 1 else "fast"
    big = int(sys.argv[2]) if len(sys.argv) > 2 else 20000

    # ---- 能量宝石 ----
    sample = "2\n8 3\n1 2 3 4 5 6 7 8\n4 3\n100 1 100 2\n"
    out, err, rc, _ = run(GEMS, sample)
    if out != "4\n0\n" or rc != 0:
        print(f"FAIL gems sample: out={out!r} err={err!r}")
        return 1
    print("PASS gems sample")

    for trial in range(40):
        T = random.randint(1, 4)
        cases = []
        for _ in range(T):
            n = random.randint(1, 30)
            k = random.randint(0, n + 2)
            a = [random.randint(0, 50) for _ in range(n)]
            cases.append((n, k, a))
        inp = str(T) + "\n"
        for n, k, a in cases:
            inp += f"{n} {k}\n{' '.join(map(str, a))}\n"
        out, err, rc, _ = run(GEMS, inp)
        exp = "".join(f"{v}\n" for v in ref_gems(cases))
        if out != exp or rc != 0:
            print(f"FAIL gems trial {trial}: rc={rc} err={err[:120]!r}")
            print(f"  input {inp!r}")
            print(f"  exp {exp!r} act {out!r}")
            return 1
    print("PASS gems 40 random cases")

    # ---- 位与子序列 ----
    sample = "3\n1 2 3\n"
    out, err, rc, _ = run(SUBSEQ, sample)
    if out != "2\n" or rc != 0:
        print(f"FAIL subseq sample: out={out!r} err={err!r}")
        return 1
    print("PASS subseq sample")

    for trial in range(40):
        n = random.randint(1, 40)
        a = [random.randint(0, 255) for _ in range(n)]
        inp = f"{n}\n{' '.join(map(str, a))}\n"
        out, err, rc, _ = run(SUBSEQ, inp)
        exp = f"{ref_subseq(a)}\n"
        if out != exp or rc != 0:
            print(f"FAIL subseq trial {trial}: rc={rc} err={err[:120]!r}")
            print(f"  input {a}")
            print(f"  exp {exp!r} act {out!r}")
            return 1
    print("PASS subseq 40 random cases")

    if mode not in ("perf", "gems", "subseq"):
        print("(skip perf; run with: check_algo2.py perf|gems|subseq <n>)")
        return 0

    # ---- 性能 ----
    n = big
    if mode != "gems":
        a = [random.randint(0, 10 ** 9) for _ in range(n)]
        inp = f"{n}\n{' '.join(map(str, a))}\n"
        out, err, rc, secs = run(SUBSEQ, inp)
        exp = f"{ref_subseq(a)}\n"
        if out != exp or rc != 0:
            print(f"FAIL subseq big: rc={rc} err={err[:120]!r}")
            return 1
        print(f"PASS subseq n={n} in {secs:.2f}s")

    if mode == "subseq":
        return 0

    cases = []
    total = 0
    while total < n:
        size = random.randint(1, 2000)
        size = min(size, n - total)
        k = random.randint(0, size)
        cases.append((size, k, [random.randint(0, 10 ** 9) for _ in range(size)]))
        total += size
    inp = str(len(cases)) + "\n"
    for size, k, a in cases:
        inp += f"{size} {k}\n{' '.join(map(str, a))}\n"
    out, err, rc, secs = run(GEMS, inp)
    exp = "".join(f"{v}\n" for v in ref_gems(cases))
    if out != exp or rc != 0:
        print(f"FAIL gems big: rc={rc} err={err[:120]!r}")
        return 1
    print(f"PASS gems N={total} in {secs:.2f}s")

    return 0


if __name__ == "__main__":
    sys.exit(main())
