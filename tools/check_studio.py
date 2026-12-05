#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Studio 编辑逻辑的回归检查（不开窗口）。

两件事：
  1. 纯函数逐个断言：缩进 / 反缩进 / Enter 自动缩进 / Ctrl+/ 注释切换
  2. 静态核对：Studio 里每个 self.方法() 调用都得是真方法（防手滑打错名字）

输出只用 ASCII，避免控制台编码干扰。用法：
    python tools/check_studio.py
"""

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import jolt_studio as studio  # noqa: E402  （纯函数不需要 tkinter）

FAILED = []


def check(name, got, want):
    if got == want:
        print(f"ok   {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def main():
    # --- 缩进 ---
    check("indent skips blank lines",
          studio.indent_lines(["int a = 1", "", "  x"]),
          ["    int a = 1", "", "      x"])
    check("dedent one level",
          studio.dedent_lines(["    int a = 1", "        y"]),
          ["int a = 1", "    y"])
    check("dedent partial indent",
          studio.dedent_lines(["  x", "y"]), ["x", "y"])
    check("dedent keeps blank lines",
          studio.dedent_lines([""]), [""])

    # --- Enter 自动缩进 ---
    check("brace opens a level", studio.auto_indent_width("if x {"), 4)
    check("follows current indent",
          studio.auto_indent_width("        put - 1 to screen"), 8)
    check("closing brace dedents", studio.auto_indent_width("        }"), 4)
    check("closing brace at column 0", studio.auto_indent_width("}"), 0)
    check("comment does not open a level",
          studio.auto_indent_width("    // {"), 4)

    # --- Ctrl+/ ---
    check("comment adds //", studio.toggle_comment_lines(["x"]), ["// x"])
    check("comment removes //", studio.toggle_comment_lines(["// x"]), ["x"])
    check("comment twice is identity",
          studio.toggle_comment_lines(studio.toggle_comment_lines(["  x"])), ["  x"])
    check("partly commented block gets commented",
          studio.toggle_comment_lines(["// a", "b"]), ["// // a", "// b"])

    # --- 静态核对：self 调用的方法都真实存在 ---
    path = os.path.join(ROOT, "jolt_studio.py")
    with open(path, encoding="utf-8-sig") as fh:
        tree = ast.parse(fh.read(), path)
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "Studio")
    methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    missing = set()
    for fn in cls.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        for node in ast.walk(fn):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "self"
                    and node.func.attr not in methods):
                missing.add(f"{fn.name}.{node.func.attr}")
    check("every self.method() call exists", sorted(missing), [])

    # 新增的编辑动作确实挂着
    for name in ("toggle_comment", "indent_selection", "duplicate_line",
                 "delete_line", "goto_line", "find_next", "redo", "zoom",
                 "shortcuts"):
        check(f"action {name} exists", name in methods, True)

    print(f"\n{'PASS' if not FAILED else 'FAIL'}: {len(FAILED)} failed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
