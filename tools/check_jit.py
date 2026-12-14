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
    "tests/t15_input.jol",
    "tests/t16_map.jol",
    "tests/t17_file.jol",
    "tests/t18_mount.jol",
    "tests/t19_macro.jol",
    "tests/t20_str.jol",
    "tests/t24_sc_native.jol",
    "tests/t43_sum_float.jol",
    "tests/t25_strops.jol",
    "tests/t26_float.jol",
    "tests/t27_floatcmp.jol",
    "tests/t39_math.jol",
    "tests/t40_math2.jol",
    "tests/t41_minmax.jol",
    "tests/t42_pad.jol",
    "tests/t45_ptr.jol",
    "tests/t46_beacon.jol",
    "examples/algo/gems.jol",
    "examples/algo/subseq.jol",
    "examples/algo/bottles.jol",
]

# 编译器必须明确拒绝的用例（不能静默算错），值是错误里必须出现的片段
MUST_FAIL = {
    "tests/t43_sum_float.jol": "sum(list[float])",
    "tests/t46_beacon.jol": "信标 属于应用侧能力",
}

STDIN = {
    "tests/t15_input.jol": "5 1 2 4 3 5\n2\n4\n",
    "examples/algo/gems.jol": "2\n8 3\n1 2 3 4 5 6 7 8\n4 3\n100 1 100 2\n",
    "examples/algo/subseq.jol": "3\n1 2 3\n",
    "examples/algo/bottles.jol": "5\n1 2 4 3 5\n2\n4\n7\n",
}


def run(script, path, stdin_text=None):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["JOLT_MOCK"] = "1"
    p = subprocess.run(
        [sys.executable, "-X", "utf8", script, path],
        capture_output=True,
        cwd=ROOT,
        env=env,
        input=(stdin_text or "").encode("utf-8"),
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
        a_out, a_err, a_rc = run(JOLT, path, STDIN.get(rel))
        b_out, b_err, b_rc = run(JOLTCC, path, STDIN.get(rel))

        if rel in MUST_FAIL:
            want = MUST_FAIL[rel]
            if a_rc != 0:
                print(f"SKIP {rel} (interpreter exit {a_rc})")
                continue
            if b_rc == 0:
                print(f"FAIL {rel}: 编译器本该拒绝，却算出了 {b_out.strip()!r}")
                continue
            if want not in b_err:
                print(f"FAIL {rel}: 报错里没有 {want!r}")
                continue
            print(f"PASS {rel} (编译器正确拒绝)")
            ok += 1
            continue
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
