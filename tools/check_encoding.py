#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""反汇编 joltcc 生成的机器码，断言关键指令的**编码方向**。

为什么需要：机器码写错不会报错，只会算错。`cmp rax, [rbp-x]` 的 opcode 是 `3B`，
写成 `39` 就变成 `cmp [rbp-x], rax`——循环一次都不进，症状是 `min([3,1,2])` 返回 3、
`avg([1,2,3])` 返回 0.333，**不崩、不报错、只给错值**。`--dump` 靠人眼数十六进制，
这个直接把字节交给 capstone 看反汇编。

没装 capstone 就跳过（CI 里 `pip install capstone` 才真正跑）。

用法:
    python tools/check_encoding.py
    python tools/check_encoding.py --list     # 顺便打印整段反汇编
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

try:
    from capstone import Cs, CS_ARCH_X86, CS_MODE_64
except ImportError:
    print("跳过：没装 capstone（python -m pip install capstone）")
    sys.exit(0)

import jolt        # noqa: E402
import joltcc      # noqa: E402

# 这段程序要覆盖到：列表里比大小（cmp 内存）、两参数比大小（cmp 寄存器）、
# 浮点比大小（comisd）、整数求平均（cvtsi2sd + divsd）、浮点求平均（addsd）、
# 取整（cvttsd2si）、补空格（走 malloc/memcpy/memset）
SRC = """
list[int] a = [3, 1, 2]
put - str(min(a)) to screen
put - str(max(3, 2)) to screen
list[float] f = [1.5, 2.5]
put - str(avg(f)) to screen
put - str(avg(a)) to screen
put - str(floor(2.7)) to screen
put - str(pad("ab", 5)) + "!" to screen
"""

MEM_CMP_OK = re.compile(r"^rax, qword ptr \[rbp - 0x[0-9a-f]+\]$")
MEM_CMP_REVERSED = re.compile(r"^qword ptr \[rbp - 0x[0-9a-f]+\], rax$")


def disassemble():
    ast = jolt.Parser(SRC, "check_encoding.jol").program()
    comp = joltcc.Compiler()
    comp.compile(ast)
    code = bytes(comp.e.code)
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    insns = [(i.mnemonic, i.op_str) for i in md.disasm(code, 0)]
    return code, insns


def main(argv):
    code, insns = disassemble()
    if "--list" in argv:
        for n, (m, op) in enumerate(insns):
            print(f"  {n:5d}: {m:<10} {op}")
        print()

    have = set(insns)
    failed = []

    def need(cond, label):
        print(("ok   " if cond else "FAIL ") + label)
        if not cond:
            failed.append(label)

    # 1) 内存寻址的 cmp 方向：一定存在 rax ← [rbp-x]，绝不能出现 [rbp-x] ← rax
    mem_ok = [op for m, op in insns if m == "cmp" and MEM_CMP_OK.match(op)]
    mem_bad = [op for m, op in insns if m == "cmp" and MEM_CMP_REVERSED.match(op)]
    need(bool(mem_ok), f"cmp rax, qword ptr [rbp-x] 存在（{len(mem_ok)} 处）")
    need(not mem_bad, f"没有写反方向的 cmp [rbp-x], rax（{len(mem_bad)} 处）")

    # 2) 两参数比大小
    need(("cmp", "rax, rcx") in have, "两参数 min/max 走 cmp rax, rcx")

    # 3) 浮点比较与转换
    need(("comisd", "xmm0, xmm1") in have, "comisd xmm0, xmm1（浮点比大小）")
    need(("cvtsi2sd", "xmm0, rax") in have, "cvtsi2sd xmm0, rax（整数和转 double）")
    need(("cvtsi2sd", "xmm1, rax") in have, "cvtsi2sd xmm1, rax（n 转 double）")
    need(("divsd", "xmm0, xmm1") in have, "divsd xmm0, xmm1（平均）")
    need(("addsd", "xmm0, xmm1") in have, "addsd xmm0, xmm1（浮点累加）")
    need(("cvttsd2si", "rax, xmm0") in have, "cvttsd2si rax, xmm0（取整）")

    # 4) 位模式搬运
    for op in ("xmm0, rax", "xmm1, rax", "rax, xmm0"):
        need(("movq", op) in have, f"movq {op}（double 位模式搬运）")

    # 5) 整段都能解码：解出来的指令字节数应该接近代码总长
    decoded = sum(i.size for i in Cs(CS_ARCH_X86, CS_MODE_64).disasm(code, 0))
    ratio = decoded / max(1, len(code))
    need(ratio > 0.95, f"字节基本都能解码（{decoded}/{len(code)} = {ratio:.1%}）")

    print(f"\n{'PASS' if not failed else 'FAIL'}: {len(failed)} 项不通过，共 {len(code)} 字节 / {len(insns)} 条指令")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
