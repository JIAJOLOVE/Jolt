#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jolt 原生编译器

流程：复用 jolt.py 的 lexer/parser 得到 AST → 自造 x86-64 代码生成 →
写入可执行内存 → 直接调用。不经过 gcc，不经过 Python 的 exec。

运行时只借 Windows 自带的 msvcrt（malloc/strlen/strcpy/sprintf/strtoll），
不引入任何外部编译器。

当前覆盖（M2.1）：
    int / string / bool 变量与赋值
    + -- * / % & | ^        （string 的 + 是拼接）
    比较、and/or/not         （string 比较用 strcmp）
    if/else、for i in a..b、break/continue
    put - 值 to screen       （int 走 %lld，string 走 %s）
    num(s) / str(v) / len(s)
    abs / sqrt / round / floor / ceil（浮点在 xmm 里算，返回整数）

用法：
    python joltcc.py <file.jol>
    python joltcc.py --dump <file.jol>
"""

import ctypes
import fnmatch
import os
import struct
import sys

import jolt

FIELD_OFF = {"path": 0, "name": 8, "ext": 16, "size": 24, "text": 32, "idx": 40}

# double 的位模式：0.5 与符号位（round 对负数要靠它翻符号）
HALF_BITS = 0x3FE0000000000000
SIGN_BIT = 0x8000000000000000

# ============================================================
# 机器码发射器
# ============================================================

class Emitter:
    def __init__(self):
        self.code = bytearray()
        self.data = bytearray()
        self.patches = []          # (代码位置, 种类, 附加信息)
        self.data_patches = []     # (数据位置, 目标数据偏移)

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

    def mov_rax_imm_patch(self, kind, arg):
        self.b(0x48, 0xB8)
        p = self.pos()
        self.i64(0)
        self.patches.append((p, kind, arg))

    # 寄存器搬动
    def mov_rbx_rax(self):   self.b(0x48, 0x89, 0xC3)
    def mov_rdx_rax(self):   self.b(0x48, 0x89, 0xC2)
    def mov_rax_rdx(self):   self.b(0x48, 0x89, 0xD0)
    def mov_rcx_rax(self):   self.b(0x48, 0x89, 0xC1)
    def mov_rcx_rbx(self):   self.b(0x48, 0x89, 0xD9)
    def mov_rdx_rbx(self):   self.b(0x48, 0x89, 0xDA)
    def mov_rax_rbx(self):   self.b(0x48, 0x89, 0xD8)
    def xor_eax_eax(self):   self.b(0x31, 0xC0)
    def call_r11(self):      self.b(0x41, 0xFF, 0xD3)

    # r8 / r9
    def mov_r8_rax(self):    self.b(0x49, 0x89, 0xC0)
    def mov_r9_rax(self):    self.b(0x49, 0x89, 0xC1)

    # 以 rbx 为基址的 disp8 访问
    def st_rax_rbx(self, off): self.b(0x48, 0x89, 0x43, off)
    def st_rcx_rbx(self, off): self.b(0x48, 0x89, 0x4B, off)
    def st_rdx_rbx(self, off): self.b(0x48, 0x89, 0x53, off)
    def ld_rax_rbx(self, off): self.b(0x48, 0x8B, 0x43, off)
    def ld_rcx_rbx(self, off): self.b(0x48, 0x8B, 0x4B, off)
    def ld_rdx_rbx(self, off): self.b(0x48, 0x8B, 0x53, off)

    def cmp_rcx_rdx(self):   self.b(0x48, 0x39, 0xD1)
    def shl_rax_1(self):     self.b(0x48, 0xD1, 0xE0)
    def shl_rdx_3(self):     self.b(0x48, 0xC1, 0xE2, 0x03)
    def inc_qword_rbx(self): self.b(0x48, 0xFF, 0x03)

    # 以 rcx 为基址、rdx 为下标（*8）
    def ld_rax_rcx_rdx8(self): self.b(0x48, 0x8B, 0x04, 0xD1)
    def st_rax_rcx_rdx8(self): self.b(0x48, 0x89, 0x04, 0xD1)

    # 杂项
    def mov_rax_rcx(self):    self.b(0x48, 0x89, 0xC8)

    # 双精度（值按位塞在 rax 里，用时搬到 xmm）
    def movq_xmm0_rax(self):  self.b(0x66, 0x48, 0x0F, 0x6E, 0xC0)
    def movq_xmm1_rax(self):  self.b(0x66, 0x48, 0x0F, 0x6E, 0xC8)
    def movsd_xmm1_xmm0(self): self.b(0xF2, 0x0F, 0x10, 0xC8)   # movsd xmm1, xmm0
    def movq_rax_xmm0(self):  self.b(0x66, 0x48, 0x0F, 0x7E, 0xC0)
    def cvtsi2sd_xmm0(self):  self.b(0xF2, 0x48, 0x0F, 0x2A, 0xC0)
    def cvtsi2sd_xmm1(self):  self.b(0xF2, 0x48, 0x0F, 0x2A, 0xC8)
    def cvttsd2si_rax(self):  self.b(0xF2, 0x48, 0x0F, 0x2C, 0xC0)
    def comisd_xmm0_xmm1(self): self.b(0x66, 0x0F, 0x2F, 0xC1)

    def fop(self, op):
        code = {"+": 0x58, "-": 0x5C, "--": 0x5C, "*": 0x59, "/": 0x5E}[op]
        self.b(0xF2, 0x0F, code, 0xC1)         # addsd/subsd/mulsd/divsd xmm0, xmm1    def mov_rdx_rax(self):    self.b(0x48, 0x89, 0xC2)
    def cmp_rax_imm8(self, v): self.b(0x48, 0x83, 0xF8, v & 0xFF)
    def cmp_rax_mem(self, disp): self.b(0x48, 0x3B, 0x85); self.i32(disp)  # cmp rax, [rbp+disp]
    def shl_rax_3(self):      self.b(0x48, 0xC1, 0xE0, 0x03)
    def mov_r8_imm(self, v):  self.b(0x49, 0xB8); self.i64(v)
    def mov_r9_imm(self, v):  self.b(0x49, 0xB9); self.i64(v)
    def mov_r9_imm_patch(self, kind, arg):
        self.b(0x49, 0xB9)
        p = self.pos()
        self.i64(0)
        self.patches.append((p, kind, arg))

    # 栈槽
    def store_rax(self, disp): self.b(0x48, 0x89, 0x85); self.i32(disp)
    def load_rax(self, disp):  self.b(0x48, 0x8B, 0x85); self.i32(disp)
    def store_rbx(self, disp): self.b(0x48, 0x89, 0x9D); self.i32(disp)
    def load_rbx(self, disp):  self.b(0x48, 0x8B, 0x9D); self.i32(disp)
    def load_rcx(self, disp):  self.b(0x48, 0x8B, 0x8D); self.i32(disp)
    def load_rdx(self, disp):  self.b(0x48, 0x8B, 0x95); self.i32(disp)
    def load_r8(self, disp):   self.b(0x4C, 0x8B, 0x85); self.i32(disp)
    def load_r9(self, disp):   self.b(0x4C, 0x8B, 0x8D); self.i32(disp)

    # 指针：取栈槽地址 / 间接读写
    def lea_rax(self, disp):   self.b(0x48, 0x8D, 0x85); self.i32(disp)   # lea rax, [rbp+disp]
    def ld_rax_ptr(self):      self.b(0x48, 0x8B, 0x00)                   # mov rax, [rax]
    def st_ptr_rbx(self):      self.b(0x48, 0x89, 0x03)                   # mov [rbx], rax

    # 算术
    def add_rax_rbx(self):   self.b(0x48, 0x01, 0xD8)
    def sub_rax_rbx(self):   self.b(0x48, 0x29, 0xD8)
    def imul_rax_rbx(self):  self.b(0x48, 0x0F, 0xAF, 0xC3)
    def and_rax_rbx(self):   self.b(0x48, 0x21, 0xD8)
    def or_rax_rbx(self):    self.b(0x48, 0x09, 0xD8)
    def xor_rax_rbx(self):   self.b(0x48, 0x31, 0xD8)
    def xor_rax_rcx(self):   self.b(0x48, 0x31, 0xC8)
    def clear_sign_rax(self):
        """清掉 rax 的最高位：浮点取绝对值用（and rax, 0x7FFF...）"""
        self.mov_rcx_imm(0x7FFFFFFFFFFFFFFF)
        self.b(0x48, 0x21, 0xC8)
    def cqo(self):           self.b(0x48, 0x99)
    def idiv_rbx(self):      self.b(0x48, 0xF7, 0xFB)
    def neg_rax(self):       self.b(0x48, 0xF7, 0xD8)
    def add_rax_imm8(self, v): self.b(0x48, 0x83, 0xC0, v & 0xFF)

    # 比较
    def test_rax_rax(self):  self.b(0x48, 0x85, 0xC0)
    def cmp_rax_rbx(self):   self.b(0x48, 0x39, 0xD8)
    def cmp_rax_rcx(self):   self.b(0x48, 0x39, 0xC8)
    def inc_rax(self):       self.b(0x48, 0x83, 0xC0, 0x01)
    def dec_rax(self):       self.b(0x48, 0x83, 0xE8, 0x01)
    def setcc_al(self, cc):
        self.b(0x0F, {"e": 0x94, "ne": 0x95, "l": 0x9C,
                      "g": 0x9F, "le": 0x9E, "ge": 0x9D,
                      "b": 0x92, "a": 0x97, "be": 0x96, "ae": 0x93}[cc], 0xC0)
    def movzx_eax_al(self):  self.b(0x0F, 0xB6, 0xC0)

    # 跳转
    def jmp_ph(self):
        self.b(0xE9)
        p = self.pos()
        self.i32(0)
        return p

    def jcc_ph(self, cc):
        self.b(0x0F, {"e": 0x84, "ne": 0x85, "l": 0x8C,
                      "g": 0x8F, "le": 0x8E, "ge": 0x8D,
                      "b": 0x82, "a": 0x87, "be": 0x86, "ae": 0x83,
                      "s": 0x88}[cc])
        p = self.pos()
        self.i32(0)
        return p

    def patch_jump(self, at, target):
        self.code[at:at + 4] = int(target - (at + 4)).to_bytes(4, "little", signed=True)

    # 数据
    def add_data(self, raw):
        off = len(self.data)
        self.data += raw
        return off

    def add_qword(self, value):
        off = len(self.data)
        self.data += int(value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")
        return off

    def add_qword_ref(self, target_off):
        """占位 8 字节，运行时填写成指向 target_off 的绝对地址"""
        off = len(self.data)
        self.data += b"\x00" * 8
        self.data_patches.append((off, target_off))
        return off

    def data_cstr(self, text):
        return self.add_data(text.encode("utf-8") + b"\x00")


# ============================================================
# 运行时函数表（全部来自 Windows 自带的 msvcrt）
# ============================================================

APP_SIDE = {
    # 应用侧内建：碰 AI、文件、图片、网页、键鼠
    "nl", "tab", "esc", "tag", "tagc", "args", "opt", "has_arg",
    "repaint", "strip_fence", "syntax_ok", "look", "shoot", "draw", "act",
    "input", "input_all",
}


def guide_unsupported(what):
    """把「未实现」变成「该用哪个后端」"""
    name = str(what)
    if name == "beacon":
        return (
            "信标 属于应用侧能力（要落盘文件、记录检查点），编译器不做这类事。\n"
            "  请用解释器运行：jolt 你的脚本.jol\n"
            "  （编译器只管算法：数字、循环、列表、字符串、排序）")
    if name in APP_SIDE:
        return (
            f"{name} 属于应用侧能力，编译器不做这类事。\n"
            f"  请用解释器运行：jolt 你的脚本.jol\n"
            f"  （编译器只管算法：数字、循环、列表、字符串、排序）")
    return f"编译器还没实现 {name}，这个脚本请先用 jolt 运行"


class CodeGenError(Exception):
    pass


CMP_CC = {"==": "e", "!=": "ne", "<": "l", ">": "g", "<=": "le", ">=": "ge"}


class Compiler:
    def __init__(self):
        self.e = Emitter()
        self.script_dir = "."
        self.slots = {}
        self.vartypes = {}
        self.nslots = 0
        self.sc_sites = []          # 每个 sc 调用点：描述符、类型、素材个数
        self.for_ub = {}
        self.loop_stack = []
        self.fmt_int = 0
        self.fmt_str = 0
        self.fmt_lld = 0
        self.cstr_true = 0
        self.cstr_false = 0
        self.frame = 0
        self.cmp_ref = [0]        # qsort 比较函数
        self.splitws_ref = [0]    # split_ws 运行时函数
        self.inputall_ref = [0]   # input_all 运行时函数
        self.mapset_ref = [0]     # map 写入
        self.maphas_ref = [0]     # map 查存在
        self.mapget_ref = [0]     # map 取值
        self.readfile_ref = [0]   # 读文件
        self.writefile_ref = [0]  # 写文件
        self.count_ref = [0]
        self.starts_ref = [0]
        self.ends_ref = [0]
        self.trim_ref = [0]
        self.pad_ref = [0]
        self.upper_ref = [0]
        self.lower_ref = [0]
        self.replace_ref = [0]
        self.join_int_ref = [0]
        self.join_str_ref = [0]
        self.split_ref = [0]
        self.sum_ref = [0]
        self.min_ref = [0]        # min(list[int])
        self.min_float_ref = [0]  # min(list[float])
        self.max_ref = [0]
        self.max_float_ref = [0]
        self.avg_int_ref = [0]
        self.avg_float_ref = [0]
        self.dtoa_ref = [0]
        self.fmt_g = 0
        self.suffix_dot0 = 0
        self.mode_rb = 0
        self.mode_wb = 0
        self.mode_ab = 0
        self.empty_str = 0

    # --- 槽位 ---
    def new_slot(self):
        self.nslots += 1
        return -8 * self.nslots

    def slot(self, name):
        if name not in self.slots:
            self.slots[name] = self.new_slot()
        return self.slots[name]

    def temp(self, d):
        return -8 * (self.nslots + 1 + d)

    # --- 顶层 ---
    def compile(self, stmts):
        e = self.e
        self.collect(stmts)

        ntemp = 24
        frame = 32 + 8 * (self.nslots + ntemp)
        if frame % 16:
            frame += 16 - frame % 16
        self.frame = frame

        self.fmt_int = e.data_cstr("%lld\n")
        self.err_oob = e.data_cstr("jolt: E0304 index out of range\n")
        self.err_min_empty = e.data_cstr("jolt: E0301 min of empty list\n")
        self.err_max_empty = e.data_cstr("jolt: E0301 max of empty list\n")
        self.fmt_str = e.data_cstr("%s\n")
        self.fmt_lld = e.data_cstr("%lld")
        self.fmt_g = e.data_cstr("%.15g")
        self.suffix_dot0 = e.data_cstr(".0")
        self.cstr_true = e.data_cstr("true")
        self.cstr_false = e.data_cstr("false")
        self.mode_rb = e.data_cstr("rb")
        self.mode_wb = e.data_cstr("wb")
        self.mode_ab = e.data_cstr("ab")
        self.empty_str = e.data_cstr("")

        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(frame)

        for s in stmts:
            self.stmt(s)

        e.mov_rax_imm(0)
        e.add_rsp(frame)
        e.pop_rbp()
        e.ret()

        # 尾随一个 qsort 用的比较函数： (a>b)-(a<b)
        # 只用 caller-saved 寄存器，绝不动 rbx（qsort 要求它是 callee-saved）
        self.cmp_ref[0] = e.pos()
        e.b(0x48, 0x8B, 0x01)          # mov rax, [rcx]
        e.b(0x4C, 0x8B, 0x02)          # mov r8, [rdx]
        e.b(0x4C, 0x39, 0xC0)          # cmp rax, r8
        e.b(0x0F, 0x9F, 0xC1)          # setg cl
        e.b(0x0F, 0x9C, 0xC2)          # setl dl
        e.b(0x0F, 0xB6, 0xC1)          # movzx eax, cl
        e.b(0x0F, 0xB6, 0xD2)          # movzx edx, dl
        e.b(0x29, 0xD0)                # sub eax, edx
        e.ret()

        self.emit_split_ws(e)
        self.emit_input_all(e)
        self.emit_map_set(e)
        self.emit_map_has(e)
        self.emit_map_get(e)
        self.emit_read_file(e)
        self.emit_write_file(e)
        self.emit_count(e)
        self.emit_startswith(e)
        self.emit_endswith(e)
        self.emit_trim(e)
        self.emit_pad(e)
        self.emit_case(e, True)
        self.emit_case(e, False)
        self.emit_replace(e)
        self.emit_join(e, True)
        self.emit_join(e, False)
        self.emit_split(e)
        self.emit_sum(e)
        self.emit_minmax(e, "min", "int")
        self.emit_minmax(e, "min", "float")
        self.emit_minmax(e, "max", "int")
        self.emit_minmax(e, "max", "float")
        self.emit_avg(e, "int")
        self.emit_avg(e, "float")
        self.emit_dtoa(e)
        return frame

    # --- replace(s, old, new) -> char* ---
    def emit_replace(self, e):
        self.replace_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        def st(off):
            e.b(0x48, 0x89, 0x85); e.i32(off)

        # -8 s -16 old -24 new -32 cnt -40 lold -48 lnew
        # -56 len -64 buf -72 pos -80 p -88 q -96 seg
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(160)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)
        e.b(0x48, 0x89, 0x95); e.i32(-16)
        e.b(0x4C, 0x89, 0x85); e.i32(-24)

        e.load_rcx(-16)
        callf("strlen")
        st(-40)                                   # lold
        e.load_rcx(-24)
        callf("strlen")
        st(-48)                                   # lnew
        e.load_rcx(-8)
        callf("strlen")
        st(-56)                                   # len

        e.load_rax(-40)
        e.b(0x48, 0x85, 0xC0)                     # test rax, rax
        j_norepl = e.jcc_ph("e")                  # old 为空 -> 直接复制

        e.mov_rax_imm(0)
        st(-32)                                   # cnt = 0
        e.load_rax(-8)
        st(-80)                                   # p = s
        CNT = e.pos()
        e.load_rcx(-80)
        e.load_rdx(-16)
        callf("strstr")
        e.b(0x48, 0x85, 0xC0)
        j_cnt_end = e.jcc_ph("e")
        e.b(0x48, 0xFF, 0x85); e.i32(-32)         # cnt++
        e.add_rax_imm8(1)
        st(-80)
        j = e.jmp_ph(); e.patch_jump(j, CNT)
        CNT_END = e.pos()
        e.patch_jump(j_cnt_end, CNT_END)

        # new_len = len + cnt*(lnew-lold)
        e.load_rax(-48)
        e.load_rcx(-40)
        e.b(0x48, 0x29, 0xC8)                     # rax = lnew - lold
        e.load_rcx(-32)
        e.b(0x48, 0x0F, 0xAF, 0xC1)               # imul rax, rcx
        e.b(0x48, 0x03, 0x85); e.i32(-56)         # + len
        e.add_rax_imm8(1)
        e.mov_rcx_rax()
        callf("malloc")
        st(-64)                                   # buf
        e.mov_rax_imm(0)
        st(-72)                                   # pos
        e.load_rax(-8)
        st(-80)                                   # p = s

        COPY = e.pos()
        e.load_rcx(-80)
        e.load_rdx(-16)
        callf("strstr")
        e.b(0x48, 0x85, 0xC0)
        j_copy_end = e.jcc_ph("e")
        st(-88)                                   # q
        # seg = q - p
        e.load_rax(-88)
        e.b(0x48, 0x2B, 0x85); e.i32(-80)
        st(-96)
        # memcpy(buf+pos, p, seg)
        e.load_rax(-64)
        e.b(0x48, 0x03, 0x85); e.i32(-72)
        e.mov_rcx_rax()
        e.load_rdx(-80)
        e.load_r8(-96)
        callf("memcpy")
        e.load_rax(-96)
        e.b(0x48, 0x01, 0x85); e.i32(-72)         # pos += seg
        # memcpy(buf+pos, new, lnew)
        e.load_rax(-64)
        e.b(0x48, 0x03, 0x85); e.i32(-72)
        e.mov_rcx_rax()
        e.load_rdx(-24)
        e.load_r8(-48)
        callf("memcpy")
        e.load_rax(-48)
        e.b(0x48, 0x01, 0x85); e.i32(-72)         # pos += lnew
        # p = q + lold
        e.load_rax(-88)
        e.b(0x48, 0x03, 0x85); e.i32(-40)
        st(-80)
        j = e.jmp_ph(); e.patch_jump(j, COPY)

        COPY_END = e.pos()
        e.patch_jump(j_copy_end, COPY_END)
        # 剩余部分
        e.load_rcx(-80)
        callf("strlen")
        st(-96)
        e.load_rax(-64)
        e.b(0x48, 0x03, 0x85); e.i32(-72)
        e.mov_rcx_rax()
        e.load_rdx(-80)
        e.load_r8(-96)
        callf("memcpy")
        e.load_rax(-96)
        e.b(0x48, 0x01, 0x85); e.i32(-72)
        e.load_rax(-64)
        e.load_rcx(-72)
        e.b(0xC6, 0x04, 0x08, 0x00)               # buf[pos] = 0
        e.load_rax(-64)
        j_done = e.jmp_ph()

        # old 为空：原样复制一份
        NO_REPL = e.pos()
        e.patch_jump(j_norepl, NO_REPL)
        e.load_rax(-56)
        e.add_rax_imm8(1)
        e.mov_rcx_rax()
        callf("malloc")
        st(-64)
        e.mov_rcx_rax()
        e.load_rdx(-8)
        e.load_r8(-56)
        callf("memcpy")
        e.load_rax(-64)
        e.load_rcx(-56)
        e.b(0xC6, 0x04, 0x08, 0x00)
        e.load_rax(-64)

        DONE = e.pos()
        e.patch_jump(j_done, DONE)
        e.add_rsp(160)
        e.pop_rbp()
        e.ret()

    # --- double -> 文本：交给宿主格式化（msvcrt 的变参双精度在这条路上读不到） ---
    def emit_dtoa(self, e):
        self.dtoa_ref[0] = e.pos()
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(64)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # bits
        e.load_rcx(-8)
        e.b(0x49, 0xBB)                            # mov r11, <宿主格式化>
        p = e.pos()
        e.i64(0)
        e.patches.append((p, "fmt", None))
        e.call_r11()
        e.add_rsp(64)
        e.pop_rbp()
        e.ret()

    # --- sum(list) -> int ---
    def emit_sum(self, e):
        self.sum_ref[0] = e.pos()
        # -8 list -16 n -24 i -32 total
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)
        e.load_rbx(-8)
        e.ld_rax_rbx(0)
        e.b(0x48, 0x89, 0x85); e.i32(-16)        # n
        e.mov_rax_imm(0)
        e.b(0x48, 0x89, 0x85); e.i32(-24)        # i
        e.mov_rax_imm(0)
        e.b(0x48, 0x89, 0x85); e.i32(-32)        # total

        LOOP = e.pos()
        e.load_rax(-24)
        e.load_rbx(-16)
        e.cmp_rax_rbx()
        jend = e.jcc_ph("ge")
        e.load_rbx(-8)
        e.ld_rcx_rbx(16)
        e.load_rdx(-24)
        e.b(0x48, 0x8B, 0x04, 0xD1)              # data[i]
        e.b(0x48, 0x01, 0x85); e.i32(-32)        # total +=
        e.b(0x48, 0xFF, 0x85); e.i32(-24)
        j = e.jmp_ph(); e.patch_jump(j, LOOP)
        END = e.pos()
        e.patch_jump(jend, END)
        e.load_rax(-32)
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- min(list) / max(list)：int 比较整数，float 搬进 xmm 用 comisd ---
    def emit_minmax(self, e, kind, elem):
        """kind = "min" 或 "max"；elem = "int" 或 "float"。

        元素类型不同，比较指令就不同，所以 int / float 各出一份：
        int 用 cmp，float 把位模式搬进 xmm 用 comisd。调用点按静态类型选入口。

        列表布局照 emit_sum：[0] 长度、[8] 容量、[16] 数据起点，元素 8 字节。
        -8 list -16 n -24 i -32 best
        best 存的是元素本身（int 原值，float 是 double 位模式），所以返回类型
        由调用方按元素类型决定，和解释器「返回元素本身」一致。
        空列表和解释器一样报错退出，不返回 0：静默返回 0 会让 min([]) 变成合法值。
        """
        if kind == "min":
            ref = self.min_ref if elem == "int" else self.min_float_ref
        else:
            ref = self.max_ref if elem == "int" else self.max_float_ref
        ref[0] = e.pos()
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # [rbp-8] = list
        e.load_rbx(-8)
        e.ld_rax_rbx(0)                           # n
        e.b(0x48, 0x89, 0x85); e.i32(-16)
        e.test_rax_rax()
        j_nonempty = e.jcc_ph("ne")

        # 空列表：打印后 exit(1)，和索引越界同一套做法
        q = e.pos()
        e.mov_rcx_imm(0)
        e.patches.append((q + 2, "data",
                          self.err_min_empty if kind == "min" else self.err_max_empty))
        e.xor_eax_eax()
        self.call_rt("printf")
        e.mov_rcx_imm(1)
        self.call_rt("exit")

        e.patch_jump(j_nonempty, e.pos())
        e.load_rbx(-8)
        e.ld_rcx_rbx(16)                          # data
        e.b(0x48, 0x8B, 0x01)                     # mov rax, [rcx]  第一个元素
        e.b(0x48, 0x89, 0x85); e.i32(-32)         # best
        e.mov_rax_imm(1)
        e.b(0x48, 0x89, 0x85); e.i32(-24)         # i = 1

        LOOP = e.pos()
        e.load_rax(-24)
        e.cmp_rax_mem(-16)
        jend = e.jcc_ph("ge")
        e.load_rbx(-8)
        e.ld_rcx_rbx(16)
        e.load_rdx(-24)
        e.ld_rax_rcx_rdx8()                       # rax = data[i]
        if elem == "float":
            e.movq_xmm0_rax()                     # xmm0 = cur
            e.load_rax(-32)
            e.movq_xmm1_rax()                     # xmm1 = best
            e.comisd_xmm0_xmm1()                  # cur ? best
            # 浮点比较用 CF：ae = 无符号 >=，be = 无符号 <=
            jskip = e.jcc_ph("ae" if kind == "min" else "be")
            e.movq_rax_xmm0()
            e.b(0x48, 0x89, 0x85); e.i32(-32)
        else:
            e.cmp_rax_mem(-32)                    # cur ? best
            jskip = e.jcc_ph("ge" if kind == "min" else "le")
            e.b(0x48, 0x89, 0x85); e.i32(-32)
        e.patch_jump(jskip, e.pos())
        e.b(0x48, 0xFF, 0x85); e.i32(-24)         # i += 1
        j = e.jmp_ph(); e.patch_jump(j, LOOP)
        END = e.pos()
        e.patch_jump(jend, END)
        e.load_rax(-32)
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- avg(list) -> double 位模式 ---
    def emit_avg(self, e, elem):
        """elem = "int" / "float"。

        解释器是「整数累加完再除」，所以 int 列表先按整数加、最后一次 cvtsi2sd 再除；
        这样和解释器逐值一致，也不用担心大整数先转 double 丢精度。
        空列表返回 0.0（位模式就是 0），和 min 相反：avg([]) 在解释器里是合法值。
        """
        ref = self.avg_int_ref if elem == "int" else self.avg_float_ref
        ref[0] = e.pos()
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # [rbp-8] = list
        e.load_rbx(-8)
        e.ld_rax_rbx(0)                           # n
        e.b(0x48, 0x89, 0x85); e.i32(-16)
        e.test_rax_rax()
        j_nonempty = e.jcc_ph("ne")
        e.mov_rax_imm(0)                          # 0.0
        j_done = e.jmp_ph()
        e.patch_jump(j_nonempty, e.pos())

        e.load_rbx(-8)
        e.ld_rcx_rbx(16)
        e.b(0x48, 0x8B, 0x01)                     # mov rax, [rcx]
        e.b(0x48, 0x89, 0x85); e.i32(-32)         # total = data[0]
        e.mov_rax_imm(1)
        e.b(0x48, 0x89, 0x85); e.i32(-24)         # i = 1

        LOOP = e.pos()
        e.load_rax(-24)
        e.cmp_rax_mem(-16)
        jend = e.jcc_ph("ge")
        e.load_rbx(-8)
        e.ld_rcx_rbx(16)
        e.load_rdx(-24)
        e.ld_rax_rcx_rdx8()                       # rax = data[i]
        if elem == "int":
            e.b(0x48, 0x01, 0x85); e.i32(-32)     # total += 整数
        else:
            e.movq_xmm0_rax()                     # xmm0 = cur
            e.load_rax(-32)
            e.movq_xmm1_rax()                     # xmm1 = total
            e.fop("+")
            e.movq_rax_xmm0()
            e.b(0x48, 0x89, 0x85); e.i32(-32)
        e.b(0x48, 0xFF, 0x85); e.i32(-24)         # i += 1
        j = e.jmp_ph(); e.patch_jump(j, LOOP)
        END = e.pos()
        e.patch_jump(jend, END)

        e.load_rax(-32)                           # total
        if elem == "int":
            e.cvtsi2sd_xmm0()                     # xmm0 = (double)total
        else:
            e.movq_xmm0_rax()
        e.load_rax(-16)                           # n
        e.cvtsi2sd_xmm1()                         # xmm1 = (double)n
        e.fop("/")
        e.movq_rax_xmm0()                         # rax = 结果位模式
        e.patch_jump(j_done, e.pos())
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- min/max/avg 的调用点 ---
    def list_elem_type(self, x, who):
        """列表的静态元素类型；不是数字列表就编译期报错，别让它跑到运行期出错值"""
        t = self.expr_type(x)
        if isinstance(t, tuple) and t[1] in ("int", "float"):
            if x[0] == "listlit":
                kinds = {self.expr_type(i) for i in x[1]}
                if "int" in kinds and "float" in kinds:
                    raise CodeGenError(
                        f"编译器的 {who} 不支持 int 和 float 混在同一个列表里：\n"
                        f"  机器码的列表不打类型标签，两种数混存会被当成同一种去比，"
                        f"结果是个错值而不是报错。\n"
                        f"  把列表写成同一类型，或请用解释器运行：jolt 你的脚本.jol")
            return t[1]
        shown = f"list[{t[1]}]" if isinstance(t, tuple) else str(t)
        raise CodeGenError(
            f"编译器的 {who} 只接受数字列表，这里是 {shown}。\n"
            f"  请用解释器运行：jolt 你的脚本.jol")

    def emit_minmax_call(self, name, args, d):
        """min/max：一个列表参数走运行时助手，两个数字参数就地比较。

        两参数形式要求两边同一类型：解释器返回的是「胜出的那个元素本身」，
        int 赢了是 int、float 赢了是 float，静态编译表达不了这种「类型随数据变」。
        硬把 int 提升成 float 会把 3 印成 3.0，属于静默改值，宁可编译期拒绝。
        """
        e = self.e
        if len(args) == 1:
            elem = self.list_elem_type(args[0], name)
            self.expr(args[0], d)
            e.mov_rcx_rax()
            if elem == "int":
                self.call_code(self.min_ref if name == "min" else self.max_ref)
            else:
                self.call_code(self.min_float_ref if name == "min"
                               else self.max_float_ref)
            return
        if len(args) != 2:
            raise CodeGenError(
                f"{name} 需要 1 个列表或 2 个数字，这里是 {len(args)} 个参数")
        ta, tb = self.temp(d), self.temp(d + 1)
        ta_t, tb_t = self.expr_type(args[0]), self.expr_type(args[1])
        if "float" in (ta_t, tb_t) and ta_t != tb_t:
            raise CodeGenError(
                f"编译器的 {name} 不支持 int 和 float 混用（{ta_t} 与 {tb_t}）：\n"
                f"  解释器返回胜出的那个元素本身，类型随数据变，静态编译表达不了。\n"
                f"  两边写成同一类型，或请用解释器运行：jolt 你的脚本.jol")
        self.expr(args[0], d + 2)
        e.store_rax(ta)
        self.expr(args[1], d + 2)
        e.store_rax(tb)
        if ta_t == "float":
            e.load_rax(ta)
            e.movq_xmm0_rax()                    # xmm0 = a
            e.load_rax(tb)
            e.movq_xmm1_rax()                    # xmm1 = b
            e.comisd_xmm0_xmm1()                 # a ? b
            # 相等时保留 a，和解释器 min/max 取第一个的行为一致
            jkeep = e.jcc_ph("be" if name == "min" else "ae")
            jend = e.jmp_ph()                    # rax 里已经是 b
            e.patch_jump(jkeep, e.pos())
            e.movq_rax_xmm0()
            e.patch_jump(jend, e.pos())
        else:
            e.load_rax(ta)
            e.load_rcx(tb)
            e.cmp_rax_rcx()
            jkeep = e.jcc_ph("le" if name == "min" else "ge")
            e.mov_rax_rcx()                      # 换成 b
            e.patch_jump(jkeep, e.pos())

    def emit_avg_call(self, args, d):
        e = self.e
        if len(args) != 1:
            raise CodeGenError(f"avg 需要 1 个列表，这里是 {len(args)} 个参数")
        elem = self.list_elem_type(args[0], "avg")
        self.expr(args[0], d)
        e.mov_rcx_rax()
        self.call_code(self.avg_int_ref if elem == "int" else self.avg_float_ref)

    def emit_pad_call(self, args, d):
        """pad(s, n)：解释器要求第 1 个是 string、第 2 个是 int，这里同样挡掉别的类型"""
        e = self.e
        if len(args) != 2:
            raise CodeGenError(f"pad 需要 2 个参数（字符串, 宽度），这里是 {len(args)} 个")
        t0, t1 = self.expr_type(args[0]), self.expr_type(args[1])
        if t0 != "string":
            raise CodeGenError(
                f"编译器的 pad 第 1 个参数需要字符串，这里是 {t0}。\n"
                f"  请用解释器运行：jolt 你的脚本.jol")
        if t1 != "int":
            raise CodeGenError(
                f"编译器的 pad 第 2 个参数需要 int（宽度），这里是 {t1}。\n"
                f"  请用解释器运行：jolt 你的脚本.jol")
        ta, tb = self.temp(d), self.temp(d + 1)
        self.expr(args[0], d + 2)
        e.store_rax(ta)
        self.expr(args[1], d + 2)
        e.store_rax(tb)
        e.load_rcx(ta)
        e.load_rdx(tb)
        self.call_code(self.pad_ref)

    # --- split(s, sep) -> list[string] ---
    def emit_split(self, e):
        self.split_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        def st(off):
            e.b(0x48, 0x89, 0x85); e.i32(off)

        # -8 s -16 sep -24 seplen -32 n -40 list -48 data
        # -56 i -64 p -72 q -80 seg -88 part
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(160)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)
        e.b(0x48, 0x89, 0x95); e.i32(-16)
        e.load_rcx(-16)
        callf("strlen")
        st(-24)                                   # seplen

        e.mov_rax_imm(1)
        st(-32)                                   # n = 1
        e.load_rax(-8)
        st(-64)                                   # p = s
        CNT = e.pos()
        e.load_rcx(-64)
        e.load_rdx(-16)
        callf("strstr")
        e.b(0x48, 0x85, 0xC0)
        j_cnt = e.jcc_ph("e")
        e.b(0x48, 0xFF, 0x85); e.i32(-32)         # n++
        e.b(0x48, 0x03, 0x85); e.i32(-24)         # q + seplen
        st(-64)
        j = e.jmp_ph(); e.patch_jump(j, CNT)
        CNT_END = e.pos()
        e.patch_jump(j_cnt, CNT_END)

        e.mov_rax_imm(24)
        e.mov_rcx_rax()
        callf("malloc")
        st(-40)                                   # list
        e.load_rax(-32)
        e.shl_rax_3()
        e.mov_rcx_rax()
        callf("malloc")
        st(-48)                                   # data

        e.mov_rax_imm(0)
        st(-56)                                   # i
        e.load_rax(-8)
        st(-64)                                   # p = s

        LOOP = e.pos()
        e.load_rcx(-64)
        e.load_rdx(-16)
        callf("strstr")
        st(-72)                                   # q
        e.b(0x48, 0x85, 0xC0)
        j_have_q = e.jcc_ph("ne")
        # 没有分隔符：seg = strlen(p)
        e.load_rcx(-64)
        callf("strlen")
        st(-80)
        j_seg_done = e.jmp_ph()
        HAVE_Q = e.pos()
        e.patch_jump(j_have_q, HAVE_Q)
        e.load_rax(-72)
        e.b(0x48, 0x2B, 0x85); e.i32(-64)         # seg = q - p
        st(-80)
        SEG_DONE = e.pos()
        e.patch_jump(j_seg_done, SEG_DONE)

        e.load_rax(-80)
        e.add_rax_imm8(1)
        e.mov_rcx_rax()
        callf("malloc")
        st(-88)                                   # part
        e.mov_rcx_rax()
        e.load_rdx(-64)
        e.load_r8(-80)
        callf("memcpy")
        e.load_rax(-88)
        e.load_rcx(-80)
        e.b(0xC6, 0x04, 0x08, 0x00)               # part[seg] = 0

        e.load_rcx(-48)
        e.load_rdx(-56)
        e.load_rax(-88)
        e.b(0x48, 0x89, 0x04, 0xD1)               # data[i] = part
        e.b(0x48, 0xFF, 0x85); e.i32(-56)         # i++

        e.load_rax(-72)
        e.b(0x48, 0x85, 0xC0)
        j_break = e.jcc_ph("e")                   # 最后一段，结束
        e.load_rax(-72)
        e.b(0x48, 0x03, 0x85); e.i32(-24)         # p = q + seplen
        st(-64)
        j = e.jmp_ph(); e.patch_jump(j, LOOP)

        BREAK = e.pos()
        e.patch_jump(j_break, BREAK)
        e.load_rbx(-40)
        e.load_rax(-32)
        e.st_rax_rbx(0)                           # len
        e.st_rax_rbx(8)                           # cap
        e.load_rax(-48)
        e.st_rax_rbx(16)                          # data
        e.load_rax(-40)
        e.add_rsp(160)
        e.pop_rbp()
        e.ret()

    # --- join(list, sep) -> char*  (is_int 决定元素怎么转文本) ---
    def emit_join(self, e, is_int):
        ref = self.join_int_ref if is_int else self.join_str_ref
        ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        def st(off):
            e.b(0x48, 0x89, 0x85); e.i32(off)

        # -8 list -16 sep -24 n -32 seplen -40 buf -48 pos -56 i -64 elem -72 tmp
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(160)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)
        e.b(0x48, 0x89, 0x95); e.i32(-16)
        e.load_rcx(-16)
        callf("strlen")
        st(-32)                                   # seplen
        e.load_rbx(-8)
        e.ld_rax_rbx(0)
        st(-24)                                   # n

        if is_int:
            e.mov_rax_imm(21)
            e.load_rcx(-24)
            e.b(0x48, 0x0F, 0xAF, 0xC1)           # rax = 21*n
            e.load_rcx(-24)
            e.b(0x48, 0x0F, 0xAF, 0x8D); e.i32(-32)   # rcx = n*seplen
            e.b(0x48, 0x01, 0xC8)
            e.add_rax_imm8(1)
            e.mov_rcx_rax()
            callf("malloc")
            st(-40)
        else:
            e.mov_rax_imm(0)
            st(-72)                               # total
            e.mov_rax_imm(0)
            st(-56)
            S1 = e.pos()
            e.load_rax(-56)
            e.load_rbx(-24)
            e.cmp_rax_rbx()
            j1 = e.jcc_ph("ge")
            e.load_rbx(-8)
            e.ld_rcx_rbx(16)
            e.load_rdx(-56)
            e.b(0x48, 0x8B, 0x04, 0xD1)
            e.mov_rcx_rax()
            callf("strlen")
            e.b(0x48, 0x01, 0x85); e.i32(-72)
            e.b(0x48, 0xFF, 0x85); e.i32(-56)
            j = e.jmp_ph(); e.patch_jump(j, S1)
            S1E = e.pos()
            e.patch_jump(j1, S1E)
            e.load_rax(-24)
            e.b(0x48, 0x0F, 0xAF, 0x85); e.i32(-32)
            e.b(0x48, 0x01, 0x85); e.i32(-72)
            e.load_rax(-72)
            e.add_rax_imm8(1)
            e.mov_rcx_rax()
            callf("malloc")
            st(-40)

        e.mov_rax_imm(0)
        st(-48)                                   # pos
        e.mov_rax_imm(0)
        st(-56)                                   # i

        L2 = e.pos()
        e.load_rax(-56)
        e.load_rbx(-24)
        e.cmp_rax_rbx()
        j2 = e.jcc_ph("ge")

        e.load_rbx(-8)
        e.ld_rcx_rbx(16)
        e.load_rdx(-56)
        e.b(0x48, 0x8B, 0x04, 0xD1)
        st(-64)                                   # elem

        if is_int:
            e.load_rax(-40)
            e.b(0x48, 0x03, 0x85); e.i32(-48)
            e.mov_rcx_rax()
            e.b(0x48, 0xBA)
            p = e.pos(); e.i64(0)
            e.patches.append((p, "data", self.fmt_lld))
            e.load_r8(-64)                        # sprintf 的第 3 个参数在 r8
            e.b(0x48, 0x31, 0xC0)                 # xor rax, rax
            callf("sprintf")
            e.b(0x48, 0x01, 0x85); e.i32(-48)
        else:
            e.load_rcx(-64)
            callf("strlen")
            st(-72)
            e.load_rax(-40)
            e.b(0x48, 0x03, 0x85); e.i32(-48)
            e.mov_rcx_rax()
            e.load_rdx(-64)
            e.load_r8(-72)
            callf("memcpy")
            e.load_rax(-72)
            e.b(0x48, 0x01, 0x85); e.i32(-48)

        e.load_rax(-56)
        e.add_rax_imm8(1)
        e.load_rbx(-24)
        e.cmp_rax_rbx()
        jlast = e.jcc_ph("ge")
        e.load_rax(-40)
        e.b(0x48, 0x03, 0x85); e.i32(-48)
        e.mov_rcx_rax()
        e.load_rdx(-16)
        e.load_r8(-32)
        callf("memcpy")
        e.load_rax(-32)
        e.b(0x48, 0x01, 0x85); e.i32(-48)
        LAST = e.pos()
        e.patch_jump(jlast, LAST)

        e.b(0x48, 0xFF, 0x85); e.i32(-56)
        j = e.jmp_ph(); e.patch_jump(j, L2)

        L2E = e.pos()
        e.patch_jump(j2, L2E)
        e.load_rax(-40)
        e.load_rcx(-48)
        e.b(0xC6, 0x04, 0x08, 0x00)
        e.load_rax(-40)
        e.add_rsp(160)
        e.pop_rbp()
        e.ret()

    def emit_case(self, e, upper):
        ref = self.upper_ref if upper else self.lower_ref
        ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        # -8 s  -16 len  -24 buf  -32 i
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)
        e.load_rcx(-8)
        callf("strlen")
        e.b(0x48, 0x89, 0x85); e.i32(-16)
        e.add_rax_imm8(1)
        e.mov_rcx_rax()
        callf("malloc")
        e.b(0x48, 0x89, 0x85); e.i32(-24)
        e.mov_rax_imm(0)
        e.b(0x48, 0x89, 0x85); e.i32(-32)

        LOOP = e.pos()
        e.load_rax(-32)
        e.load_rbx(-16)
        e.cmp_rax_rbx()
        jend = e.jcc_ph("ge")
        e.load_rcx(-8)
        e.b(0x48, 0x01, 0xC1)                     # rcx = s + i
        e.b(0x0F, 0xB6, 0x01)                     # movzx eax, byte [rcx]
        if upper:
            e.b(0x83, 0xF8, 0x61)                 # 'a'
            jskip = e.jcc_ph("l")
            e.b(0x83, 0xF8, 0x7A)                 # 'z'
            jskip2 = e.jcc_ph("g")
            e.b(0x83, 0xE8, 0x20)                 # -= 32
            DONE = e.pos()
            e.patch_jump(jskip, DONE)
            e.patch_jump(jskip2, DONE)
        else:
            e.b(0x83, 0xF8, 0x41)                 # 'A'
            jskip = e.jcc_ph("l")
            e.b(0x83, 0xF8, 0x5A)                 # 'Z'
            jskip2 = e.jcc_ph("g")
            e.b(0x83, 0xC0, 0x20)                 # += 32
            DONE = e.pos()
            e.patch_jump(jskip, DONE)
            e.patch_jump(jskip2, DONE)
        e.load_rdx(-24)
        e.load_rcx(-32)
        e.b(0x88, 0x04, 0x0A)                     # mov [rdx+rcx], al
        e.b(0x48, 0xFF, 0x85); e.i32(-32)         # i++
        j = e.jmp_ph(); e.patch_jump(j, LOOP)

        END = e.pos()
        e.patch_jump(jend, END)
        e.load_rax(-24)
        e.load_rcx(-16)
        e.b(0xC6, 0x04, 0x08, 0x00)               # buf[len] = 0
        e.load_rax(-24)
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()
    def emit_trim(self, e):
        self.trim_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        # -8 s  -16 len  -24 start  -32 end  -40 buf  -48 n
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(128)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # s
        e.load_rcx(-8)
        callf("strlen")
        e.b(0x48, 0x89, 0x85); e.i32(-16)         # len

        e.mov_rax_imm(0)
        e.b(0x48, 0x89, 0x85); e.i32(-24)         # start = 0
        e.load_rax(-16)
        e.b(0x48, 0x89, 0x85); e.i32(-32)         # end = len

        HEAD = e.pos()
        e.load_rax(-24)
        e.load_rbx(-16)
        e.cmp_rax_rbx()
        jhead_end = e.jcc_ph("ge")                # start >= len -> 结束
        e.load_rcx(-8)
        e.b(0x48, 0x01, 0xC1)                     # rcx = s + start
        e.b(0x0F, 0xB6, 0x01)                     # movzx eax, byte [rcx]
        e.b(0x83, 0xF8, 0x20)                     # cmp eax, 32
        jhead_stop = e.jcc_ph("g")
        e.b(0x48, 0xFF, 0x85); e.i32(-24)         # start++
        j = e.jmp_ph(); e.patch_jump(j, HEAD)
        HEAD_END = e.pos()
        e.patch_jump(jhead_end, HEAD_END)
        e.patch_jump(jhead_stop, HEAD_END)

        TAIL = e.pos()
        e.load_rax(-32)
        e.load_rbx(-24)
        e.cmp_rax_rbx()
        jtail_end = e.jcc_ph("le")                # end <= start -> 结束
        e.load_rcx(-8)
        e.b(0x48, 0x01, 0xC1)                     # rcx = s + end
        e.b(0x0F, 0xB6, 0x41, 0xFF)               # movzx eax, byte [rcx-1]
        e.b(0x83, 0xF8, 0x20)
        jtail_stop = e.jcc_ph("g")
        e.b(0x48, 0xFF, 0x8D); e.i32(-32)         # end--
        j = e.jmp_ph(); e.patch_jump(j, TAIL)
        TAIL_END = e.pos()
        e.patch_jump(jtail_end, TAIL_END)
        e.patch_jump(jtail_stop, TAIL_END)

        e.load_rax(-32)
        e.b(0x48, 0x2B, 0x85); e.i32(-24)         # n = end - start
        e.b(0x48, 0x89, 0x85); e.i32(-48)
        e.add_rax_imm8(1)
        e.mov_rcx_rax()
        callf("malloc")
        e.b(0x48, 0x89, 0x85); e.i32(-40)         # buf

        e.mov_rcx_rax()
        e.load_rax(-8)
        e.b(0x48, 0x03, 0x85); e.i32(-24)         # rax = s + start
        e.b(0x48, 0x89, 0xC2)                     # mov rdx, rax
        e.load_r8(-48)
        callf("memcpy")

        e.load_rax(-40)
        e.load_rcx(-48)
        e.b(0xC6, 0x04, 0x08, 0x00)               # buf[n] = 0
        e.load_rax(-40)
        e.add_rsp(128)
        e.pop_rbp()
        e.ret()

    # --- pad(s, n) -> 右边补空格到 n ---
    def emit_pad(self, e):
        """解释器是 s.ljust(n)：不够长就补空格，够长就原样返回（不截断）。

        宽度按**字节**算，因为编译器的字符串就是 char*：一个汉字三个字节，
        所以非 ASCII 串补的空格数会和解释器（按字符算）不同——和 len/count 同一类既有边界。
        """
        self.pad_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        # -8 s  -16 n  -24 len  -32 buf
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # s
        e.b(0x48, 0x89, 0x95); e.i32(-16)         # n
        e.load_rcx(-8)
        callf("strlen")
        e.b(0x48, 0x89, 0x85); e.i32(-24)         # len

        e.load_rax(-16)
        e.cmp_rax_mem(-24)                        # n ? len
        j_short = e.jcc_ph("le")                  # n <= len：原样返回

        e.load_rax(-16)
        e.add_rax_imm8(1)                         # n + 1
        e.mov_rcx_rax()
        callf("malloc")
        e.b(0x48, 0x89, 0x85); e.i32(-32)         # buf

        e.mov_rcx_rax()                           # memcpy(buf, s, len)
        e.load_rax(-8)
        e.mov_rdx_rax()
        e.load_r8(-24)
        callf("memcpy")

        e.load_rax(-32)                           # memset(buf + len, ' ', n - len)
        e.b(0x48, 0x03, 0x85); e.i32(-24)
        e.mov_rcx_rax()
        e.mov_rax_imm(0x20)
        e.mov_rdx_rax()
        e.load_rax(-16)
        e.b(0x48, 0x2B, 0x85); e.i32(-24)         # rax = n - len
        e.mov_r8_rax()
        callf("memset")

        e.load_rax(-32)                           # buf[n] = 0
        e.load_rcx(-16)
        e.b(0xC6, 0x04, 0x08, 0x00)
        e.load_rax(-32)
        j_end = e.jmp_ph()

        e.patch_jump(j_short, e.pos())            # 够长：直接给原串
        e.load_rax(-8)
        e.patch_jump(j_end, e.pos())
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- 字符串运行时：count(haystack, needle) -> int ---
    def emit_count(self, e):
        self.count_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # s
        e.b(0x48, 0x89, 0x95); e.i32(-16)         # sub
        e.mov_rax_imm(0)
        e.b(0x48, 0x89, 0x85); e.i32(-24)         # count

        e.load_rcx(-16)
        e.b(0x80, 0x39, 0x00)                     # cmp byte [rcx], 0
        jempty = e.jcc_ph("e")

        LOOP = e.pos()
        e.load_rcx(-8)
        e.load_rdx(-16)
        callf("strstr")
        e.b(0x48, 0x85, 0xC0)
        jend = e.jcc_ph("e")
        e.b(0x48, 0xFF, 0x85); e.i32(-24)         # count++
        e.add_rax_imm8(1)
        e.b(0x48, 0x89, 0x85); e.i32(-8)
        j = e.jmp_ph(); e.patch_jump(j, LOOP)

        END = e.pos()
        e.patch_jump(jend, END)
        e.patch_jump(jempty, END)
        e.load_rax(-24)
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- startswith(s, prefix) -> bool ---
    def emit_startswith(self, e):
        self.starts_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # s
        e.b(0x48, 0x89, 0x95); e.i32(-16)         # prefix

        e.load_rcx(-16)
        callf("strlen")
        e.b(0x48, 0x89, 0x85); e.i32(-24)         # n

        e.load_rcx(-8)
        e.load_rdx(-16)
        e.load_r8(-24)
        callf("strncmp")
        e.b(0x85, 0xC0)                           # test eax, eax
        e.setcc_al("e")
        e.movzx_eax_al()
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- endswith(s, suffix) -> bool ---
    def emit_endswith(self, e):
        self.ends_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # s
        e.b(0x48, 0x89, 0x95); e.i32(-16)         # suffix

        e.load_rcx(-8)
        callf("strlen")
        e.b(0x48, 0x89, 0x85); e.i32(-24)         # l1
        e.load_rcx(-16)
        callf("strlen")
        e.b(0x48, 0x89, 0x85); e.i32(-32)         # l2

        e.load_rax(-32)                           # rax = l2
        e.load_rbx(-24)                           # rbx = l1
        e.cmp_rax_rbx()
        jtoobig = e.jcc_ph("g")                   # l2 > l1 -> false

        e.load_rax(-24)
        e.load_rcx(-32)
        e.b(0x48, 0x29, 0xC8)                     # rax = l1 - l2
        e.load_rcx(-8)
        e.b(0x48, 0x01, 0xC1)                     # rcx = s + (l1 - l2)
        e.load_rdx(-16)                           # rdx = suffix
        callf("strcmp")
        e.b(0x85, 0xC0)
        e.setcc_al("e")
        e.movzx_eax_al()
        jdone = e.jmp_ph()

        FALSE = e.pos()
        e.patch_jump(jtoobig, FALSE)
        e.mov_rax_imm(0)

        DONE = e.pos()
        e.patch_jump(jdone, DONE)
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- 运行时函数：read_file(char *path) -> char* ---
    def emit_read_file(self, e):
        self.readfile_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        def datap(off):
            e.mov_rax_imm_patch("data", off)

        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)           # path

        e.load_rcx(-8)
        e.b(0x48, 0xBA)                            # mov rdx, mode_rb
        p = e.pos(); e.i64(0); e.patches.append((p, "data", self.mode_rb))
        callf("fopen")
        e.b(0x48, 0x89, 0x85); e.i32(-16)          # fp
        e.b(0x48, 0x85, 0xC0)                      # test rax, rax
        jfail = e.jcc_ph("e")

        e.load_rcx(-16)
        e.b(0x31, 0xD2)                            # xor edx, edx
        e.mov_r8_imm(2)
        callf("fseek")

        e.load_rcx(-16)
        callf("ftell")
        e.b(0x48, 0x89, 0x85); e.i32(-24)          # size

        e.load_rcx(-16)
        e.b(0x31, 0xD2)
        e.b(0x45, 0x31, 0xC0)                      # xor r8d, r8d
        callf("fseek")

        e.load_rax(-24)
        e.add_rax_imm8(1)
        e.mov_rcx_rax()
        callf("malloc")
        e.b(0x48, 0x89, 0x85); e.i32(-32)          # buf

        e.mov_rcx_rax()
        e.mov_rax_imm(1)
        e.mov_rdx_rax()
        e.load_r8(-24)
        e.load_r9(-16)
        callf("fread")

        e.load_rax(-32)
        e.load_rcx(-24)
        e.b(0xC6, 0x04, 0x08, 0x00)                # buf[size] = 0

        e.load_rcx(-16)
        callf("fclose")

        e.load_rax(-32)
        jend = e.jmp_ph()

        FAILADDR = e.pos()
        e.patch_jump(jfail, FAILADDR)
        datap(self.empty_str)                      # 读不到就给空串

        END = e.pos()
        e.patch_jump(jend, END)
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- 运行时函数：write_file(path, data, append) ---
    def emit_write_file(self, e):
        self.writefile_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)           # path
        e.b(0x48, 0x89, 0x95); e.i32(-16)          # data
        e.b(0x4C, 0x89, 0x85); e.i32(-24)          # append flag

        e.load_rax(-24)
        e.b(0x48, 0x85, 0xC0)
        japp = e.jcc_ph("ne")
        e.b(0x48, 0xBA)
        p = e.pos(); e.i64(0); e.patches.append((p, "data", self.mode_wb))
        jgo = e.jmp_ph()
        APP = e.pos()
        e.patch_jump(japp, APP)
        e.b(0x48, 0xBA)
        p = e.pos(); e.i64(0); e.patches.append((p, "data", self.mode_ab))
        GO = e.pos()
        e.patch_jump(jgo, GO)

        e.load_rcx(-8)
        callf("fopen")
        e.b(0x48, 0x89, 0x85); e.i32(-32)          # fp
        e.b(0x48, 0x85, 0xC0)
        jfail = e.jcc_ph("e")

        e.load_rcx(-16)
        callf("strlen")
        e.b(0x48, 0x89, 0x85); e.i32(-40)          # len

        e.load_rcx(-16)
        e.mov_rax_imm(1)
        e.mov_rdx_rax()
        e.load_r8(-40)
        e.load_r9(-32)
        callf("fwrite")

        e.load_rcx(-32)
        callf("fclose")

        END = e.pos()
        e.patch_jump(jfail, END)
        e.add_rsp(96)
        e.pop_rbp()
        e.ret()

    # --- 运行时函数：map_set(map, key, val) ---
    MAP_CAP = 1 << 20

    def _map_prologue(self, e, frame):
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(frame)

    def _map_epilogue(self, e, frame):
        e.add_rsp(frame)
        e.pop_rbp()
        e.ret()

    def _map_hash(self, e, map_slot, key_reg_slot):
        """从 [rbp+key_slot] 算出槽位下标，放进 rcx"""
        e.b(0x48, 0x8B, 0x85); e.i32(key_reg_slot)    # mov rax, [rbp+key]
        e.add_rax_imm8(1)                              # k = key+1（0 表示空槽）
        e.b(0x48, 0x89, 0x85); e.i32(-32)              # [rbp-32] = k
        e.mov_rcx_rax()
        e.b(0x48, 0xBA); e.i64(2654435761)             # mov rdx, 2654435761
        e.b(0x48, 0x0F, 0xAF, 0xCA)                    # imul rcx, rdx
        e.b(0x48, 0x8B, 0x85); e.i32(map_slot)         # mov rax, [rbp+map]
        e.b(0x48, 0x8B, 0x10)                          # mov rdx, [rax]
        e.b(0x48, 0x83, 0xEA, 0x01)                    # sub rdx, 1
        e.b(0x48, 0x21, 0xD1)                          # and rcx, rdx
        e.b(0x48, 0x89, 0x8D); e.i32(-40)              # [rbp-40] = idx

    def emit_map_set(self, e):
        self.mapset_ref[0] = e.pos()
        self._map_prologue(e, 96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)               # map
        e.b(0x48, 0x89, 0x95); e.i32(-16)              # key
        e.b(0x4C, 0x89, 0x85); e.i32(-24)              # val
        self._map_hash(e, -8, -16)

        LOOP = e.pos()
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x40, 0x08)                    # rax = keys
        e.b(0x48, 0x8B, 0x8D); e.i32(-40)              # rcx = idx
        e.b(0x48, 0x8B, 0x14, 0xC8)                    # rdx = keys[idx]
        e.b(0x48, 0x85, 0xD2)                          # test rdx, rdx
        jz = e.jcc_ph("e")
        e.b(0x48, 0x8B, 0x85); e.i32(-32)              # rax = k
        e.b(0x48, 0x39, 0xC2)                          # cmp rdx, rax
        je = e.jcc_ph("e")
        e.b(0x48, 0xFF, 0xC1)                          # inc rcx
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x10)                          # rdx = cap
        e.b(0x48, 0x83, 0xEA, 0x01)
        e.b(0x48, 0x21, 0xD1)                          # and rcx, rdx
        e.b(0x48, 0x89, 0x8D); e.i32(-40)
        j = e.jmp_ph(); e.patch_jump(j, LOOP)

        INSERT = e.pos()
        e.patch_jump(jz, INSERT)
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x40, 0x08)                    # rax = keys
        e.b(0x48, 0x8B, 0x8D); e.i32(-40)
        e.b(0x48, 0x8B, 0x95); e.i32(-32)
        e.b(0x48, 0x89, 0x14, 0xC8)                    # keys[idx] = k

        UPDATE = e.pos()
        e.patch_jump(je, UPDATE)
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x40, 0x10)                    # rax = vals
        e.b(0x48, 0x8B, 0x8D); e.i32(-40)
        e.b(0x48, 0x8B, 0x95); e.i32(-24)
        e.b(0x48, 0x89, 0x14, 0xC8)                    # vals[idx] = val
        self._map_epilogue(e, 96)

    def emit_map_has(self, e):
        self.maphas_ref[0] = e.pos()
        self._map_prologue(e, 96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)
        e.b(0x48, 0x89, 0x95); e.i32(-16)
        self._map_hash(e, -8, -16)

        LOOP = e.pos()
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x40, 0x08)
        e.b(0x48, 0x8B, 0x8D); e.i32(-40)
        e.b(0x48, 0x8B, 0x14, 0xC8)
        e.b(0x48, 0x85, 0xD2)
        jz = e.jcc_ph("e")
        e.b(0x48, 0x8B, 0x85); e.i32(-32)
        e.b(0x48, 0x39, 0xC2)
        je = e.jcc_ph("e")
        e.b(0x48, 0xFF, 0xC1)
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x10)
        e.b(0x48, 0x83, 0xEA, 0x01)
        e.b(0x48, 0x21, 0xD1)
        e.b(0x48, 0x89, 0x8D); e.i32(-40)
        j = e.jmp_ph(); e.patch_jump(j, LOOP)

        FOUND = e.pos()
        e.patch_jump(je, FOUND)
        e.mov_rax_imm(1)
        j2 = e.jmp_ph()
        NOTFOUND = e.pos()
        e.patch_jump(jz, NOTFOUND)
        e.mov_rax_imm(0)
        END = e.pos()
        e.patch_jump(j2, END)
        self._map_epilogue(e, 96)

    def emit_map_get(self, e):
        self.mapget_ref[0] = e.pos()
        self._map_prologue(e, 96)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)
        e.b(0x48, 0x89, 0x95); e.i32(-16)
        self._map_hash(e, -8, -16)

        LOOP = e.pos()
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x40, 0x08)
        e.b(0x48, 0x8B, 0x8D); e.i32(-40)
        e.b(0x48, 0x8B, 0x14, 0xC8)
        e.b(0x48, 0x85, 0xD2)
        jz = e.jcc_ph("e")
        e.b(0x48, 0x8B, 0x85); e.i32(-32)
        e.b(0x48, 0x39, 0xC2)
        je = e.jcc_ph("e")
        e.b(0x48, 0xFF, 0xC1)
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x10)
        e.b(0x48, 0x83, 0xEA, 0x01)
        e.b(0x48, 0x21, 0xD1)
        e.b(0x48, 0x89, 0x8D); e.i32(-40)
        j = e.jmp_ph(); e.patch_jump(j, LOOP)

        FOUND = e.pos()
        e.patch_jump(je, FOUND)
        e.b(0x48, 0x8B, 0x85); e.i32(-8)
        e.b(0x48, 0x8B, 0x40, 0x10)                    # rax = vals
        e.b(0x48, 0x8B, 0x8D); e.i32(-40)
        e.b(0x48, 0x8B, 0x04, 0xC8)                    # rax = vals[idx]
        j2 = e.jmp_ph()
        NOTFOUND = e.pos()
        e.patch_jump(jz, NOTFOUND)
        e.mov_rax_imm(0)
        END = e.pos()
        e.patch_jump(j2, END)
        self._map_epilogue(e, 96)

    # --- 运行时函数：split_ws(char *s) -> list ---
    def emit_split_ws(self, e):
        self.splitws_ref[0] = e.pos()

        def callf(name):
            e.b(0x49, 0xBB)            # mov r11, imm64
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        def st_rbp(off, reg_bytes):
            e.b(*reg_bytes, 0x85)
            e.i32(off)

        def ld(reg_rex, reg_modrm, off):
            e.b(*reg_rex, 0x8B, reg_modrm)
            e.i32(off)

        # 帧：-8 s, -16 count, -24 struct, -32 data, -40 cursor,
        #     -48 start, -56 len, -64 index, -72 token
        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(128)
        e.b(0x48, 0x89, 0x8D); e.i32(-8)          # mov [rbp-8], rcx
        e.b(0x49, 0x89, 0xC8)                     # mov r8, rcx
        e.b(0x45, 0x31, 0xC9)                     # xor r9d, r9d

        L1 = e.pos()
        e.b(0x41, 0x0F, 0xB6, 0x00)               # movzx eax, byte [r8]
        e.b(0x85, 0xC0)                           # test eax, eax
        jz_end1 = e.jcc_ph("e")
        e.b(0x83, 0xF8, 0x20)                     # cmp eax, 32
        jg_tok = e.jcc_ph("g")
        e.b(0x49, 0xFF, 0xC0)                     # inc r8
        j = e.jmp_ph(); e.patch_jump(j, L1)

        L3 = e.pos()
        e.patch_jump(jg_tok, L3)
        e.b(0x49, 0xFF, 0xC0)                     # inc r8
        L3CHK = e.pos()
        e.b(0x41, 0x0F, 0xB6, 0x00)               # movzx eax, byte [r8]
        e.b(0x85, 0xC0)
        jz_tok_end = e.jcc_ph("e")
        e.b(0x83, 0xF8, 0x20)
        jle_tok_end = e.jcc_ph("le")
        e.b(0x49, 0xFF, 0xC0)                     # inc r8
        j = e.jmp_ph(); e.patch_jump(j, L3CHK)
        L4a = e.pos()
        e.patch_jump(jz_tok_end, L4a)
        e.patch_jump(jle_tok_end, L4a)
        e.b(0x49, 0xFF, 0xC1)                     # inc r9
        j = e.jmp_ph(); e.patch_jump(j, L1)

        L2 = e.pos()
        e.patch_jump(jz_end1, L2)
        e.b(0x4C, 0x89, 0x8D); e.i32(-16)         # mov [rbp-16], r9

        e.mov_rax_imm(24)
        e.mov_rcx_rax()
        callf("malloc")
        e.b(0x48, 0x89, 0x85); e.i32(-24)         # mov [rbp-24], rax

        e.b(0x48, 0x8B, 0x85); e.i32(-16)         # mov rax, [rbp-16]
        e.cmp_rax_imm8(1)
        ok = e.jcc_ph("ge")
        e.mov_rax_imm(1)
        e.patch_jump(ok, e.pos())
        e.shl_rax_3()
        e.mov_rcx_rax()
        callf("malloc")
        e.b(0x48, 0x89, 0x85); e.i32(-32)         # mov [rbp-32], rax

        e.b(0x4C, 0x8B, 0x95); e.i32(-24)         # mov r10, [rbp-24]
        e.b(0x48, 0x8B, 0x85); e.i32(-16)         # mov rax, [rbp-16]
        e.b(0x49, 0x89, 0x02)                     # mov [r10], rax
        e.b(0x49, 0x89, 0x42, 0x08)               # mov [r10+8], rax
        e.b(0x48, 0x8B, 0x85); e.i32(-32)
        e.b(0x49, 0x89, 0x42, 0x10)               # mov [r10+16], rax

        e.b(0x48, 0x8B, 0x85); e.i32(-8)          # rax = s
        e.b(0x49, 0x89, 0xC0)                     # mov r8, rax
        e.mov_rax_imm(0)
        e.b(0x48, 0x89, 0x85); e.i32(-64)         # index = 0

        F1 = e.pos()
        e.b(0x41, 0x0F, 0xB6, 0x00)               # movzx eax, byte [r8]
        e.b(0x85, 0xC0)
        jf_done = e.jcc_ph("e")
        e.b(0x83, 0xF8, 0x20)
        jf_tok = e.jcc_ph("g")
        e.b(0x49, 0xFF, 0xC0)
        j = e.jmp_ph(); e.patch_jump(j, F1)

        F3 = e.pos()
        e.patch_jump(jf_tok, F3)
        e.b(0x4C, 0x89, 0x85); e.i32(-48)         # start = r8
        F4 = e.pos()
        e.b(0x41, 0x0F, 0xB6, 0x00)               # movzx eax, byte [r8]
        e.b(0x85, 0xC0)
        jf_f5a = e.jcc_ph("e")
        e.b(0x83, 0xF8, 0x20)
        jf_f5b = e.jcc_ph("le")
        e.b(0x49, 0xFF, 0xC0)                     # inc r8
        j = e.jmp_ph(); e.patch_jump(j, F4)
        F5 = e.pos()
        e.patch_jump(jf_f5a, F5)
        e.patch_jump(jf_f5b, F5)

        e.b(0x4C, 0x89, 0x85); e.i32(-80)         # 保存 r8（malloc/memcpy 会破坏）
        e.b(0x4C, 0x89, 0xC0)                     # mov rax, r8
        e.b(0x48, 0x2B, 0x85); e.i32(-48)         # sub rax, [rbp-48]
        e.b(0x48, 0x89, 0x85); e.i32(-56)         # len
        e.add_rax_imm8(1)
        e.mov_rcx_rax()
        callf("malloc")
        e.b(0x48, 0x89, 0x85); e.i32(-72)         # token

        e.mov_rcx_rax()
        e.b(0x48, 0x8B, 0x95); e.i32(-48)         # rdx = start
        e.b(0x4C, 0x8B, 0x85); e.i32(-56)         # r8 = len
        callf("memcpy")

        e.b(0x48, 0x8B, 0x85); e.i32(-72)         # rax = token
        e.b(0x48, 0x8B, 0x8D); e.i32(-56)         # rcx = len
        e.b(0xC6, 0x04, 0x08, 0x00)               # mov byte [rax+rcx], 0

        e.b(0x48, 0x8B, 0x95); e.i32(-32)         # rdx = data
        e.b(0x48, 0x8B, 0x8D); e.i32(-64)         # rcx = index
        e.b(0x48, 0x8B, 0x85); e.i32(-72)         # rax = token
        e.b(0x48, 0x89, 0x04, 0xCA)               # mov [rdx+rcx*8], rax
        e.b(0x48, 0xFF, 0x85); e.i32(-64)         # inc qword [rbp-64]
        e.b(0x4C, 0x8B, 0x85); e.i32(-80)         # 恢复 r8
        j = e.jmp_ph(); e.patch_jump(j, F1)

        DONE = e.pos()
        e.patch_jump(jf_done, DONE)
        e.b(0x48, 0x8B, 0x85); e.i32(-24)         # rax = struct
        e.add_rsp(128)
        e.pop_rbp()
        e.ret()

    # --- 运行时函数：input_all() -> char* ---
    def emit_input_all(self, e):
        self.inputall_ref[0] = e.pos()
        size = 32 * 1024 * 1024

        def callf(name):
            e.b(0x49, 0xBB)
            p = e.pos()
            e.i64(0)
            e.patches.append((p, "func", name))
            e.call_r11()

        e.push_rbp()
        e.mov_rbp_rsp()
        e.sub_rsp(64)

        e.mov_rax_imm(size)
        e.mov_rcx_rax()
        callf("malloc")
        e.b(0x48, 0x89, 0x85); e.i32(-8)          # buf

        e.b(0x31, 0xC9)                            # xor ecx, ecx  (fd 0)
        e.b(0x48, 0x8B, 0x95); e.i32(-8)           # rdx = buf
        e.mov_r8_imm(size)
        callf("_read")

        e.b(0x48, 0x8B, 0x95); e.i32(-8)           # rdx = buf
        e.b(0xC6, 0x04, 0x02, 0x00)                # mov byte [rdx+rax], 0
        e.b(0x48, 0x89, 0xD0)                      # mov rax, rdx
        e.add_rsp(64)
        e.pop_rbp()
        e.ret()

    def collect(self, stmts):
        for s in stmts:
            k = s[0]
            if k == "decl":
                _, typ, name, expr, line = s
                self.slot(name)
                if typ == "ptr":
                    tt = self.expr_type(expr)
                    self.vartypes[name] = tt if isinstance(tt, tuple) and tt[0] == "ptr" else ("ptr", "int")
                else:
                    self.vartypes[name] = "int" if typ == "bool" else typ
            elif k in ("assign", "aug"):
                self.slot(s[1])
            elif k == "block":
                self.collect(s[1])
            elif k == "if":
                self.collect(s[2])
                if s[3]:
                    self.collect(s[3])
            elif k == "for":
                self.slot(s[1])
                self.vartypes[s[1]] = "int"
                if s[2]:
                    self.slot(s[2])
                self.for_ub[id(s)] = self.new_slot()
                self.collect(s[6])
            elif k == "mount":
                _, path, pattern, flags, target, line = s
                self.slot(target)
                self.vartypes[target] = ("list", "file")
            elif k == "grid":
                _, base, name, dims, line = s
                self.slot(name)
                self.vartypes[name] = None
            elif k == "sc":
                _, desc, mats, typ, name, role, line, kind, lang, each, _alias, _fresh = s
                if name:
                    self.slot(name)
                    self.vartypes[name] = typ

    # --- 调用运行时 ---
    def mov_rcx_imm(self, v): self.b(0x48, 0xB9); self.i64(v)

    def call_host(self):
        """调用宿主函数指针：算的归机器码，联网的归宿主"""
        e = self.e
        e.b(0x49, 0xBB)                    # mov r11, imm64
        p = e.pos()
        e.i64(0)
        e.patches.append((p, "host", None))
        e.call_r11()

    def call_rt(self, name):
        e = self.e
        p = e.pos()
        e.mov_r11_imm(0)
        e.patches.append((p + 2, "func", name))
        e.call_r11()

    def call_code(self, ref):
        e = self.e
        e.b(0x49, 0xBB)                    # mov r11, imm64
        p = e.pos()
        e.i64(0)
        e.patches.append((p, "code", ref))
        e.call_r11()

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
            t = self.vartypes.get(name, "int")
            # 右边表达式的临时槽从 4 开始，避开下面存的旧值（temp0/1/2）
            if isinstance(t, tuple):
                tl = self.temp(0)
                tv = self.temp(1)
                e.load_rax(self.slots[name])
                e.store_rax(tl)
                self.expr(expr, 4)
                e.store_rax(tv)
                e.load_rbx(tl)
                self.emit_append(tv)
                return
            e.load_rax(self.slots[name])
            e.store_rax(self.temp(0))
            self.expr(expr, 4)
            if t == "string":
                e.store_rax(self.temp(1))
                self.emit_concat(self.temp(0), self.temp(1), 2)
            else:
                e.mov_rbx_rax()
                e.load_rax(self.temp(0))
                e.add_rax_rbx()
            e.store_rax(self.slots[name])
            return

        if k == "expr_stmt":
            call = s[1]
            if call[0] == "call" and call[1] == "setptr":
                args = call[2]
                if len(args) != 2:
                    raise CodeGenError("setptr 需要 2 个参数")
                pt = self.expr_type(args[0])
                if not (isinstance(pt, tuple) and pt[0] == "ptr"):
                    raise CodeGenError(
                        "setptr 第一个参数需要指针（只支持标量变量指针），请用 jolt 运行")
                target = pt[1]
                vt = self.expr_type(args[1])
                ok = (target == vt or (target in ("int", "bool") and vt in ("int", "bool"))
                      or (target == "float" and vt in ("int", "float")))
                if not ok:
                    raise CodeGenError(
                        "setptr 类型不匹配：%s 位置不能写 %s，请用 jolt 运行" % (target, vt))
                ta = self.temp(0)
                self.expr(args[0], 1)
                e.store_rax(ta)
                self.expr(args[1], 1)
                if target == "float" and vt == "int":
                    e.cvtsi2sd_xmm0()
                    e.movq_rax_xmm0()
                e.load_rbx(ta)
                e.st_ptr_rbx()
                return
            raise CodeGenError("编译器暂不支持把函数调用单独成句，请用 jolt 运行")

        if k == "index_set":
            _, name, idxs, expr, line = s
            if len(idxs) != 1:
                raise CodeGenError("暂不支持多维下标赋值")
            tm = self.temp(0)
            ti = self.temp(1)
            tv = self.temp(2)
            if self.vartypes.get(name) == "map":
                e.load_rax(self.slots[name])
                e.store_rax(tm)
                self.expr(idxs[0], 4)
                e.store_rax(ti)
                self.expr(expr, 4)
                e.store_rax(tv)
                e.load_rcx(tm)
                e.load_rdx(ti)
                e.load_r8(tv)
                self.call_code(self.mapset_ref)
                return
            e.load_rax(self.slots[name])
            e.store_rax(tm)
            self.expr(idxs[0], 4)
            e.store_rax(ti)
            self.expr(expr, 4)
            e.store_rax(tv)
            self.emit_index_store(tm, ti, tv)
            return

        if k == "put_screen":
            t = self.expr_type(s[1])
            self.expr(s[1])
            if t == "bool":
                self.emit_bool_to_str()
            elif t == "float":
                e.mov_rcx_rax()
                self.call_code(self.dtoa_ref)
            e.mov_rdx_rax()
            fmt = self.fmt_str if t in ("string", "bool", "float") else self.fmt_int
            p = e.pos()
            e.mov_rcx_imm(0)
            e.patches.append((p + 2, "data", fmt))
            e.xor_eax_eax()
            self.call_rt("printf")
            return

        if k == "grid":
            raise CodeGenError(
                "编译器暂不支持定长多维数组（int a[N][M]），这个脚本请用解释器 jolt 运行")

        if k == "mount":
            _, path, pattern, flags, target, line = s
            st = self.build_mount(path, pattern, flags, line)
            e.mov_rax_imm_patch("data", st)
            e.store_rax(self.slots[target])
            return

        if k == "sc":
            _, desc, mats, typ, name, role, line, kind, lang, each, _alias, _fresh = s
            if each:
                raise CodeGenError("编译器暂不支持 sc each，请用解释器")
            if isinstance(typ, tuple):
                raise CodeGenError("编译器暂不支持 enum / list 输出，请用解释器")
            site_id = len(self.sc_sites)
            self.sc_sites.append({"desc": desc, "typ": typ, "role": role,
                                  "kind": kind, "n": len(mats)})
            tarr = self.temp(0)
            n = len(mats)

            e.mov_rax_imm(8 * max(n, 1))
            e.mov_rcx_rax()
            self.call_rt("malloc")
            e.store_rax(tarr)

            for i, m in enumerate(mats):
                self.expr(m, 4)
                e.load_rbx(tarr)
                e.b(0x48, 0x89, 0x43, 8 * i)     # mov [rbx+8i], rax

            e.mov_rcx_imm(site_id)
            e.load_rdx(tarr)
            e.mov_r8_imm(n)
            self.call_host()

            # 宿主的返回值是文本，按类型转回机器码的值
            if typ == "int":
                e.mov_rcx_rax()
                self.call_rt("strtoll")
            elif typ == "float":
                e.mov_rcx_rax()
                self.call_rt("atof")
            elif typ == "bool":
                e.b(0x80, 0x38, 0x31)             # cmp byte [rax], '1'
                e.setcc_al("e")
                e.movzx_eax_al()
            if name:
                e.store_rax(self.slots[name])
            return

        if k == "put_file":
            _, expr, target_e, mode, line = s
            tp = self.temp(0)
            tv = self.temp(1)
            self.expr(target_e, 4)
            e.store_rax(tp)
            self.expr(expr, 4)
            e.store_rax(tv)
            e.load_rcx(tp)
            e.load_rdx(tv)
            e.mov_rax_imm(1 if mode == "append" else 0)
            e.mov_r8_rax()
            self.call_code(self.writefile_ref)
            return

        if k == "commit":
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
                raise CodeGenError("暂不支持并行 for")

            if e1[0] == "range":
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
                jend = e.jcc_ph("g")

                self.loop_stack.append({"conts": [], "breaks": []})
                self.stmt(("block", body, line))
                frame = self.loop_stack.pop()

                cont_pos = e.pos()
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

            # 遍历列表（含 mount_dir 挂载出来的文件数组）
            et = self.expr_type(e1)
            if isinstance(et, tuple):
                self.vartypes[n1] = et[1]
            else:
                self.vartypes[n1] = "int"
            depth = len(self.loop_stack)
            tlist = self.temp(20 + depth * 2)
            tidx = self.temp(21 + depth * 2)
            self.expr(e1, 0)
            e.store_rax(tlist)
            e.mov_rax_imm(0)
            e.store_rax(tidx)

            top = e.pos()
            e.load_rbx(tlist)
            e.ld_rax_rbx(0)                          # len
            e.load_rbx(tidx)
            e.cmp_rax_rbx()
            jend = e.jcc_ph("le")                    # len <= idx -> 结束
            e.load_rbx(tlist)
            e.ld_rcx_rbx(16)                         # data
            e.load_rdx(tidx)
            e.ld_rax_rcx_rdx8()                      # 元素
            e.store_rax(self.slots[n1])

            self.loop_stack.append({"conts": [], "breaks": []})
            self.stmt(("block", body, line))
            frame = self.loop_stack.pop()

            cont_pos = e.pos()
            for at in frame["conts"]:
                e.patch_jump(at, cont_pos)

            e.load_rax(tidx)
            e.inc_rax()
            e.store_rax(tidx)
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

        if k == "beacon":
            raise CodeGenError(guide_unsupported("beacon"))

        if k == "continue":
            if not self.loop_stack:
                raise CodeGenError("continue 不在循环内")
            self.loop_stack[-1]["conts"].append(e.jmp_ph())
            return

        raise CodeGenError(f"未实现的语句: {k}")

    # --- 类型推断 ---
    def expr_type(self, x):
        k = x[0]
        if k == "num":
            return "float" if isinstance(x[1], float) else "int"
        if k == "str":
            return "string"
        if k == "bool":
            return "bool"
        if k == "var":
            return self.vartypes.get(x[1], "int")
        if k == "neg":
            return "float" if self.expr_type(x[1]) == "float" else "int"
        if k == "cmp":
            return "bool"
        if k in ("not", "and", "or"):
            return "bool"
        if k == "bin":
            op = x[1]
            if op == "+":
                if self.expr_type(x[2]) == "string" or self.expr_type(x[3]) == "string":
                    return "string"
            if "float" in (self.expr_type(x[2]), self.expr_type(x[3])):
                return "float"
            return "int"
        if k == "call":
            name = x[1]
            if name == "str":
                return "string"
            if name == "read":
                return "string"
            if name == "count":
                return "int"
            if name == "trim":
                return "string"
            if name in ("upper", "lower"):
                return "string"
            if name == "replace":
                return "string"
            if name == "join":
                return "string"
            if name == "split":
                return ("list", "string")
            if name == "sum":
                return "int"
            if name in ("min", "max"):
                args = x[2]
                if len(args) == 2:
                    if "float" in (self.expr_type(args[0]), self.expr_type(args[1])):
                        return "float"
                    return "int"
                if len(args) == 1:
                    t = self.expr_type(args[0])
                    if isinstance(t, tuple) and t[1] == "float":
                        return "float"
                return "int"
            if name == "avg":
                return "float"
            if name == "pad":
                return "string"
            if name in ("round", "floor", "ceil"):
                return "int"
            if name == "abs":
                return self.expr_type(x[2][0])
            if name == "sqrt":
                return "float"
            if name in ("startswith", "endswith", "has"):
                return "bool"
            if name == "input_all":
                return "string"
            if name == "split_ws":
                return ("list", "string")
            if name == "sort":
                return self.expr_type(x[2][0])
            return "int"
        if k == "addr":
            inner = x[1]
            if inner[0] == "var":
                return ("ptr", self.vartypes.get(inner[1], "int"))
            if inner[0] == "index":
                bt = self.expr_type(inner[1])
                if isinstance(bt, tuple) and bt[0] == "list":
                    return ("ptr", bt[1])
            return ("ptr", "int")
        if k == "deref":
            t = self.expr_type(x[1])
            if isinstance(t, tuple) and t[0] == "ptr":
                return t[1]
            return "int"
        if k == "listlit":
            elem = "int"
            for item in x[1]:
                t = self.expr_type(item)
                if t == "string":
                    return ("list", "string")
                if t == "float":
                    elem = "float"
            return ("list", elem)
        if k == "dictlit":
            return "map"
        if k == "wild":
            return self.expr_type(x[1])
        if k == "field":
            return "int" if x[2] in ("size", "idx") else "string"
        if k == "index":
            bt = self.expr_type(x[1])
            if bt == "map":
                return "int"
            if isinstance(bt, tuple):
                return bt[1]
            return "int"
        return "int"

    # --- 字符串拼接：a ++ b 放在 temp(a)、temp(b)，结果在 rax ---
    def emit_concat(self, ta, tb, d):
        e = self.e
        tlen = self.temp(d)

        e.load_rax(ta)
        e.mov_rcx_rax()
        self.call_rt("strlen")
        e.store_rax(tlen)

        e.load_rax(tb)
        e.mov_rcx_rax()
        self.call_rt("strlen")

        e.mov_rbx_rax()
        e.load_rax(tlen)
        e.add_rax_rbx()
        e.add_rax_imm8(1)
        e.mov_rcx_rax()
        self.call_rt("malloc")
        e.mov_rbx_rax()

        e.mov_rcx_rbx()
        e.load_rdx(ta)
        self.call_rt("strcpy")

        e.mov_rcx_rbx()
        e.load_rdx(tb)
        self.call_rt("strcat")

        e.mov_rax_rbx()

    # bool（0/1 在 rax）转成 "true"/"false" 的 char* 放回 rax
    def emit_bool_to_str(self):
        e = self.e
        e.test_rax_rax()
        jz = e.jcc_ph("e")
        e.mov_rax_imm_patch("data", self.cstr_true)
        jend = e.jmp_ph()
        e.patch_jump(jz, e.pos())
        e.mov_rax_imm_patch("data", self.cstr_false)
        e.patch_jump(jend, e.pos())

    # --- 取整：double 在 xmm0/rax，整数结果放回 rax ---
    def emit_floor_xmm0(self):
        """xmm0 里是原值；floor 放回 rax。

        先截断，再和原值比一次：截断值比原值大就减一。
        比的是 double 而不是整数，所以负数也对（-2.7 截断成 -2，比原值大，减成 -3）。
        |x| >= 2^63 时截断值溢出成 0x8000000000000000，这是 64 位整数的上限，不另做处理。
        """
        e = self.e
        e.movsd_xmm1_xmm0()                # xmm1 = 原值
        e.cvttsd2si_rax()                  # rax = 截断值
        e.cvtsi2sd_xmm0()                  # xmm0 = (double)截断值
        e.comisd_xmm0_xmm1()               # 截断值 ? 原值
        j_ok = e.jcc_ph("be")              # 截断值 <= 原值 → 它就是 floor
        e.dec_rax()
        e.patch_jump(j_ok, e.pos())

    def emit_ceil_xmm0(self):
        """xmm0 里是原值；ceil 放回 rax（和 floor 反一个方向）"""
        e = self.e
        e.movsd_xmm1_xmm0()
        e.cvttsd2si_rax()
        e.cvtsi2sd_xmm0()
        e.comisd_xmm0_xmm1()               # 截断值 ? 原值
        j_ok = e.jcc_ph("ae")              # 截断值 >= 原值 → 它就是 ceil
        e.inc_rax()
        e.patch_jump(j_ok, e.pos())

    def emit_round_to_int(self, name):
        """round / floor / ceil：double 位模式在 rax，整数结果放回 rax。

        round 的算法和解释器逐字一致：正数 floor(x + 0.5)，负数 -(floor(-x + 0.5))。
        这样连 0.49999999999999994 这种「加 0.5 就进位」的边角行为和解释器相同。
        """
        e = self.e
        e.movq_xmm0_rax()                  # xmm0 = 原值
        if name == "floor":
            self.emit_floor_xmm0()
            return
        if name == "ceil":
            self.emit_ceil_xmm0()
            return
        # round
        e.test_rax_rax()                   # double 的最高位就是符号位
        j_neg = e.jcc_ph("s")
        e.mov_rax_imm(HALF_BITS)
        e.movq_xmm1_rax()
        e.fop("+")                         # xmm0 = x + 0.5
        self.emit_floor_xmm0()
        j_end = e.jmp_ph()
        e.patch_jump(j_neg, e.pos())
        e.mov_rcx_imm(SIGN_BIT)
        e.xor_rax_rcx()                    # rax = -x 的位模式
        e.movq_xmm0_rax()
        e.mov_rax_imm(HALF_BITS)
        e.movq_xmm1_rax()
        e.fop("+")                         # xmm0 = -x + 0.5
        self.emit_floor_xmm0()
        e.neg_rax()
        e.patch_jump(j_end, e.pos())

    # --- 列表运行时 ---
    def emit_new_list(self, d, cap=8):
        e = self.e
        e.mov_rax_imm(24)
        e.mov_rcx_rax()
        self.call_rt("malloc")
        e.store_rax(self.temp(d))
        e.mov_rax_imm(8 * cap)
        e.mov_rcx_rax()
        self.call_rt("malloc")
        e.load_rbx(self.temp(d))
        e.st_rax_rbx(16)
        e.mov_rax_imm(cap)
        e.st_rax_rbx(8)
        e.mov_rax_imm(0)
        e.st_rax_rbx(0)
        e.mov_rax_rbx()

    def emit_append(self, val_disp):
        """rbx = 列表指针，待追加的值在 [val_disp]"""
        e = self.e
        e.ld_rcx_rbx(0)
        e.ld_rdx_rbx(8)
        e.cmp_rcx_rdx()
        jstore = e.jcc_ph("ne")
        e.ld_rdx_rbx(8)
        e.mov_rax_rdx()
        e.shl_rax_1()
        e.st_rax_rbx(8)
        e.mov_rdx_rax()
        e.shl_rdx_3()
        e.ld_rcx_rbx(16)
        self.call_rt("realloc")
        e.st_rax_rbx(16)
        e.patch_jump(jstore, e.pos())
        e.ld_rcx_rbx(16)
        e.ld_rdx_rbx(0)
        e.load_rax(val_disp)
        e.st_rax_rcx_rdx8()
        e.inc_qword_rbx()

    def emit_bounds_check(self):
        """rax 里是 1 基下标，rbx 是列表；越界就打印并退出，而不是段错误"""
        e = self.e
        e.cmp_rax_imm8(0)
        j_le = e.jcc_ph("le")            # idx <= 0
        e.mov_rdx_rax()
        e.ld_rcx_rbx(0)                  # rcx = len
        e.cmp_rcx_rdx()
        j_lt = e.jcc_ph("l")             # len < idx
        j_ok = e.jmp_ph()

        # 出错分支
        here = e.pos()
        e.patch_jump(j_le, here)
        e.patch_jump(j_lt, here)
        q = e.pos()
        e.mov_rcx_imm(0)
        e.patches.append((q + 2, "data", self.err_oob))
        e.xor_eax_eax()
        self.call_rt("printf")
        e.mov_rcx_imm(1)
        self.call_rt("exit")

        e.patch_jump(j_ok, e.pos())

    def emit_index(self, base_disp, idx_disp):
        e = self.e
        e.load_rbx(base_disp)
        e.load_rax(idx_disp)
        self.emit_bounds_check()
        e.mov_rax_rdx()
        e.add_rax_imm8(-1)
        e.mov_rdx_rax()
        e.ld_rcx_rbx(16)
        e.ld_rax_rcx_rdx8()

    def emit_index_store(self, base_disp, idx_disp, val_disp):
        e = self.e
        e.load_rbx(base_disp)
        e.load_rax(idx_disp)
        self.emit_bounds_check()
        e.mov_rax_rdx()
        e.add_rax_imm8(-1)
        e.mov_rdx_rax()
        e.ld_rcx_rbx(16)
        e.load_rax(val_disp)
        e.st_rax_rcx_rdx8()

    def emit_sort(self, d, src_disp):
        """返回一份升序的新列表（原列表不动）"""
        e = self.e
        to, tn, tc, tnew = (self.temp(d + 1), self.temp(d + 2),
                            self.temp(d + 3), self.temp(d + 4))
        e.load_rax(src_disp)
        e.store_rax(to)
        e.load_rbx(src_disp)
        e.ld_rcx_rbx(0)
        e.mov_rax_rcx()
        e.store_rax(tn)

        e.load_rax(tn)
        e.cmp_rax_imm8(1)
        ok = e.jcc_ph("ge")
        e.mov_rax_imm(1)
        e.patch_jump(ok, e.pos())
        e.store_rax(tc)

        e.mov_rax_imm(24)
        e.mov_rcx_rax()
        self.call_rt("malloc")
        e.store_rax(tnew)

        e.load_rax(tc)
        e.shl_rax_3()
        e.mov_rcx_rax()
        self.call_rt("malloc")
        e.load_rbx(tnew)
        e.st_rax_rbx(16)
        e.load_rax(tc)
        e.st_rax_rbx(8)
        e.load_rax(tn)
        e.st_rax_rbx(0)

        e.load_rbx(tnew)
        e.ld_rcx_rbx(16)
        e.load_rbx(to)
        e.ld_rdx_rbx(16)
        e.load_rax(tn)
        e.shl_rax_3()
        e.mov_r8_rax()
        self.call_rt("memcpy")

        e.load_rbx(tnew)
        e.ld_rcx_rbx(16)
        e.load_rax(tn)
        e.mov_rdx_rax()
        e.mov_r8_imm(8)
        e.mov_r9_imm_patch("code", self.cmp_ref)
        self.call_rt("qsort")

        e.load_rax(tnew)

    def emit_map_new(self, d):
        e = self.e
        tstruct = self.temp(d)
        tkeys = self.temp(d + 1)
        size = 8 * self.MAP_CAP

        e.mov_rax_imm(24)
        e.mov_rcx_rax()
        self.call_rt("malloc")
        e.store_rax(tstruct)

        e.mov_rax_imm(size)
        e.mov_rcx_rax()
        self.call_rt("malloc")
        e.store_rax(tkeys)

        e.mov_rcx_rax()
        e.b(0x48, 0x31, 0xD2)                  # xor rdx, rdx
        e.mov_r8_imm(size)
        self.call_rt("memset")

        e.load_rbx(tstruct)
        e.load_rax(tkeys)
        e.st_rax_rbx(8)                        # keys

        e.mov_rax_imm(size)
        e.mov_rcx_rax()
        self.call_rt("malloc")
        e.load_rbx(tstruct)
        e.st_rax_rbx(16)                       # vals

        e.mov_rax_imm(self.MAP_CAP)
        e.st_rax_rbx(0)                        # cap
        e.mov_rax_rbx()

    # --- 挂载：编译期扫描目录，把文件表和内容嵌进数据段 ---
    def build_mount(self, path, pattern, flags, line):
        e = self.e
        base = self.script_dir
        p = path if os.path.isabs(path) else os.path.join(base, path)
        if not os.path.isdir(p):
            raise CodeGenError(f"目录不存在: {path}")

        recursive = "recursive" in flags
        files = []
        if recursive:
            for root, dirs, names in os.walk(p):
                dirs.sort()
                for nm in names:
                    if fnmatch.fnmatch(nm, pattern):
                        files.append(os.path.join(root, nm))
        else:
            for nm in sorted(os.listdir(p)):
                full = os.path.join(p, nm)
                if os.path.isfile(full) and fnmatch.fnmatch(nm, pattern):
                    files.append(full)

        info = []
        for full in files:
            nm = os.path.basename(full)
            ext = os.path.splitext(nm)[1]
            try:
                with open(full, "r", encoding="utf-8", newline="") as fh:
                    text = fh.read()
            except (UnicodeDecodeError, OSError):
                text = ""
            info.append((full, nm, ext, os.path.getsize(full), text))

        off_path = [e.data_cstr(i[0]) for i in info]
        off_name = [e.data_cstr(i[1]) for i in info]
        off_ext = [e.data_cstr(i[2]) for i in info]
        off_text = [e.data_cstr(i[4]) for i in info]

        recs = []
        for k, (_full, _nm, _ext, size, _text) in enumerate(info):
            r = len(e.data)
            e.add_qword_ref(off_path[k])
            e.add_qword_ref(off_name[k])
            e.add_qword_ref(off_ext[k])
            e.add_qword(size)
            e.add_qword_ref(off_text[k])
            e.add_qword(k + 1)
            recs.append(r)

        arr = len(e.data)
        for r in recs:
            e.add_qword_ref(r)

        st = len(e.data)
        e.add_qword(len(recs))
        e.add_qword(len(recs))
        e.add_qword_ref(arr)
        return st

    # --- 表达式 ---
    def expr(self, x, d=0):
        e = self.e
        k = x[0]

        if k == "num":
            v = x[1]
            if isinstance(v, float):
                bits = struct.unpack("<Q", struct.pack("<d", v))[0]
                e.mov_rax_imm(bits)
            else:
                e.mov_rax_imm(v)
            return

        if k == "bool":
            e.mov_rax_imm(1 if x[1] else 0)
            return

        if k == "str":
            off = e.data_cstr(x[1])
            e.mov_rax_imm_patch("data", off)
            return

        if k == "bin":
            op = x[1]
            t = self.expr_type(x)
            if t == "float":
                # 两边都先转成 double 的位模式存进栈，再搬进 xmm 运算
                self.expr(x[2], d)
                if self.expr_type(x[2]) == "int":
                    e.cvtsi2sd_xmm0()
                else:
                    e.movq_xmm0_rax()
                e.movq_rax_xmm0()
                e.store_rax(self.temp(d))
                self.expr(x[3], d + 1)
                if self.expr_type(x[3]) == "int":
                    e.cvtsi2sd_xmm0()
                else:
                    e.movq_xmm0_rax()
                e.movq_rax_xmm0()
                e.store_rax(self.temp(d + 1))
                e.load_rax(self.temp(d))
                e.movq_xmm0_rax()
                e.load_rax(self.temp(d + 1))
                e.movq_xmm1_rax()
                e.fop(op)
                e.movq_rax_xmm0()
                return
            self.expr(x[2], d)
            if self.expr_type(x[2]) == "bool":
                self.emit_bool_to_str()
            e.store_rax(self.temp(d))
            self.expr(x[3], d + 1)
            if op == "+" and t == "string":
                if self.expr_type(x[3]) == "bool":
                    self.emit_bool_to_str()
                e.store_rax(self.temp(d + 1))
                self.emit_concat(self.temp(d), self.temp(d + 1), d + 2)
                return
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
            elif op == "<<":
                e.mov_rcx_rbx()
                e.b(0x48, 0xD3, 0xE0)      # shl rax, cl
            elif op == ">>":
                e.mov_rcx_rbx()
                e.b(0x48, 0xD3, 0xF8)      # sar rax, cl
            else:
                raise CodeGenError(f"不支持的运算符 {op}")
            return

        if k == "neg":
            t = self.expr_type(x[1])
            self.expr(x[1], d)
            if t == "float":
                # 浮点取负是翻符号位，不是补码取负（补码会毁掉位模式）
                e.mov_rcx_imm(SIGN_BIT)
                e.xor_rax_rcx()
            else:
                e.neg_rax()
            return

        if k == "var":
            name = x[1]
            if name not in self.slots:
                raise CodeGenError(f"未声明变量 {name}")
            e.load_rax(self.slots[name])
            return

        if k == "addr":
            inner = x[1]
            if inner[0] == "var":
                name = inner[1]
                if name not in self.slots:
                    raise CodeGenError(f"未声明变量 {name}")
                e.lea_rax(self.slots[name])
                return
            raise CodeGenError(
                "编译器暂不支持容器元素取址（&xs[i]），只支持标量变量指针。\n"
                "  请用解释器运行：jolt 你的脚本.jol")

        if k == "deref":
            t = self.expr_type(x[1])
            if not (isinstance(t, tuple) and t[0] == "ptr"):
                raise CodeGenError("deref 需要指针，请用 jolt 运行")
            self.expr(x[1], d)
            e.ld_rax_ptr()
            return

        if k == "cmp":
            op = x[1]
            ta = self.expr_type(x[2])
            tb = self.expr_type(x[3])
            self.expr(x[2], d)
            e.store_rax(self.temp(d))
            self.expr(x[3], d + 1)
            if ta == "string" and tb == "string":
                if op not in ("==", "!="):
                    raise CodeGenError("字符串只支持 == / !=")
                e.mov_rbx_rax()
                e.load_rax(self.temp(d))
                e.mov_rcx_rax()
                e.mov_rdx_rbx()
                self.call_rt("strcmp")
                e.b(0x83, 0xF8, 0x00)          # cmp eax, 0
                e.setcc_al(CMP_CC[op])
                e.movzx_eax_al()
                return
            if "float" in (ta, tb):
                # 浮点不能比位模式，必须走 comisd
                e.store_rax(self.temp(d + 1))
                e.load_rax(self.temp(d))
                if ta == "int":
                    e.cvtsi2sd_xmm0()
                else:
                    e.movq_xmm0_rax()
                e.load_rax(self.temp(d + 1))
                if tb == "int":
                    e.cvtsi2sd_xmm1()
                else:
                    e.movq_xmm1_rax()
                e.comisd_xmm0_xmm1()
                e.setcc_al({"==": "e", "!=": "ne", ">": "a",
                            "<": "b", ">=": "ae", "<=": "be"}[op])
                e.movzx_eax_al()
                return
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

        if k == "listlit":
            tlist = self.temp(d)
            tval = self.temp(d + 1)
            self.emit_new_list(d)
            e.store_rax(tlist)
            for item in x[1]:
                self.expr(item, d + 2)
                e.store_rax(tval)
                e.load_rbx(tlist)
                self.emit_append(tval)
            e.load_rax(tlist)
            return

        if k == "wild":
            return self.expr(x[1], d)

        if k == "index":
            tb = self.temp(d)
            ti = self.temp(d + 1)
            bt = self.expr_type(x[1])
            if bt == "map":
                self.expr(x[1], d + 2)
                e.store_rax(tb)
                self.expr(x[2], d + 2)
                e.store_rax(ti)
                e.load_rcx(tb)
                e.load_rdx(ti)
                self.call_code(self.mapget_ref)
                return
            self.expr(x[1], d + 2)
            e.store_rax(tb)
            self.expr(x[2], d + 2)
            e.store_rax(ti)
            self.emit_index(tb, ti)
            return

        if k == "field":
            self.expr(x[1], d)
            off = FIELD_OFF.get(x[2])
            if off is None:
                raise CodeGenError(f"未知字段 .{x[2]}")
            e.b(0x48, 0x8B, 0x40, off)               # mov rax, [rax+off]
            return

        if k == "dictlit":
            if x[1]:
                raise CodeGenError("暂不支持非空 map 字面量")
            self.emit_map_new(d)
            return

        if k == "call":
            name = x[1]
            args = x[2]
            if name == "abs":
                self.expr(args[0], d)
                if self.expr_type(args[0]) == "float":
                    e.clear_sign_rax()                   # 清掉符号位就是绝对值
                else:
                    e.cmp_rax_imm8(0)
                    j_ge = e.jcc_ph("ge")
                    e.b(0x48, 0xF7, 0xD8)                # neg rax
                    e.patch_jump(j_ge, e.pos())
                return
            if name == "sqrt":
                self.expr(args[0], d)
                # 浮点在 rax 里（位模式），搬进 xmm 再开方，搬回来
                e.b(0x66, 0x48, 0x0F, 0x6E, 0xC0)        # movq xmm0, rax
                e.b(0xF2, 0x0F, 0x51, 0xC0)              # sqrtsd xmm0, xmm0
                e.b(0x66, 0x48, 0x0F, 0x7E, 0xC0)        # movq rax, xmm0
                return
            if name in ("round", "floor", "ceil"):
                # 整数参数本身就是答案，只有浮点要算
                self.expr(args[0], d)
                if self.expr_type(args[0]) == "float":
                    self.emit_round_to_int(name)
                return
            if name == "sum":
                st = self.expr_type(args[0])
                if isinstance(st, tuple) and st[0] == "list" and st[1] == "float":
                    raise CodeGenError(
                        "编译器暂不支持 sum(list[float])：浮点求和会算错。\n"
                        "  请用解释器运行：jolt 你的脚本.jol")
                self.expr(args[0], d)
                e.mov_rcx_rax()
                self.call_code(self.sum_ref)
                return
            if name in ("min", "max"):
                self.emit_minmax_call(name, args, d)
                return
            if name == "avg":
                self.emit_avg_call(args, d)
                return
            if name == "split":
                ta = self.temp(d)
                tb = self.temp(d + 1)
                self.expr(args[0], d + 2)
                e.store_rax(ta)
                self.expr(args[1], d + 2)
                e.store_rax(tb)
                e.load_rcx(ta)
                e.load_rdx(tb)
                self.call_code(self.split_ref)
                return
            if name == "join":
                ta = self.temp(d)
                tb = self.temp(d + 1)
                self.expr(args[0], d + 4)
                e.store_rax(ta)
                self.expr(args[1], d + 4)
                e.store_rax(tb)
                e.load_rcx(ta)
                e.load_rdx(tb)
                lt = self.expr_type(args[0])
                is_int = not (isinstance(lt, tuple) and lt[1] == "string")
                self.call_code(self.join_int_ref if is_int else self.join_str_ref)
                return
            if name == "replace":
                ta = self.temp(d)
                tb = self.temp(d + 1)
                tc = self.temp(d + 2)
                self.expr(args[0], d + 4)
                e.store_rax(ta)
                self.expr(args[1], d + 4)
                e.store_rax(tb)
                self.expr(args[2], d + 4)
                e.store_rax(tc)
                e.load_rcx(ta)
                e.load_rdx(tb)
                e.load_r8(tc)
                self.call_code(self.replace_ref)
                return
            if name in ("upper", "lower"):
                self.expr(args[0], d)
                e.mov_rcx_rax()
                self.call_code(self.upper_ref if name == "upper" else self.lower_ref)
                return
            if name == "trim":
                self.expr(args[0], d)
                e.mov_rcx_rax()
                self.call_code(self.trim_ref)
                return
            if name == "pad":
                self.emit_pad_call(args, d)
                return
            if name == "count":
                ta = self.temp(d)
                tb = self.temp(d + 1)
                self.expr(args[0], d + 2)
                e.store_rax(ta)
                self.expr(args[1], d + 2)
                e.store_rax(tb)
                e.load_rcx(ta)
                e.load_rdx(tb)
                self.call_code(self.count_ref)
                return
            if name in ("startswith", "endswith"):
                ta = self.temp(d)
                tb = self.temp(d + 1)
                self.expr(args[0], d + 2)
                e.store_rax(ta)
                self.expr(args[1], d + 2)
                e.store_rax(tb)
                e.load_rcx(ta)
                e.load_rdx(tb)
                self.call_code(self.starts_ref if name == "startswith" else self.ends_ref)
                return
            if name == "read":
                self.expr(args[0], d)
                e.mov_rcx_rax()
                self.call_code(self.readfile_ref)
                return
            if name == "has":
                tm = self.temp(d)
                tk = self.temp(d + 1)
                self.expr(args[0], d + 2)
                e.store_rax(tm)
                self.expr(args[1], d + 2)
                e.store_rax(tk)
                e.load_rcx(tm)
                e.load_rdx(tk)
                self.call_code(self.maphas_ref)
                return
            if name == "input_all":
                self.call_code(self.inputall_ref)
                return
            if name == "split_ws":
                self.expr(args[0], d)
                e.mov_rcx_rax()
                self.call_code(self.splitws_ref)
                return
            if name == "sort":
                tsrc = self.temp(d)
                self.expr(args[0], d)
                e.store_rax(tsrc)
                self.emit_sort(d, tsrc)
                return
            if name == "num":
                self.expr(args[0], d)
                e.mov_rcx_rax()
                e.mov_rax_imm(0)
                e.mov_rdx_rax()
                e.mov_rax_imm(10)
                e.b(0x49, 0x89, 0xC0)      # mov r8, rax
                self.call_rt("strtoll")
                return
            if name == "str":
                at = self.expr_type(args[0])
                self.expr(args[0], d)
                if at == "bool":
                    self.emit_bool_to_str()
                    return
                if at == "float":
                    e.mov_rcx_rax()
                    self.call_code(self.dtoa_ref)
                    return
                if at == "string":
                    return          # 字符串原样返回，别当整数 %.lld 格式化
                e.store_rax(self.temp(d))
                e.mov_rax_imm(32)
                e.mov_rcx_rax()
                self.call_rt("malloc")
                e.mov_rbx_rax()
                e.mov_rcx_rbx()
                e.b(0x48, 0xBA)                # mov rdx, imm64
                p = e.pos()
                e.i64(0)
                e.patches.append((p, "data", self.fmt_lld))
                e.load_r8(self.temp(d))
                e.xor_eax_eax()
                self.call_rt("sprintf")
                e.mov_rax_rbx()
                return
            if name == "len":
                at = self.expr_type(args[0])
                self.expr(args[0], d)
                if isinstance(at, tuple):
                    e.mov_rbx_rax()
                    e.ld_rax_rbx(0)
                else:
                    e.mov_rcx_rax()
                    self.call_rt("strlen")
                return
            raise CodeGenError(guide_unsupported(name))

        raise CodeGenError(guide_unsupported(k))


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

# msvcrt 里 64 位整数解析叫 _strtoi64，不是 strtoll
ALIASES = {
    "strtoll": ("_strtoi64", "strtol"),
    "sprintf": ("sprintf", "_sprintf"),
}

FUNCS = {}
for _name in ("printf", "malloc", "free", "strlen", "strcmp",
              "strcpy", "strcat", "sprintf", "strtoll", "memcpy", "realloc",
              "qsort", "_read", "memset",
              "fopen", "fclose", "fseek", "ftell", "fread", "fwrite",
              "strstr", "strncmp", "atof", "exit"):
    _cands = ALIASES.get(_name, (_name,))
    for _cand in _cands:
        try:
            FUNCS[_name] = ctypes.cast(getattr(MSVCRT, _cand), ctypes.c_void_p).value
            break
        except AttributeError:
            continue
    else:
        raise OSError(f"msvcrt 缺少函数: {_name}")


FMT_DOUBLE = None


def make_fmt_double():
    """把 double 的位模式格式化成文本，和解释器的 .15g + 补 .0 对齐"""
    keep = []

    def _cb(bits):
        v = struct.unpack("<d", struct.pack("<Q", bits & 0xFFFFFFFFFFFFFFFF))[0]
        text = format(v, ".15g")
        if "." not in text and "e" not in text and "E" not in text:
            text += ".0"
        buf = ctypes.create_string_buffer(text.encode("utf-8"))
        keep.append(buf)
        return ctypes.addressof(buf)

    return ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_uint64)(_cb)


HOST_KEEP = []
HOST_TYPE = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_int,
                             ctypes.POINTER(ctypes.c_char_p), ctypes.c_int)


def make_host(sites):
    """机器码调到这里，这里再调模型；返回值是文本，由机器码转回类型"""

    def _cb(site_id, parts, n):
        site = sites[site_id]
        materials = []
        for i in range(n):
            raw = parts[i] or b""
            materials.append((site["kind"], raw.decode("utf-8", "replace")))
        try:
            value = jolt.run_sc(site["desc"], materials, site["typ"],
                                site["role"], 0)
            if site["typ"] == "bool":
                text = "1" if value else "0"
            else:
                text = jolt.to_str(value)
        except Exception as ex:
            text = str(ex)
        buf = ctypes.create_string_buffer(text.encode("utf-8"))
        HOST_KEEP.append(buf)
        return ctypes.addressof(buf)

    return HOST_TYPE(_cb)


def compile_and_run(path, dump=False):
    with open(path, "r", encoding="utf-8-sig") as fh:
        src = fh.read()

    ast = jolt.Parser(src, path).program()
    cg = Compiler()
    cg.script_dir = os.path.dirname(os.path.abspath(path))
    cg.compile(ast)

    global FMT_DOUBLE
    FMT_DOUBLE = make_fmt_double()

    # sc 走宿主：机器码只负责把素材指针递过去
    jolt.CACHE_DIR = os.path.join(cg.script_dir, ".jol-cache")
    host = make_host(cg.sc_sites) if cg.sc_sites else None

    code = bytearray(cg.e.code)
    data = bytearray(cg.e.data)
    code_len = len(code)

    if dump:
        head = " ".join(f"{b:02x}" for b in code[:96])
        print(f"code {code_len} bytes  frame {cg.frame}")
        print("  " + head + (" ..." if code_len > 96 else ""))

    total = code_len + len(data)
    buf = KERNEL32.VirtualAlloc(None, total, MEM_COMMIT_RESERVE, PAGE_EXECUTE_READWRITE)
    if not buf:
        raise OSError("VirtualAlloc 失败")

    for at, kind, arg in cg.e.patches:
        if kind == "data":
            value = buf + code_len + arg
        elif kind == "func":
            value = FUNCS[arg]
        elif kind == "code":
            value = buf + arg[0]
        elif kind == "host":
            value = ctypes.cast(host, ctypes.c_void_p).value
        elif kind == "fmt":
            value = ctypes.cast(FMT_DOUBLE, ctypes.c_void_p).value
        else:
            raise AssertionError(kind)
        code[at:at + 8] = int(value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")

    for off, target in cg.e.data_patches:
        value = buf + code_len + target
        data[off:off + 8] = int(value & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")

    ctypes.memmove(buf, bytes(code), code_len)
    if data:
        ctypes.memmove(buf + code_len, bytes(data), len(data))

    fn = ctypes.CFUNCTYPE(ctypes.c_int64)(buf)

    # .jol 里的相对路径按「脚本所在目录」解析，和解释器保持一致
    old_cwd = os.getcwd()
    try:
        os.chdir(os.path.dirname(os.path.abspath(path)))
        return fn()
    finally:
        os.chdir(old_cwd)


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
