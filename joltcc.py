#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jolt 原生编译器（M1：整数子集）

流程：复用 jolt.py 的 lexer/parser 得到 AST → 自造 x86-64 代码生成 →
写入可执行内存 → 直接调用。不经过 gcc，不经过 Python 的 exec。

支持：int 变量、算术 + -- * / % & | ^、比较、and/or/not、
      if/else、for i in a..b、break/continue、put - 整数 to screen。

用法：
    python joltcc.py <file.jol>
    python joltcc.py --dump <file.jol>
"""

import ctypes
import sys

import jolt

# ============================================================
# 机器码发射器
# ============================================================

class Emitter:
    def __init__(self):
        self.code = bytearray()
        self.data = bytearray()
        self.patches = []          # (立即数位置, 种类, 附加信息)

    def b(self, *vals):
        for v in vals:
            self.code.append(v)

    def i32(self, v):
        self.code += int(v).to_bytes(4, "little", signed=True)

    def i64(self, v):
        self.code += int(v & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")

    def pos(self):
        return len(self.code)

    # 序言 / 尾声
    def push_rbp(self):      self.b(0x55)
    def mov_rbp_rsp(self):   self.b(0x48, 0x89, 0xE5)
    def pop_rbp(self):       self.b(0x5D)
    def ret(self):           self.b(0xC3)
    def sub_rsp(self, n):    self.b(0x48, 0x81, 0xEC); self.i32(n)
    def add_rsp(self, n):    self.b(0x48, 0x81, 0xC4); self.i32(n)

    # 立即数
    def mov_rax_imm(self, v): self.b(0x48, 0xB8); self.i64(v)
    def mov_rcx_imm(self, v): self.b(0x48, 0xB9); self.i64(v)
    def mov_r11_imm(self, v): self.b(0x49, 0xBB); self.i64(v)

    # 寄存器搬动
    def mov_rbx_rax(self):   self.b(0x48, 0x89, 0xC3)
    def mov_rdx_rax(self):   self.b(0x48, 0x89, 0xC2)
    def mov_rax_rdx(self):   self.b(0x48, 0x89, 0xD0)
    def xor_eax_eax(self):   self.b(0x31, 0xC0)
    def call_r11(self):      self.b(0x41, 0xFF, 0xD3)

    # 栈槽
    def store_rax(self, disp): self.b(0x48, 0x89, 0x85); self.i32(disp)
    def load_rax(self, disp):  self.b(0x48, 0x8B, 0x85); self.i32(disp)
    def store_rbx(self, disp): self.b(0x48, 0x89, 0x9D); self.i32(disp)
    def load_rbx(self, disp):  self.b(0x48, 0x8B, 0x9D); self.i32(disp)

    # 算术
    def add_rax_rbx(self):   self.b(0x48, 0x01, 0xD8)
    def sub_rax_rbx(self):   self.b(0x48, 0x29, 0xD8)
    def imul_rax_rbx(self):  self.b(0x48, 0x0F, 0xAF, 0xC3)
    def and_rax_rbx(self):   self.b(0x48, 0x21, 0xD8)
    def or_rax_rbx(self):    self.b(0x48, 0x09, 0xD8)
    def xor_rax_rbx(self):   self.b(0x48, 0x31, 0xD8)
    def cqo(self):           self.b(0x48, 0x99)
    def idiv_rbx(self):      self.b(0x48, 0xF7, 0xFB)
    def neg_rax(self):       self.b(0x48, 0xF7, 0xD8)

    # 比较
    def test_rax_rax(self):  self.b(0x48, 0x85, 0xC0)
    def cmp_rax_rbx(self):   self.b(0x48, 0x39, 0xD8)
    def inc_rax(self):       self.b(0x48, 0x83, 0xC0, 0x01)
    def setcc_al(self, cc):
        self.b(0x0F, {"e": 0x94, "ne": 0x95, "l": 0x9C,
                      "g": 0x9F, "le": 0x9E, "ge": 0x9D}[cc], 0xC0)
    def movzx_eax_al(self):  self.b(0x0F, 0xB6, 0xC0)

    # 跳转
    def jmp_ph(self):
        self.b(0xE9)
        p = self.pos()
        self.i32(0)
        return p

    def jcc_ph(self, cc):
        self.b(0x0F, {"e": 0x84, "ne": 0x85, "l": 0x8C,
                      "g": 0x8F, "le": 0x8E, "ge": 0x8D}[cc])
        p = self.pos()
        self.i32(0)
        return p

    def patch_jump(self, at, target):
        self.code[at:at + 4] = int(target - (at + 4)).to_bytes(4, "little", signed=True)

    def add_data(self, raw):
        off = len(self.data)
        self.data += raw
        return off


# ============================================================
# 代码生成
# ============================================================

class CodeGenError(Exception):
    pass


CMP_CC = {"==": "e", "!=": "ne", "<": "l", ">": "g", "<=": "le", ">=": "ge"}


class Compiler:
    def __init__(self):
        self.e = Emitter()
        self.slots = {}
        self.nslots = 0
        self.for_ub = {}          # id(for_stmt) -> 上界槽位
        self.loop_stack = []      # {"conts": [...], "breaks": [...]}
        self.fmt_off = 0

    def new_slot(self):
        self.nslots += 1
        return -8 * self.nslots

    def slot(self, name):
        if name not in self.slots:
            self.slots[name] = self.new_slot()
        return self.slots[name]

    def compile(self, stmts):
        e = self.e
        self.collect(stmts)

        ntemp = 12
        frame = 32 + 8 * (self.nslots + ntemp)
        if frame % 16:
            frame += 16 - frame % 16
        self.frame = frame

        self.fmt_off = e.add_data(b"%lld\n\x00")

        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(frame)

        for s in stmts:
            self.stmt(s)

        e.mov_rax_imm(0)
        e.add_rsp(frame)
        e.pop_rbp()
        e.ret()
        return frame

    def collect(self, stmts):
        for s in stmts:
            k = s[0]
            if k == "decl":
                self.slot(s[2])
            elif k == "assign" or k == "aug":
                self.slot(s[1])
            elif k == "block":
                self.collect(s[1])
            elif k == "if":
                self.collect(s[2])
                if s[3]:
                    self.collect(s[3])
            elif k == "for":
                self.slot(s[1])
                if s[2]:
                    self.slot(s[2])
                self.for_ub[id(s)] = self.new_slot()
                self.collect(s[6])

    def temp(self, d):
        return -8 * (self.nslots + 1 + d)

    # --- 语句 ---
    def stmt(self, s):
        e = self.e
        k = s[0]

        if k == "block":
            for x in s[1]:
                self.stmt(x)
            return

        if k == "decl":
            _, typ, name, expr, line = s
            self.expr(expr)
            e.store_rax(self.slots[name])
            return

        if k == "assign":
            _, name, expr, line = s
            self.expr(expr)
            e.store_rax(self.slots[name])
            return

        if k == "aug":
            _, name, expr, line = s
            e.load_rax(self.slots[name])
            e.store_rax(self.temp(0))
            self.expr(expr)
            e.mov_rbx_rax()
            e.load_rax(self.temp(0))
            e.add_rax_rbx()
            e.store_rax(self.slots[name])
            return

        if k == "put_screen":
            self.expr(s[1])
            e.mov_rdx_rax()
            p = e.pos()
            e.mov_rcx_imm(0)
            e.patches.append((p + 2, "data", self.fmt_off))
            e.xor_eax_eax()
            p2 = e.pos()
            e.mov_r11_imm(0)
            e.patches.append((p2 + 2, "printf", None))
            e.call_r11()
            return

        if k == "if":
            _, cond, body, orelse, line = s
            self.expr(cond)
            e.test_rax_rax()
            jz = e.jcc_ph("e")
            self.stmt(("block", body, line))
            if orelse:
                jmp = e.jmp_ph()
                e.patch_jump(jz, e.pos())
                self.stmt(("block", orelse, line))
                e.patch_jump(jmp, e.pos())
            else:
                e.patch_jump(jz, e.pos())
            return

        if k == "for":
            _, n1, n2, e1, e2, where, body, line = s
            if e2 is not None:
                raise CodeGenError("M1 只支持 for i in a..b 单集合形式")
            a, b = e1[1], e1[2]
            self.expr(a)
            e.store_rax(self.slots[n1])
            self.expr(b)
            ub = self.for_ub[id(s)]
            e.store_rax(ub)

            top = e.pos()
            e.load_rax(self.slots[n1])
            e.load_rbx(ub)
            e.cmp_rax_rbx()
            jend = e.jcc_ph("g")          # i > ub 则结束

            self.loop_stack.append({"conts": [], "breaks": []})
            self.stmt(("block", body, line))
            frame = self.loop_stack.pop()

            cont_pos = e.pos()             # continue 落到这里（自增前）
            for at in frame["conts"]:
                e.patch_jump(at, cont_pos)

            e.load_rax(self.slots[n1])
            e.inc_rax()
            e.store_rax(self.slots[n1])
            j = e.jmp_ph()
            e.patch_jump(j, top)

            end_pos = e.pos()
            e.patch_jump(jend, end_pos)
            for at in frame["breaks"]:
                e.patch_jump(at, end_pos)
            return

        if k == "break":
            if not self.loop_stack:
                raise CodeGenError("break 不在循环内")
            self.loop_stack[-1]["breaks"].append(e.jmp_ph())
            return

        if k == "continue":
            if not self.loop_stack:
                raise CodeGenError("continue 不在循环内")
            self.loop_stack[-1]["conts"].append(e.jmp_ph())
            return

        raise CodeGenError(f"M1 未实现的语句: {k}")

    # --- 表达式 ---
    def expr(self, x, d=0):
        e = self.e
        k = x[0]

        if k == "num":
            e.mov_rax_imm(x[1])
            return

        if k == "bin":
            op = x[1]
            self.expr(x[2], d)
            e.store_rax(self.temp(d))
            self.expr(x[3], d + 1)
            e.mov_rbx_rax()
            e.load_rax(self.temp(d))
            if op == "+":
                e.add_rax_rbx()
            elif op == "-":
                e.sub_rax_rbx()
            elif op == "*":
                e.imul_rax_rbx()
            elif op == "/":
                e.cqo()
                e.idiv_rbx()
            elif op == "%":
                e.cqo()
                e.idiv_rbx()
                e.mov_rax_rdx()
            elif op == "&":
                e.and_rax_rbx()
            elif op == "|":
                e.or_rax_rbx()
            elif op == "^":
                e.xor_rax_rbx()
            else:
                raise CodeGenError(f"M1 不支持运算符 {op}")
            return

        if k == "neg":
            self.expr(x[1], d)
            e.neg_rax()
            return

        if k == "var":
            name = x[1]
            if name not in self.slots:
                raise CodeGenError(f"未声明变量 {name}")
            e.load_rax(self.slots[name])
            return

        if k == "cmp":
            op = x[1]
            self.expr(x[2], d)
            e.store_rax(self.temp(d))
            self.expr(x[3], d + 1)
            e.mov_rbx_rax()
            e.load_rax(self.temp(d))
            e.cmp_rax_rbx()
            e.setcc_al(CMP_CC[op])
            e.movzx_eax_al()
            return

        if k == "not":
            self.expr(x[1], d)
            e.test_rax_rax()
            e.setcc_al("e")
            e.movzx_eax_al()
            return

        if k == "and":
            self.expr(x[1], d)
            e.test_rax_rax()
            j0 = e.jcc_ph("e")
            self.expr(x[2], d)
            e.test_rax_rax()
            j1 = e.jcc_ph("e")
            e.mov_rax_imm(1)
            jend = e.jmp_ph()
            e.patch_jump(j0, e.pos())
            e.patch_jump(j1, e.pos())
            e.mov_rax_imm(0)
            e.patch_jump(jend, e.pos())
            return

        if k == "or":
            self.expr(x[1], d)
            e.test_rax_rax()
            j0 = e.jcc_ph("ne")
            self.expr(x[2], d)
            e.test_rax_rax()
            j1 = e.jcc_ph("ne")
            e.mov_rax_imm(0)
            jend = e.jmp_ph()
            e.patch_jump(j0, e.pos())
            e.patch_jump(j1, e.pos())
            e.mov_rax_imm(1)
            e.patch_jump(jend, e.pos())
            return

        raise CodeGenError(f"M1 未实现的表达式: {k}")


# ============================================================
# 执行
# ============================================================

KERNEL32 = ctypes.WinDLL("kernel32")
KERNEL32.VirtualAlloc.restype = ctypes.c_void_p
KERNEL32.VirtualAlloc.argtypes = [
    ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32,
]
MEM_COMMIT_RESERVE = 0x3000
PAGE_EXECUTE_READWRITE = 0x40

MSVCRT = ctypes.CDLL("msvcrt")
PRINTF = ctypes.cast(MSVCRT.printf, ctypes.c_void_p).value


def compile_and_run(path, dump=False):
    with open(path, "r", encoding="utf-8-sig") as fh:
        src = fh.read()

    ast = jolt.Parser(src).program()
    cg = Compiler()
    cg.compile(ast)

    code = bytearray(cg.e.code)
    data = bytes(cg.e.data)
    code_len = len(code)

    if dump:
        head = " ".join(f"{b:02x}" for b in code[:96])
        print(f"code {code_len} bytes  frame {cg.frame}")
        print("  " + head + (" ..." if code_len > 96 else ""))

    # 先分配，知道基址后再回填立即数
    total = code_len + len(data)
    buf = KERNEL32.VirtualAlloc(None, total, MEM_COMMIT_RESERVE, PAGE_EXECUTE_READWRITE)
    if not buf:
        raise OSError("VirtualAlloc 失败")

    for at, kind, arg in cg.e.patches:
        value = (buf + code_len + arg) if kind == "data" else PRINTF
        code[at:at + 8] = int(value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")

    ctypes.memmove(buf, bytes(code), code_len)
    if data:
        ctypes.memmove(buf + code_len, data, len(data))

    fn = ctypes.CFUNCTYPE(ctypes.c_int64)(buf)
    return fn()


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    dump = "--dump" in argv
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    try:
        return compile_and_run(args[0], dump)
    except CodeGenError as ex:
        print(f"joltcc: {ex}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
