#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证 jolt_ai 的解析与省钱策略（不需要联网）"""
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jolt_ai

ENUM = ("enum", ["positive", "negative", "neutral"])

CASES = [
    # (类型, 模型原文, 期望值, 说明)
    ("bool", "1", True, "裸 1"),
    ("bool", "0", False, "裸 0"),
    ("bool", "true", True, "老格式兼容"),
    ("bool", "```\n1\n```", True, "带围栏"),
    ("int", "42", 42, "裸整数"),
    ("int", "-7\n", -7, "带换行"),
    ("int", "答案是 42", 42, "多余文字里抠数字"),
    ("float", "3.5", 3.5, "裸小数"),
    ("float", "2", 2.0, "整数当浮点"),
    ("string", "  你好  ", "你好", "去空白"),
    ("string", "```\n翻译结果\n```", "翻译结果", "去围栏"),
    (ENUM, "2", "negative", "编号 2"),
    (ENUM, "3\n", "neutral", "编号带换行"),
    (ENUM, "neutral", "neutral", "直接回了取值"),
    (("list", "string"), '["a", "b"]', ["a", "b"], "JSON 数组"),
    (("list", "int"), "```\n[1, 2, 3]\n```", [1, 2, 3], "带围栏数组"),
]

BAD = [
    ("bool", "maybe", "布尔收到非 0/1"),
    (ENUM, "9", "编号越界"),
    (ENUM, "不知道", "编号和取值都不对"),
    ("int", "很多", "整数收到文字"),
]


def main():
    ok = 0
    for typ, raw, want, why in CASES:
        try:
            got = jolt_ai.parse_reply(raw, typ)
        except Exception as ex:
            print(f"FAIL {why}: 抛异常 {ex}")
            continue
        if got == want:
            ok += 1
            print(f"ok   {why:<14} {raw!r:>16} -> {got!r}")
        else:
            print(f"FAIL {why}: 期望 {want!r}，得到 {got!r}")

    bad_ok = 0
    for typ, raw, why in BAD:
        try:
            got = jolt_ai.parse_reply(raw, typ)
            print(f"FAIL {why}: 本该报错，却返回 {got!r}")
        except Exception:
            bad_ok += 1
            print(f"ok   {why:<14} {raw!r:>16} -> 正确拒绝")

    print(f"\n{ok}/{len(CASES)} 解析正确，{bad_ok}/{len(BAD)} 非法输入被拒")
    return 0 if (ok == len(CASES) and bad_ok == len(BAD)) else 1


if __name__ == "__main__":
    sys.exit(main())
