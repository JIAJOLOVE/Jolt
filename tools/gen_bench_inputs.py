#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 bench_algo.py 要的三个大输入文件。

仓库里不放这些文件（几 MB），以前是手工造的——所以 bench 跑不起来，
「性能底线」也就无从核算。固定种子，结果可复现。

    python tools/gen_bench_inputs.py
"""

import os
import random

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests")


def bottles(n=100_000, seed=7):
    """n 个位置各放不同数量的瓶子；Q 个查询，一半命中一半不命中"""
    rng = random.Random(seed)
    counts = list(range(1, n + 1))
    rng.shuffle(counts)
    queries = [counts[rng.randrange(n)] for _ in range(n // 2)]
    queries += [n + rng.randrange(1, n) for _ in range(n // 2)]
    rng.shuffle(queries)
    parts = [str(n)] + [str(c) for c in counts] + [str(len(queries))] + [str(q) for q in queries]
    return " ".join(parts) + "\n"


def gems(total=500_000, tests=5, seed=11):
    """T 组，每组 n k + n 个数；数组总和约 total"""
    rng = random.Random(seed)
    per = total // tests
    lines = [str(tests)]
    for _ in range(tests):
        n = per
        k = rng.randrange(0, n // 10 + 1)
        arr = [rng.randrange(1, 10**9) for _ in range(n)]
        lines.append(f"{n} {k}")
        lines.append(" ".join(str(v) for v in arr))
    return "\n".join(lines) + "\n"


def subseq(n=100_000, seed=13):
    """n 个 30 位随机整数"""
    rng = random.Random(seed)
    arr = [rng.randrange(1, 1 << 30) for _ in range(n)]
    return f"{n}\n" + " ".join(str(v) for v in arr) + "\n"


def main():
    os.makedirs(OUT, exist_ok=True)
    made = [
        ("_big_bottles.txt", bottles()),
        ("_big_gems.txt", gems()),
        ("_big_subseq.txt", subseq()),
    ]
    for name, text in made:
        path = os.path.join(OUT, name)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(f"{name:<20} {os.path.getsize(path) / 1024 / 1024:>6.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
