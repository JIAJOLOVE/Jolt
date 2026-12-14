#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt 测试运行器：跑 tests/*.jol 并与期望输出逐字比对。

用法:
    python tests/run_tests.py          # 跑全部
    python tests/run_tests.py t03      # 只跑名字含 t03 的
输出只用 ASCII，避免控制台编码干扰。
"""

import os
import re
import sys
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
JOLT = os.path.join(ROOT, "jolt.py")

CASES = [
    ("t01_hello.jol", "Hello World\n"),
    ("t02_basics.jol", (
        "3 2\n"
        "Hello TODO TODO | 15\n"
        "2\n"
        "Hello DONE DONE\n"
        "ABCdef\n"
        "3 -> a|b|c\n"
        "true\n"
        "50\n"
        "true\n"
    )),
    ("t03_scan.jol", (
        "a.c    2 \u5904\n"
        "c.py    1 \u5904\n"
        "\u5408\u8ba1 3 \u5904\n"
    )),
    ("t04_filter.jol", (
        "\u8fc7\u6ee4\uff1aa.c\n"
        "\u7532 \u2192 a.c  (.c)\n"
        "\u4e59 \u2192 b.c  (.c)\n"
        "\u4e19 \u2192 c.py  (.py)\n"
    )),
    ("t05_loops.jol", (
        "1\n3\n5\n7\n"
        "\u7b2c 1 \u4e2a\n"
        "\u4e8c\n"
        "\u7b2c 3 \u4e2a\n"
    )),
    ("t06_interp.jol", "Hello Jolt v1\n"),
    ("t07_float.jol", (
        "3.5\n3.0\n0.5\n3\n3.5\n2.5\n4\n3\n4\n3.0\n"
        "true\n2.5\n3\n5\n3.5\n3.0\n0\n1\n1\n"
    )),
    ("t08_bubble.jol", (
        "\u6392\u5e8f\u524d\uff1a 5, 2, 9, 1, 7, 3\n"
        "\u6392\u5e8f\u540e\uff1a 1, 2, 3, 5, 7, 9\n"
    )),
    ("t09_sort.jol", (
        "5, 2, 9, 1, 7, 3\n"
        "1, 2, 3, 5, 7, 9\n"
        "5, 2, 9, 1, 7, 3\n"
        "alice bob charlie\n"
        "3\n"
    )),
    ("t10_sub.jol", "7\n6\n-5\n12\n1\n3\n5\n"),
    ("t19_macro.jol", (
        "count: 42\n"
        "name: jolt\n"
        "alpha\nbeta\ngamma\n"
        "== section ==\n"
        "alpha\nbeta\ngamma\n"
    )),
    ("t20_str.jol", "3\n0\ntrue\nfalse\ntrue\nfalse\nfalse\n"),
    ("t22_ref.jol", (
        "hi\n3\n3\n3-1-2\n6 2.0\n3,1\n3\n0\n2,1,3\n2 2\n7  |\n"
        "ABcda-a\n5 3 2 3\n3.0\n42 3.5\n"
    )),
    ("t23_each.jol", (
        "批量返回 3 条\n[mock]\n[mock]\n[mock]\n逐个调用完成 3 条\n"
    )),
    ("t21_sc.jol", "title = [mock]\nok\nsentiment = positive\nn = 0\n"),
    ("t28_dict.jol", (
        "3\n2\nfalse\ntrue\na|b\na|b\n1-2\nAB ab\nhi!\na-a\n7  |\n42\n5\n"
        "3 2 3\n3.0\n6 1\n1,2,3\n2,1,3\n3 0\n3,1\n"
    )),
    ("t34_object.jol", (
        "形状: [mock]\n颜色: [mock]\n有文字: false\n中心: (0, 0)\n"
    )),
    ("t38_fresh.jol", "[mock]" + chr(10) + "[mock]" + chr(10)),
    ("t37_alias.jol", "词：\n情感：positive\n"),
    ("t41_minmax.jol", """1
3
2
5
2.0
0.0
"""),
    ("t43_trajectory.jol", """{"x": 120, "y": 72, "t": 0},
{"x": 119, "y": 73, "t": 1},
{"x": 120, "y": 74, "t": 2},
{"x": 118, "y": 75, "t": 3},
{"x": 119, "y": 76, "t": 4},
{"x": 120, "y": 77, "t": 5},
{"x": 118, "y": 78, "t": 6},
{"x": 119, "y": 79, "t": 7},
{"x": 120, "y": 80, "t": 8},
{"x": 118, "y": 81, "t": 9},
{"x": 119, "y": 82, "t": 10},
{"x": 110, "y": 84, "t": 11},
{"x": 120, "y": 88, "t": 12},
{"x": 130, "y": 80, "t": 13},
{"x": 140, "y": 84, "t": 14},
{"x": 130, "y": 88, "t": 15},
{"x": 120, "y": 80, "t": 16},
{"x": 110, "y": 84, "t": 17},
{"x": 100, "y": 88, "t": 18},
{"x": 110, "y": 80, "t": 19},
{"x": 120, "y": 84, "t": 20},
{"x": 130, "y": 88, "t": 21},
{"x": 140, "y": 80, "t": 22},
{"x": 130, "y": 84, "t": 23},
{"x": 120, "y": 88, "t": 24},
{"x": 110, "y": 80, "t": 25},
{"x": 100, "y": 84, "t": 26},
{"x": 110, "y": 88, "t": 27},
{"x": 120, "y": 80, "t": 28},
{"x": 130, "y": 84, "t": 29},
{"x": 140, "y": 88, "t": 30},
{"x": 120, "y": 82, "t": 31},
共 32 个点
首点 t=0 末点 t=31
"""),
    ("t42_pad.jol", """[ab   ]
[abcd]
[   ]
[x]
[abc]
[ab]
1  |
2  |
3  |
hi  !
10   x  |
20   x  |
30   x  |
"""),
    ("t40_math2.jol", """-7
9
1.33333333333333
1
3
7
-9
-4
4
4
-1.25
4.75
1.5
2.5
2.25
3.5
1.5
0.0
-2.33333333333333
12
"""),
    ("t39_math.jol", (
        "3\n-4\n4\n-3\n3\n-3\n2\n-2\n"
        "7\n7\n7\n"
        "-2.7\n-3\n-3\n"
        "2.5\n2.5\n7\n2\n"
        "1\n1\n2\n2\n"
    )),
    ("t11_map.jol", (
        "3\n"
        "1 3\n"
        "true false\n"
        "{10: 1, 20: 2, \"x\": 3}\n"
        "10\n20\nx\n"
        "2\n"
    )),
    ("t12_bit.jol", "8 14 6\n1024\n128\n\u5076\u6570\ntrue\n1\n"),
    ("examples/algo/bottles.jol", "3\n0\n", "5\n1 2 4 3 5\n2\n4\n7\n"),
    ("examples/algo/fizzbuzz.jol", (
        "1\n2\nFizz\n4\nBuzz\nFizz\n7\n8\nFizz\nBuzz\n11\nFizz\n13\n14\nFizzBuzz\n"
    )),
    ("examples/algo/primes.jol", "2 3 5 7 11 13 17 19 23 29\n"),
    ("examples/algo/fib.jol", "0 1 1 2 3 5 8 13 21 34 55 89 144 233 377\n"),
    ("t44_ptr.jol", (
        "read 20\n"
        "write 99\n"
        "aug 100\n"
        "map 5\n"
        "mapw 7\n"
        "macro 0\n"
        "str <\u6307\u9488>\n"
        "var 9\n"
        "refs 0,0,0\n"
        "safe 0\n"
        "def 11\n"
        "def 3\n"
    )),
    ("t45_ptr.jol", (
        "p=5\n"
        "n=9\n"
        "inc=10\n"
        "f=2.75\n"
        "s=b\n"
        "bump=20\n"
    )),
    ("examples/algo/binary_search.jol", (
        "\u5df2\u6392\u5e8f\uff1a 3, 7, 11, 19, 42, 56, 88\n"
        "\u67e5 19\uff1a \u4f4d\u7f6e 4\n"
        "\u67e5 50\uff1a \u4f4d\u7f6e 0\n"
    )),
]


def run_one(name, expected, stdin_text=None):
    path = os.path.join(HERE, name)
    if not os.path.exists(path):
        path = os.path.join(ROOT, name)
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["JOLT_MOCK"] = "1"          # 测试一律离线，结果可断言
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", JOLT, path],
        capture_output=True,
        cwd=ROOT,
        env=env,
        input=(stdin_text or "").encode("utf-8"),
    )
    out = proc.stdout.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
    err = proc.stderr.decode("utf-8", "replace")

    if proc.returncode != 0:
        print(f"FAIL {name}: exit {proc.returncode}")
        if err.strip():
            print("     stderr: " + err.strip().splitlines()[0])
        return False

    if out == expected:
        print(f"PASS {name}")
        return True

    print(f"FAIL {name}: output mismatch")
    exp = expected.splitlines()
    got = out.splitlines()
    for i in range(max(len(exp), len(got))):
        e = exp[i] if i < len(exp) else "<none>"
        g = got[i] if i < len(got) else "<none>"
        if e != g:
            print(f"     line {i+1}: expected {e.encode('unicode_escape').decode()}")
            print(f"              actual   {g.encode('unicode_escape').decode()}")
    return False


def _strip_noise(text):
    """把 // 注释和 "..." 字符串换成等长空格，位置不变，只为找标识符"""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(" " * (min(j + 1, n) - i))
            i = min(j + 1, n)
        else:
            out.append(c)
            i += 1
    return "".join(out)


def non_ascii_identifiers():
    """返回 [(文件名, [中文标识符...]), ...]；只扫 tests/*.jol"""
    found = []
    for name in [c[0] for c in CASES]:
        path = os.path.join(HERE, name)
        if not os.path.exists(path):
            continue
        clean = _strip_noise(open(path, encoding="utf-8-sig").read())
        words = sorted({w for w in re.findall(r"[^\W\d]\w*", clean, re.UNICODE)
                        if any(ord(ch) > 127 for ch in w)})
        if words:
            found.append((name, words))
    return found


def main():
    filt = sys.argv[1] if len(sys.argv) > 1 else ""
    cases = [c for c in CASES if filt in c[0]]
    if not cases:
        print(f"no case matches {filt!r}")
        return 2

    passed = 0
    for case in cases:
        name, expected = case[0], case[1]
        stdin_text = case[2] if len(case) > 2 else None
        if run_one(name, expected, stdin_text):
            passed += 1

    print(f"\n{passed}/{len(cases)} passed")

    # 文档不许落后于代码：内建函数表是从 jolt.py 导出的，对不上就是忘了重新生成
    # 只跑单个用例时跳过，免得调试时被文档检查岔开
    if not filt:
        doc = subprocess.run(
            [sys.executable, "-X", "utf8",
             os.path.join(ROOT, "tools", "gen_builtins.py"), "--check"],
            capture_output=True, cwd=ROOT)
        if doc.returncode != 0:
            err = doc.stderr.decode("utf-8", "replace").strip().splitlines()
            print("FAIL 文档: 内建函数表和 jolt.py 对不上，跑 python tools\\gen_builtins.py 重新生成")
            if err:
                print("     " + err[0])
            return 1
        print("文档：内建函数表最新")

        # 标识符风格：测试用例只用 ASCII，示例可以保留中文。
        # 理由：示例是给人读的，中文名更好懂；测试是机器跑的，ASCII 名省得
        # 跨编辑器/跨工具链出岔子。这条以前只是交接单里的偏好，没人执行，
        # 结果 4 个用例混着中文名——现在让它变成会红的检查。
        bad = non_ascii_identifiers()
        if bad:
            print(f"FAIL 标识符: {len(bad)} 个测试用例用了中文标识符")
            for name, words in bad[:5]:
                print(f"     {name}: {' '.join(words)}")
            print("     改成 ASCII（示例不受限）")
            return 1
        print("标识符：测试用例全 ASCII")

    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
