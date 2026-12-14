#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jolt v0.1.0 — 最小离线解释器

用法:
    python jolt.py <file.jol>
    python jolt.py --version

v0.1 支持: 声明、表达式、内建函数、if/else、for/where/并行/区间、
           break/continue、mount_dir、put(to screen / path:)、commit、注释。
不支持: sc（不联网）、scw、对象字段（除文件句柄）。

设计: 单文件、零依赖、树遍历求值。
"""

import sys
import os
import re
import json
import time
import math
import ctypes
import hashlib
import fnmatch

import jolt_ai


def hide_own_console():
    """双击启动 GUI 时把控制台藏掉；从终端启动就原样留着——那是用户自己的窗口。

    判据：控制台里的进程**清一色都是自己这个可执行文件**，说明这个控制台是 Explorer
    新建给我们的。只要里面混着 cmd / powershell 之类的壳，就是用户的终端，不能动。

    为什么不能只看「进程数 == 1」：onefile 打包的 exe 是父子两个进程共享同一个控制台，
    所以双击启动时数是 2，恰好和「挂在 cmd 上」撞车。比 exe 文件名才分得开。
    非 Windows、取不到信息、调用失败，都静默跳过——这只是观感优化，不能影响启动。
    """
    if os.name != "nt":
        return
    try:
        k32 = ctypes.windll.kernel32
        buf = (ctypes.c_uint * 64)()
        n = k32.GetConsoleProcessList(buf, 64)
        if n <= 0:
            return
        me = os.path.basename(sys.executable).lower()
        names = []
        for i in range(n):
            h = k32.OpenProcess(0x1000, False, buf[i])      # QUERY_LIMITED_INFORMATION
            if not h:
                names.append(None)
                continue
            try:
                size = ctypes.c_ulong(1024)
                path = ctypes.create_unicode_buffer(1024)
                ok = k32.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size))
                names.append(os.path.basename(path.value).lower() if ok else None)
            finally:
                k32.CloseHandle(h)
        if not names or any(nm != me for nm in names):
            return
        hwnd = k32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)        # SW_HIDE
    except Exception:
        pass



# 动词短名 ↔ 旧长名（旧名继续可用，不破坏已有脚本）
ALIAS = {
    "verb": {"vectorize": "vec", "imagegen": "gen",
             "imageedit": "edit", "repaint": "paint"},
    "builtin": {},
}

MODEL_ALIASES = {}
PROVIDER = jolt_ai.Provider()
HUD = None          # 控制窗注入的监听函数；None 时静默
CACHE_ENABLED = True
CACHE_DIR = None    # 由 main() 按脚本所在目录设置
DRY = False         # --dry-run：只报计划，不调模型
SCRIPT_PATH = ""
SCRIPT_ARGS = []    # 传给脚本的参数（脚本路径之后的部分）
DRY_STATS = {"calls": 0, "cached": 0, "chars": 0, "items": 0, "tokens": 0}


def est_tokens(text):
    """按字符类型粗估 token——中文和英文不能共用一个系数。

    实测（qwen3:8b / Qwen 分词器）：
        203 个汉字 ≈ 145 token（0.71/字）
        312 个英文词符 ≈ 67 token（0.21/字 ≈ 1/4.8）
    旧的 chars // 2 对中文低估 30%，对英文高估一倍多。
    """
    cjk = 0
    for ch in text:
        o = ord(ch)
        if (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF
                or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF):
            cjk += 1
    other = len(text) - cjk
    return int(round(cjk * 0.72 + other / 4.8))



def _cache_key(desc, materials, typ, role, model_tag=""):
    """同一份素材 + 同一句描述符 + 同一个模型 = 同一个键"""
    payload = json.dumps({
        "v": jolt_ai.PROMPT_VERSION,
        "model": model_tag or PROVIDER.model,
        "desc": desc or "",
        "materials": [[k or "", t] for k, t in materials],
        "type": repr(typ),
        "role": role or "",
        "base": PROVIDER.base,
        "offline": PROVIDER.offline,
    }, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _cache_get(key, typ):
    if not (CACHE_ENABLED and CACHE_DIR):
        return None, False
    try:
        with open(os.path.join(CACHE_DIR, key + ".json"), "r", encoding="utf-8") as f:
            value = json.load(f).get("value")
    except (OSError, ValueError):
        return None, False
    # 缓存文件可能被手改坏，读回来也要过一遍类型校验
    try:
        return jolt_ai.coerce(value, typ), True
    except Exception:
        return None, False


def _cache_put(key, desc, value, typ):
    if not (CACHE_ENABLED and CACHE_DIR):
        return
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(os.path.join(CACHE_DIR, key + ".json"), "w",
                  encoding="utf-8", newline="\n") as f:
            json.dump({
                "v": 1, "desc": desc, "type": repr(typ),
                "model": PROVIDER.model,
                "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "value": value,
            }, f, ensure_ascii=False)
    except OSError:
        pass

VERSION = "0.0.7"

# ============================================================
# 错误
# ============================================================

class JoltError(Exception):
    def __init__(self, code, msg, line=0):
        self.code = code
        self.msg = msg
        self.line = line
        text = f"{code} 第{line}行: {msg}" if line else f"{code}: {msg}"
        super().__init__(text)


# ============================================================
# 词法
# ============================================================

TK_NAME = "NAME"
TK_NUM = "NUM"
TK_STR = "STR"
TK_OP = "OP"
TK_UNK = "UNK"
TK_EOF = "EOF"


class Tok:
    __slots__ = ("kind", "val", "line", "col")

    def __init__(self, kind, val, line, col):
        self.kind = kind
        self.val = val
        self.line = line
        self.col = col

    def __repr__(self):
        return f"{self.kind}({self.val!r})@{self.line}"


OPS2 = ("+=", "==", "!=", ">=", "<=", "->", "..", "--", "<<", ">>")
OPS1 = set("+-*/%><()[]{},.=:&|^")


def _unescape(raw):
    """字符串字面量的转义：\\n \\t \\\\ \\" 这四种"""
    if "\\" not in raw:
        return raw
    table = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}
    out = []
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == "\\" and i + 1 < len(raw):
            out.append(table.get(raw[i + 1], raw[i:i + 2]))   # 不认识的转义原样保留
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


class Lexer:
    def __init__(self, src):
        self.src = src
        self.i = 0
        self.n = len(src)
        self.line = 1
        self.col = 1

    def peek(self, k=0):
        j = self.i + k
        return self.src[j] if j < self.n else ""

    def adv(self, k=1):
        for _ in range(k):
            if self.i < self.n:
                if self.src[self.i] == "\n":
                    self.line += 1
                    self.col = 1
                else:
                    self.col += 1
                self.i += 1

    def tokens(self):
        out = []
        while self.i < self.n:
            c = self.peek()
            if c in " \t\r\n":
                self.adv()
                continue
            if c == "/" and self.peek(1) == "/":
                while self.i < self.n and self.peek() != "\n":
                    self.adv()
                continue

            line, col = self.line, self.col

            # r"..."：原样字符串，反斜杠不转义（写 Windows 路径用）
            if c == "r" and self.peek(1) == '"':
                self.adv()
                start = self.i + 1
                self.adv()
                while self.i < self.n and self.peek() != '"':
                    if self.peek() == "\\n":
                        raise JoltError("E0130", "字符串未闭合", line)
                    self.adv()
                if self.peek() != '"':
                    raise JoltError("E0130", "字符串未闭合", line)
                val = self.src[start:self.i]
                self.adv()
                out.append(Tok(TK_STR, val, line, col))
                continue

            if c == '"':
                if self.src.startswith('"""', self.i):
                    self.adv(3)
                    start = self.i
                    j = self.src.find('"""', self.i)
                    if j < 0:
                        raise JoltError("E0130", "提示词字面量未闭合", line)
                    val = self.src[start:j]
                    while self.i < j + 3:
                        self.adv()
                    out.append(Tok(TK_STR, val, line, col))
                    continue
                self.adv()
                start = self.i
                while self.i < self.n and self.peek() != '"':
                    if self.peek() == "\\":
                        self.adv()          # 跳过反斜杠，下一个字符一起吃进来
                        if self.i >= self.n:
                            break
                        self.adv()
                        continue
                    if self.peek() == "\n":
                        raise JoltError("E0130", "字符串未闭合", line)
                    self.adv()
                if self.peek() != '"':
                    raise JoltError("E0130", "字符串未闭合", line)
                raw = self.src[start:self.i]
                val = raw.replace(chr(92) + chr(34), chr(34))   # 只认 " 这一种转义
                self.adv()
                out.append(Tok(TK_STR, val, line, col))
                continue

            if c.isdigit():
                start = self.i
                is_float = False
                while self.peek().isdigit():
                    self.adv()
                # 小数点后必须跟数字才算浮点，这样 `1..10` 不会被误读
                if self.peek() == "." and self.peek(1).isdigit():
                    is_float = True
                    self.adv()
                    while self.peek().isdigit():
                        self.adv()
                text = self.src[start:self.i]
                out.append(Tok(TK_NUM, float(text) if is_float else int(text), line, col))
                continue

            if c.isalpha() or c == "_":
                start = self.i
                while self.peek().isalnum() or self.peek() == "_":
                    self.adv()
                out.append(Tok(TK_NAME, self.src[start:self.i], line, col))
                continue

            two = self.src[self.i:self.i + 2]
            if two in OPS2:
                self.adv(2)
                out.append(Tok(TK_OP, two, line, col))
                continue

            if c in OPS1:
                self.adv()
                out.append(Tok(TK_OP, c, line, col))
                continue

            self.adv()
            out.append(Tok(TK_UNK, c, line, col))

        out.append(Tok(TK_EOF, "", self.line, self.col))
        return out


# ============================================================
# 语法
# ============================================================

def split_mount_args(s):
    """按 ` - ` 切分 mount_dir 参数，但引号内的 ` - ` 不切。"""
    parts = []
    buf = []
    inq = False
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == '"':
            inq = not inq
            buf.append(c)
            i += 1
            continue
        if not inq and s.startswith(" - ", i):
            parts.append("".join(buf).strip())
            buf = []
            i += 3
            continue
        buf.append(c)
        i += 1
    parts.append("".join(buf).strip())
    return parts


def unquote(s):
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1]
    return s


TYPES = {"string", "int", "float", "bool", "file", "list", "object", "map", "ptr"}
LIST_INNER = {"string", "int", "float", "bool", "file", "object", "map", "ptr"}
KINDS = {"wenben", "code", "data", "image", "office", "bin"}


class Parser:
    def __init__(self, src, script_path=None):
        self.src = src
        self.lines = src.split("\n")
        self.toks = Lexer(src).tokens()
        self.p = 0
        self.script_dir = os.path.dirname(os.path.abspath(script_path)) if script_path else "."
        self.macros = {}
        self.include_stack = []
        self.expand_depth = 0

    # --- 基础 ---
    def peek(self, k=0):
        j = self.p + k
        return self.toks[j] if j < len(self.toks) else self.toks[-1]

    def at(self, val):
        t = self.peek()
        # 字符串/数字的值可能恰好等于关键字或运算符，不能算匹配
        if t.kind in (TK_STR, TK_NUM):
            return False
        return t.val == val

    def next(self):
        t = self.toks[self.p]
        if self.p < len(self.toks) - 1:
            self.p += 1
        return t

    def expect(self, val):
        t = self.peek()
        if t.kind in (TK_STR, TK_NUM) or t.val != val:
            raise JoltError("E0101", f"期望 {val!r}，实际 {t.val!r}", t.line)
        return self.next()

    def expect_name(self):
        t = self.peek()
        if t.kind != TK_NAME:
            raise JoltError("E0101", f"期望标识符，实际 {t.val!r}", t.line)
        return self.next()

    # --- 程序 ---
    def program(self):
        stmts = []
        while self.peek().kind != TK_EOF:
            stmts.append(self.statement())
        return stmts

    def block(self):
        line = self.expect("{").line
        stmts = []
        while not self.at("}"):
            if self.peek().kind == TK_EOF:
                raise JoltError("E0101", "块未闭合", line)
            stmts.append(self.statement())
        self.expect("}")
        return stmts

    # --- 头文件与宏 ---
    def parse_header(self):
        while self.peek().kind != TK_EOF:
            t = self.peek()
            v = t.val if t.kind == TK_NAME else None
            if v == "macro":
                self.parse_macro()
            elif v == "include":
                self.next()
                s = self.next()
                if s.kind != TK_STR:
                    raise JoltError("E0101", "include 后面必须跟字符串路径", s.line)
                self.load_header(s.val, s.line)
            else:
                raise JoltError("E0112", f"头文件里只能写 macro / include，实际 {t.val!r}", t.line)

    def parse_macro(self):
        self.expect("macro")
        name = self.expect_name().val
        self.expect("(")
        params = []
        if not self.at(")"):
            params.append(self.macro_param())
            while self.at(","):
                self.next()
                params.append(self.macro_param())
        self.expect(")")
        body = self.block()
        self.macros[name] = (params, body)

    def macro_param(self):
        n = self.expect_name().val
        self.expect(":")
        base = self.expect_name().val
        if base == "list" and self.at("["):
            self.next()
            inner = self.expect_name().val
            self.expect("]")
            t = ("list", inner)
        else:
            t = base
        default = None
        if self.at("="):
            self.next()
            default = self.expr()
        return (n, t, default)

    def resolve_header(self, rel):
        here = os.path.dirname(os.path.abspath(__file__))
        names = [rel] if rel.endswith(".jolh") else [rel + ".jolh", rel]
        cands = []
        for n in names:
            cands.append(os.path.join(self.script_dir, n))
            cands.append(os.path.join(here, "lib", n))
            cands.append(os.path.join(here, n))
        for c in cands:
            if os.path.isfile(c):
                return c
        return None

    def load_header(self, rel, line):
        path = self.resolve_header(rel)
        if path is None:
            raise JoltError("E0111", f"找不到头文件: {rel}", line)
        if path in self.include_stack:
            return
        self.include_stack.append(path)
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                src = fh.read()
        except OSError as ex:
            raise JoltError("E0111", f"读不了头文件 {rel}: {ex}", line)
        sub = Parser(src, path)
        sub.macros = self.macros
        sub.include_stack = self.include_stack
        sub.parse_header()

    def expand_macro(self, name, args, line):
        params, body = self.macros[name]
        if len(args) > len(params):
            raise JoltError(
                "E0110", f"宏 {name} 需要 {len(params)} 个参数，实际 {len(args)}", line)
        filled = []
        for i, p in enumerate(params):
            pname, ptype = p[0], p[1]
            default = p[2] if len(p) > 2 else None
            if i < len(args):
                filled.append(args[i])
            elif default is not None:
                filled.append(default)
            else:
                raise JoltError(
                    "E0110", f"宏 {name} 缺少参数 {pname}（且没有默认值）", line)
        if self.expand_depth > 16:
            raise JoltError("E0113", f"宏展开嵌套过深: {name}", line)
        decls = [("decl", params[i][1], params[i][0], filled[i], line)
                 for i in range(len(params))]
        return ("block", decls + list(body), line)

    # --- sc ---
    # --- 图片动词：vectorize / imagegen / imageedit / repaint ---
    def imageverb_stmt(self):
        line = self.next().line
        fname = ALIAS["verb"].get(self.toks[self.p - 1].val, self.toks[self.p - 1].val)
        self.expect("-")
        args = []
        while not self.at("->") and self.peek().kind != TK_EOF:
            args.append(self.expr())
        self.expect("->")
        # 类型名只是给人看的，结果统一是路径字符串
        if self.peek().kind == TK_NAME:
            self.next()
        name = self.expect_name().val
        return ("declare_call", ("call", fname, args, line), name, line)

    # --- open ---
    def open_stmt(self):
        line = self.next().line
        self.expect("-")
        return ("open", self.expr(), line)

    # --- draw ---
    def draw_stmt(self):
        line = self.next().line
        self.expect("-")
        target = self.expect_name().val
        w = self.expect_name().val
        if w == "scale":
            return ("draw", target, "scale", [self.expr()], line)
        if w == "tune":
            args = [self.expr()]
            for _ in range(3):
                self.expect(",")
                args.append(self.expr())
            return ("draw", target, "tune", args, line)
        if w in ("rotate", "dpi", "filter"):
            return ("draw", target, w, [self.expr()], line)
        if w in ("crop", "blur", "rect"):
            args = [self.expr()]
            for _ in range(3):
                self.expect(",")
                args.append(self.expr())
            extra = []
            while self.at("color") or self.at("width"):
                if self.at("color"):
                    self.next()
                    extra.append(self.expr())
                else:
                    self.next()
                    extra.append(self.expr())
            return ("draw", target, w, args + extra, line)
        if w != "text":
            raise JoltError("E0102", f"draw 不认识的操作: {w}", line)
        text = self.expr()
        self.expect("at")
        x = self.expr()
        self.expect(",")
        y = self.expr()
        size = ("num", 24)
        color = ("str", "white")
        while True:
            if self.at("size"):
                self.next()
                size = self.expr()
            elif self.at("color"):
                self.next()
                color = self.expr()
            else:
                break
        return ("draw", target, "text", [text, x, y, size, color], line)

    # --- act ---
    def act_stmt(self):
        line = self.next().line
        self.expect("-")
        w = self.expect_name().val
        if w == "click":
            x = self.expr()
            self.expect(",")
            y = self.expr()
            return ("act", 1, [x, y], line)
        if w == "type":
            return ("act", 2, [self.expr()], line)
        if w == "key":
            return ("act", 3, [self.expr()], line)
        if w == "wait":
            return ("act", 4, [self.expr()], line)
        if w in ("do", "plan"):
            return ("act", 5, [self.expr()], line)
        raise JoltError("E0102", f"act 不认识的动作: {w}", line)
    def visual_stmt(self, verb):
        line = self.next().line
        self.expect("-")
        t = self.peek()
        if t.kind == TK_NAME and t.val == "screen":
            self.next()
            src = ("screen",)
        elif t.kind == TK_NAME and t.val == "window":
            self.next()
            title = self.next()
            if title.kind != TK_STR:
                raise JoltError("E0101", "window 后面要跟窗口标题字符串", title.line)
            src = ("window", title.val)
        else:
            src = ("expr", self.postfix())
        self.expect("->")
        if verb == "shoot":
            self.expect("image")
            name = self.expect_name().val
            return ("shoot", src, name, line)
        typ = self.output_type()
        name = None
        nxt = self.peek()
        if nxt.kind == TK_NAME and nxt.line == line:
            name = self.next().val
        return ("look", src, typ, name, line)

    def sc_stmt(self):
        line = self.expect("sc").line
        model = None
        if self.peek().kind == TK_UNK and self.peek().val == "@":
            self.next()
            model = self.expect_name().val
        pre_fresh = False
        if self.peek().kind == TK_NAME and self.peek().val == "fresh":
            self.next()
            pre_fresh = True
        if self.at("-"):
            self.next()
        desc = None
        if self.peek().kind == TK_STR:
            desc = self.next().val

        each = False
        if self.peek().kind == TK_NAME and self.peek().val == "each":
            self.next()
            each = True
        fresh = pre_fresh
        if self.peek().kind == TK_NAME and self.peek().val == "fresh":
            self.next()
            fresh = True

        mats = []
        if self.peek().val != "->":
            mats.append(self.postfix())
            while self.at("+"):
                self.next()
                mats.append(self.postfix())

        kind = None
        lang = None
        t = self.peek()
        if t.kind == TK_NAME and t.val in KINDS and self.peek(1).val in ("->", "in"):
            kind = self.next().val
            if self.at("in"):
                self.next()
                lang = self.expect_name().val

        self.expect("->")
        typ = self.output_type()

        name = None
        nxt = self.peek()
        if nxt.kind == TK_NAME and nxt.line == line:
            name = self.next().val
        role = None
        if self.at("@"):
            self.next()
            role = self.expect_name().val
        return ("sc", desc, mats, typ, name, role, line, kind, lang, each, model, fresh)

    def output_type(self):
        t = self.peek()
        if t.kind == TK_STR:
            vals = [self.next().val]
            while self.at("|"):
                self.next()
                s = self.next()
                if s.kind != TK_STR:
                    raise JoltError("E0102", "枚举取值必须是字符串", s.line)
                vals.append(s.val)
            return ("enum", vals)
        if t.kind == TK_NAME and t.val == "list":
            self.next()
            self.expect("[")
            inner = self.expect_name().val
            self.expect("]")
            return ("list", inner)
        if t.kind == TK_NAME and t.val == "object":
            self.next()
            self.expect("{")
            fields = []
            if not self.at("}"):
                fields.append(self.obj_field())
                while self.at(","):
                    self.next()
                    fields.append(self.obj_field())
            self.expect("}")
            return ("object", fields)
        if t.kind == TK_NAME and t.val == "point":
            self.next()
            return ("object", [("x", "int"), ("y", "int")])
        if t.kind == TK_NAME and t.val in ("string", "int", "float", "bool"):
            self.next()
            return t.val
        raise JoltError("E0102", f"不支持的输出类型: {t.val!r}", t.line)

    def obj_field(self):
        name = self.expect_name().val
        self.expect(":")
        return (name, self.output_type())

    def statement(self):
        t = self.peek()
        v = t.val if t.kind in (TK_NAME, TK_OP) else None

        if v == "let":
            self.next()
            if self.peek().kind == TK_UNK and self.peek().val == "@":
                # let @别名 = "配置名"：给某个模型配置起个代码里的名字
                self.next()
                alias = self.expect_name().val
                self.expect("=")
                src = self.next()
                if src.kind != TK_STR:
                    raise JoltError("E0101", 'let @名字 = "配置名"', t.line)
                return ("bind_model", alias, src.val, t.line)
            if not self.at("{"):
                raise JoltError("E0101", "let 后必须是 { 块", t.line)
            return ("block", self.block(), t.line)

        if t.kind == TK_NAME and v in TYPES:
            return self.declaration()

        if v == "put":
            return self.put_stmt()
        if v == "if":
            return self.if_stmt()
        if v == "for":
            return self.for_stmt()
        if v == "break":
            self.next()
            return ("break", t.line)
        if v == "continue":
            self.next()
            return ("continue", t.line)
        if v == "commit":
            self.next()
            return ("commit", t.line)
        if v == "budget":
            self.next()
            num = self.next()
            if num.kind != TK_NUM:
                raise JoltError("E0101", "budget 后必须是数字", num.line)
            if self.peek().kind == TK_NAME and self.peek().val in ("k", "m"):
                self.next()
            return ("budget", num.val, t.line)
        if v in ("mount", "mount_dir"):
            return self.mount_stmt()
        if v == "include":
            self.next()
            t = self.next()
            if t.kind != TK_STR:
                raise JoltError("E0101", "include 后面必须跟字符串路径", t.line)
            self.load_header(t.val, t.line)
            return ("block", [], t.line)
        if v == "macro":
            self.parse_macro()
            return ("block", [], t.line)

        # 宏调用：名字后面紧跟 (
        if (t.kind == TK_NAME and self.peek(1).val == "("
                and t.val in self.macros):
            self.next()
            self.next()
            args = []
            if not self.at(")"):
                args.append(self.expr())
                while self.at(","):
                    self.next()
                    args.append(self.expr())
            self.expect(")")
            return self.expand_macro(t.val, args, t.line)
        if v == "sc":
            return self.sc_stmt()
        if v == "shoot":
            return self.visual_stmt("shoot")
        if v == "look":
            return self.visual_stmt("look")
        if v in ("vec", "vectorize", "gen", "imagegen", "edit", "imageedit",
                 "paint", "repaint"):
            return self.imageverb_stmt()

        if v == "open":
            return self.open_stmt()

        if v == "draw":
            return self.draw_stmt()
        if v == "act":
            return self.act_stmt()
        if t.kind == TK_NAME and self.peek(1).val == "+=":
            name = self.next().val
            self.next()
            e = self.expr()
            return ("aug", name, e, t.line)

        # 信标：执行到这里记一笔，配合 --from / --resume 跳过已完成的前半段
        if v == "信标":
            return self.beacon_stmt()
        if v == "智能信标":
            return self.beacon_stmt(True)

        # 函数调用当语句：setptr(p, 9) / shell("...")
        if t.kind == TK_NAME and self.peek(1).val == "(":
            line = t.line
            e = self.expr()
            return ("expr_stmt", e, line)

        # 下标赋值: xs[2] = 值；不带 = 则是定长数组声明 c[10][10]
        if t.kind == TK_NAME and self.peek(1).val == "[":
            name = self.next().val
            idxs = []
            while self.at("["):
                self.next()
                idxs.append(self.expr())
                self.expect("]")
            if not self.at("="):
                return ("grid", "int", name, idxs, t.line)
            self.expect("=")
            val = self.expr()
            return ("index_set", name, idxs, val, t.line)

        # 重新赋值: x = 值
        if t.kind == TK_NAME and self.peek(1).val == "=":
            name = self.next().val
            self.next()
            e = self.expr()
            return ("assign", name, e, t.line)

        raise JoltError("E0101", f"无法解析的语句起始: {t.val!r}", t.line)

    def beacon_stmt(self, smart=False):
        line = self.next().line
        t = self.peek()
        if t.kind not in (TK_STR, TK_NAME):
            raise JoltError("E0101", "信标 后面要写名字：信标 对齐完成", line)
        self.next()
        return ("beacon", t.val, line, smart)

    def declaration(self):
        lt = self.next()
        line = lt.line
        if lt.val == "list":
            self.expect("[")
            inner = self.expect_name()
            if inner.val not in LIST_INNER:
                raise JoltError("E0101", f"list 元素类型非法: {inner.val}", inner.line)
            self.expect("]")
            typ = ("list", inner.val)
        else:
            typ = lt.val
        name = self.expect_name()
        if self.at("["):
            # 定长多维数组：int c[10][10]
            dims = []
            while self.at("["):
                self.next()
                dims.append(self.expr())
                self.expect("]")
            return ("grid", typ, name.val, dims, line)
        self.expect("=")
        e = self.expr()
        return ("decl", typ, name.val, e, line)

    def put_stmt(self):
        line = self.next().line
        t = self.peek()
        if t.val != "-":
            raise JoltError(
                "E0102",
                "put 后面必须有 - ，例如: put - x to screen",
                t.line,
            )
        self.next()
        e = self.expr()
        if self.at("to"):
            self.next()
            self.expect("screen")
            return ("put_screen", e, line)
        if self.at("path"):
            self.next()
            self.expect(":")
            target = self.expr()
            mode = "overwrite"
            if self.at("append"):
                self.next()
                mode = "append"
            elif self.at("new"):
                self.next()
                mode = "new"
            return ("put_file", e, target, mode, line)
        raise JoltError("E0720", "put 缺少目的地（to screen 或 path:）", line)

    def if_stmt(self):
        line = self.next().line
        cond = self.expr()
        body = self.block()
        orelse = None
        if self.at("else"):
            self.next()
            if self.at("if"):
                orelse = [self.if_stmt()]
            else:
                orelse = self.block()
        return ("if", cond, body, orelse, line)

    def for_stmt(self):
        line = self.next().line
        n1 = self.expect_name().val
        n2 = None
        if self.at(","):
            self.next()
            n2 = self.expect_name().val
        self.expect("in")
        e1 = self.expr()
        e2 = None
        if self.at(","):
            self.next()
            e2 = self.expr()
        where = None
        if self.at("where"):
            self.next()
            where = self.expr()
        body = self.block()
        return ("for", n1, n2, e1, e2, where, body, line)

    def mount_stmt(self):
        t = self.next()
        line = t.line
        raw = self.lines[line - 1] if line - 1 < len(self.lines) else ""

        ci = raw.find("//")
        if ci >= 0:
            raw = raw[:ci]

        idx = raw.find("mount_dir")
        if idx < 0:
            # 短名 mount 也要认
            mm = re.search(r"\bmount\b", raw)
            if not mm:
                raise JoltError("E0101", "mount 行解析失败", line)
            idx = mm.start()
            skip = len("mount")
        else:
            skip = len("mount_dir")
        rest = raw[idx + skip:].strip()

        if "->" not in rest:
            raise JoltError("E0101", "mount_dir 缺少 -> array NAME", line)
        lhs, rhs = rest.split("->", 1)
        rhs = rhs.strip()
        m = re.match(r"^array\s+([^\W\d]\w*)$", rhs, re.UNICODE)
        if not m:
            raise JoltError("E0101", "mount_dir 目标必须写成 array NAME", line)
        target = m.group(1)

        lhs = lhs.strip()
        if lhs.startswith("-"):
            lhs = lhs[1:].strip()

        args = split_mount_args(lhs) if lhs else []
        if len(args) < 2:
            raise JoltError("E0630", "mount_dir 需要 路径 与 glob（用 - 分隔）", line)

        path = unquote(args[0])
        pattern = unquote(args[1])
        flags = args[2:]

        while self.peek().kind != TK_EOF and self.peek().line == line:
            self.next()

        return ("mount", path, pattern, flags, target, line)

    # --- 表达式 ---
    def expr(self):
        return self.range_expr()

    def range_expr(self):
        a = self.or_expr()
        if self.at(".."):
            self.next()
            b = self.or_expr()
            return ("range", a, b)
        return a

    def or_expr(self):
        e = self.and_expr()
        while self.at("or"):
            self.next()
            e = ("or", e, self.and_expr())
        return e

    def and_expr(self):
        e = self.not_expr()
        while self.at("and"):
            self.next()
            e = ("and", e, self.not_expr())
        return e

    def not_expr(self):
        if self.at("not"):
            self.next()
            return ("not", self.not_expr())
        return self.cmp_expr()

    def cmp_expr(self):
        e = self.bitor_expr()
        for op in ("==", "!=", ">=", "<=", ">", "<"):
            if self.at(op):
                self.next()
                return ("cmp", op, e, self.bitor_expr())
        return e

    # 位运算的优先级放在比较之内、加减之外：
    # 这样 `x & y != 0` 读作 `(x & y) != 0`，符合直觉
    def bitor_expr(self):
        e = self.bitxor_expr()
        while self.at("|"):
            self.next()
            e = ("bin", "|", e, self.bitxor_expr())
        return e

    def bitxor_expr(self):
        e = self.bitand_expr()
        while self.at("^"):
            self.next()
            e = ("bin", "^", e, self.bitand_expr())
        return e

    def bitand_expr(self):
        e = self.shift_expr()
        while self.at("&"):
            self.next()
            e = ("bin", "&", e, self.shift_expr())
        return e

    def shift_expr(self):
        e = self.add_expr()
        while self.at("<<") or self.at(">>"):
            op = self.next().val
            e = ("bin", op, e, self.add_expr())
        return e

    def add_expr(self):
        e = self.mul_expr()
        while self.at("+") or self.at("--"):
            op = self.next().val
            e = ("bin", "+" if op == "+" else "-", e, self.mul_expr())
        if self.at("-"):
            raise JoltError(
                "E0103", "减法请用 --（单横线 - 是参数分隔符）", self.peek().line
            )
        return e

    def mul_expr(self):
        e = self.unary()
        while self.at("*") or self.at("/") or self.at("%"):
            op = self.next().val
            e = ("bin", op, e, self.unary())
        return e

    def unary(self):
        if self.at("-"):
            self.next()
            return ("neg", self.unary())
        if self.at("&"):
            self.next()
            return ("addr", self.postfix())
        if self.at("*"):
            self.next()
            return ("deref", self.unary())
        return self.postfix()

    def postfix(self):
        e = self.primary()
        while True:
            if self.at("["):
                self.next()
                if self.at("*"):
                    self.next()
                    self.expect("]")
                    e = ("wild", e)
                else:
                    idx = self.expr()
                    self.expect("]")
                    e = ("index", e, idx)
            elif self.at("."):
                self.next()
                name = self.expect_name().val
                e = ("field", e, name)
            else:
                break
        return e

    def primary(self):
        t = self.peek()
        if t.kind == TK_NUM:
            self.next()
            return ("num", t.val)
        if t.kind == TK_STR:
            self.next()
            return ("str", t.val)
        if t.kind == TK_NAME:
            if t.val == "true":
                self.next()
                return ("bool", True)
            if t.val == "false":
                self.next()
                return ("bool", False)
            self.next()
            if self.at("("):
                self.next()
                args = []
                if not self.at(")"):
                    args.append(self.expr())
                    while self.at(","):
                        self.next()
                        args.append(self.expr())
                self.expect(")")
                return ("call", t.val, args, t.line)
            return ("var", t.val, t.line)
        if t.kind == TK_OP and t.val == "(":
            self.next()
            e = self.expr()
            self.expect(")")
            return e
        if t.kind == TK_OP and t.val == "[":
            self.next()
            items = []
            if not self.at("]"):
                items.append(self.expr())
                while self.at(","):
                    self.next()
                    items.append(self.expr())
            self.expect("]")
            return ("listlit", items)
        if t.kind == TK_OP and t.val == "{":
            self.next()
            entries = []
            if not self.at("}"):
                entries.append(self.dict_entry())
                while self.at(","):
                    self.next()
                    entries.append(self.dict_entry())
            self.expect("}")
            return ("dictlit", entries)
        raise JoltError("E0101", f"无法解析的表达式: {t.val!r}", t.line)

    def dict_entry(self):
        key = self.expr()
        self.expect(":")
        val = self.expr()
        return (key, val)


# ============================================================
# 运行时值
# ============================================================

class Range:
    __slots__ = ("start", "end")

    def __init__(self, start, end):
        self.start = start
        self.end = end


class FileHandle:
    __slots__ = ("path", "name", "ext", "dir", "idx", "size", "_text")

    def __init__(self, path, idx):
        self.path = path
        self.name = os.path.basename(path)
        self.ext = os.path.splitext(self.name)[1]
        self.dir = os.path.dirname(path)
        self.idx = idx
        self.size = os.path.getsize(path) if os.path.exists(path) else 0
        self._text = None

    @property
    def text(self):
        if self._text is None:
            self._text = ""
            for enc in ("utf-8", "gbk", "latin-1"):
                try:
                    with open(self.path, "r", encoding=enc, newline="") as fh:
                        self._text = fh.read()
                    break
                except (UnicodeDecodeError, UnicodeError):
                    continue
                except OSError:
                    break
        return self._text

    def __repr__(self):
        return f"<file {self.name}>"


def is_num(v):
    """int 或 float，但排除 bool。"""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_key(v):
    """map 的键：string 或 int。"""
    return isinstance(v, str) or (isinstance(v, int) and not isinstance(v, bool))


_BITOPS = {
    "&": lambda x, y: x & y,
    "|": lambda x, y: x | y,
    "^": lambda x, y: x ^ y,
    "<<": lambda x, y: x << y,
    ">>": lambda x, y: x >> y,
}


def has_decl(stmts):
    """块内是否会新建变量。会的话每轮循环得给一个独立作用域，否则第二轮就撞重名。

    sc 也是声明——它带返回值名字时会在运行时建变量，这点原来漏了。
    """
    for s in stmts:
        k = s[0]
        if k in ("decl", "mount"):
            return True
        if k == "sc" and s[4]:
            return True
        if k == "block" and has_decl(s[1]):
            return True
        if k == "if":
            if has_decl(s[2]) or (s[3] is not None and has_decl(s[3])):
                return True
        if k == "for" and has_decl(s[6]):
            return True
    return False


def typename(v):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "map"
    if isinstance(v, FileHandle):
        return "file"
    if isinstance(v, (Slot, VarSlot)):
        return "ptr"
    if isinstance(v, Range):
        return "range"
    return type(v).__name__


def truthy(v):
    t = type(v)
    if t is bool:
        return v
    if t is int or t is float:
        return v != 0
    if t is str or t is list or t is dict:
        return len(v) > 0
    return True


def fmt_float(v):
    """整数值也保留 .0，让人一眼看出它是浮点。"""
    s = format(v, ".15g")
    if "." not in s and "e" not in s and "E" not in s:
        s += ".0"
    return s


class VarSlot:
    """指针：指向变量的引用（配合 &变量名）。"""
    __slots__ = ("env", "name", "line")

    def __init__(self, env, name, line=0):
        self.env = env
        self.name = name
        self.line = line

    def get(self, line=0):
        return self.env.get(self.name, self.line or line)

    def set(self, value, line=0):
        self.env.set(self.name, value, self.line or line)


class Slot:
    """指针：指向列表元素或映射键的引用。"""
    __slots__ = ("box", "key")

    def __init__(self, box, key):
        self.box = box
        self.key = key

    def get(self, line=0):
        try:
            return self.box[self.key]
        except (IndexError, KeyError):
            raise JoltError("E0304", "指针失效：容器里已经没有这个位置", line) from None

    def set(self, value, line=0):
        try:
            self.box[self.key] = value
        except (IndexError, KeyError):
            raise JoltError("E0304", "指针失效：容器里已经没有这个位置", line) from None


def to_str(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return v
    if isinstance(v, float):
        return fmt_float(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, list):
        return "\n".join(to_str(x) for x in v)
    if isinstance(v, dict):
        parts = []
        for k, val in v.items():
            ks = to_str(k)
            if isinstance(k, str):
                ks = '"' + ks + '"'
            parts.append(ks + ": " + to_str(val))
        return "{" + ", ".join(parts) + "}"
    if isinstance(v, FileHandle):
        return v.path
    if isinstance(v, (Slot, VarSlot)):
        return "<指针>"
    raise JoltError("E0301", f"无法转换为字符串: {typename(v)}")


# ============================================================
# 作用域
# ============================================================

KIND_BY_EXT = {    ".txt": "wenben", ".md": "wenben", ".rst": "wenben", ".log": "wenben",
    ".c": "code", ".h": "code", ".cpp": "code", ".py": "code", ".js": "code",
    ".ts": "code", ".java": "code", ".go": "code", ".rs": "code", ".sh": "code",
    ".sql": "code", ".html": "code", ".css": "code", ".lua": "code",
    ".json": "data", ".yaml": "data", ".yml": "data", ".toml": "data",
    ".xml": "data", ".ini": "data", ".csv": "data", ".tsv": "data",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image",
    ".gif": "image", ".bmp": "image",
    ".pdf": "office", ".docx": "office", ".pptx": "office", ".xlsx": "office",
}


def flatten_leaves(v, out=None):
    """把 F[*][*] 这种二维结构摊平成叶子列表"""
    out = [] if out is None else out
    if isinstance(v, list):
        for x in v:
            flatten_leaves(x, out)
    else:
        out.append(v)
    return out


def material_of(v, kind=None, lang=None):
    """把素材值转成 (种类, 文本)；显式 kind 优先，否则按扩展名判"""
    if hasattr(v, "read") and hasattr(v, "ext"):
        ext = (v.ext or "").lower()
        k = kind or KIND_BY_EXT.get(ext, "wenben")
        return (k, v.read())
    if isinstance(v, list):
        parts = []
        for x in flatten_leaves(v):
            if hasattr(x, "read") and hasattr(x, "path"):
                parts.append(f"--- {x.path} ---\n{x.read()}")
            else:
                parts.append(str(x))
        return (kind, "\n".join(parts))
    return (kind, str(v))


def window_bbox(title):
    """按标题找窗口，返回 (left, top, right, bottom)"""
    import ctypes
    u = ctypes.windll.user32
    hwnd = u.FindWindowW(None, title)
    if not hwnd:
        return None
    r = ctypes.wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def grab_screen(title, line):
    try:
        from PIL import ImageGrab
    except ImportError:
        raise JoltError(
            "E0301", "截图需要 Pillow：pip install pillow（或改用图片路径）", line) from None
    import tempfile
    bbox = None
    if title:
        bbox = window_bbox(title)
        if not bbox:
            raise JoltError("E0501", f"找不到窗口：{title}", line)
    img = ImageGrab.grab(bbox=bbox)
    path = os.path.join(tempfile.gettempdir(),
                        f"jolt-shot-{int(time.time() * 1000)}.png")
    img.save(path)
    return path


def capture_image(v, line):
    """把 shoot 的源变成一张 png 路径"""
    if isinstance(v, dict):
        return v.get("path")
    if isinstance(v, str):
        if v.startswith("\x00screen"):
            return grab_screen(None, line)
        if v.startswith("\x00window:"):
            return grab_screen(v.split(":", 1)[1], line)
    return v


def run_look(path, typ, line, fresh=False):
    """看图：和 sc 一样走类型校验、重试和缓存"""
    if not os.path.isfile(path):
        raise JoltError("E0501", f"图片不存在: {path}", line)
    import base64
    import hashlib
    with open(path, "rb") as f:
        raw = f.read()
    digest = hashlib.sha256(raw).hexdigest()

    key = _cache_key("look", [(hashlib.sha256(str(typ).encode()).hexdigest(), digest)],
                     typ, None)
    hit_value, hit = (None, False) if fresh else _cache_get(key, typ)
    if hit:
        if HUD:
            HUD("call", {"desc": f"look {os.path.basename(path)}"})
            HUD("done_call", {"desc": f"look {os.path.basename(path)}", "usage": {},
                              "ms": 0.0, "cached": True})
        return hit_value

    if DRY:
        size = os.path.getsize(path)
        DRY_STATS["calls"] += 1
        print(f"  look {os.path.basename(path)}   {size // 1024} KB   → 将调用")
        return jolt_ai.mock_value(typ, "look")

    prompt = jolt_ai.build_prompt("看图", [], typ)
    t0 = time.time()
    if HUD:
        HUD("call", {"desc": f"look {os.path.basename(path)}"})
    try:
        try:
            raw_text = PROVIDER.complete_vision(prompt, base64.b64encode(raw).decode())
        except RuntimeError as ex:
            raise JoltError("E0902", f"look 调用失败: {ex}", line) from None
        if raw_text is None:
            return jolt_ai.mock_value(typ, "look")
        try:
            value = jolt_ai.parse_reply(raw_text, typ)
        except Exception as ex:
            raise JoltError("E0903", f"look 输出不符合类型: {ex}", line) from None
        _cache_put(key, "look", value, typ)
        return value
    finally:
        if HUD:
            HUD("done_call", {"desc": f"look {os.path.basename(path)}",
                              "usage": dict(jolt_ai.LAST_USAGE),
                              "ms": (time.time() - t0) * 1000.0})


def _provider_for(model, line):
    """按模型别名取 Provider。

    配置里没有这个名字时要给可读的 JoltError——以前 RuntimeError 会直接冒成
    Python Traceback，CI 上就是这么挂的（本机碰巧配了那两个模型，所以看不出来）。
    """
    if not model:
        return PROVIDER
    try:
        return jolt_ai.Provider(model)
    except RuntimeError as ex:
        raise JoltError("E0902", str(ex), line) from None


def run_sc_each(desc, items, typ, role, line, model=None):
    """一次请求处理多份素材，返回等长列表"""
    n = len(items)
    if n == 0:
        return []
    elem = typ[1] if isinstance(typ, tuple) else "string"
    list_typ = ("list", elem)
    provider = _provider_for(model, line)

    if DRY:
        chars = sum(len(t) for _, t in items)
        est = est_tokens("".join(t for _, t in items))
        DRY_STATS["calls"] += 1
        DRY_STATS["items"] += n
        DRY_STATS["chars"] += chars
        DRY_STATS["tokens"] += est
        print(f"  each {desc or '(无描述符)'}   {n} 份  素材 {chars} 字   "
              f"约 {est} token   → 一次调用")
        return [jolt_ai.mock_value(elem, desc) for _ in range(n)]

    key = _cache_key(desc, items, ("batch", elem), role, provider.model)
    hit_value, hit = _cache_get(key, list_typ)
    if hit:
        if HUD:
            HUD("call", {"desc": f"{desc} ×{n}"})
            HUD("done_call", {"desc": f"{desc} ×{n}", "usage": {},
                              "ms": 0.0, "cached": True})
        return hit_value

    prompt = jolt_ai.build_batch_prompt(desc, items, elem)
    last = None
    t0 = time.time()
    if HUD:
        HUD("call", {"desc": f"{desc} ×{n}"})
    try:
        for _ in range(2):
            try:
                raw = provider.complete(prompt)
            except RuntimeError as ex:
                raise JoltError("E0902", f"sc 调用失败: {ex}", line) from None
            if raw is None:
                value = [jolt_ai.mock_value(elem, desc)] * n
                _cache_put(key, desc, value, list_typ)
                return value
            try:
                value = jolt_ai.parse_reply(raw, list_typ)
            except Exception as ex:
                last = ex
                prompt = (jolt_ai.build_batch_prompt(desc, items, elem)
                          + f"\n\n上一次输出不合法（{ex}）。请只输出 {n} 个元素的 JSON 数组。")
                continue
            if len(value) != n:
                last = ValueError(f"需要 {n} 个元素，实际 {len(value)}")
                prompt = (jolt_ai.build_batch_prompt(desc, items, elem)
                          + f"\n\n上一次输出了 {len(value)} 个元素，必须是 {n} 个。")
                continue
            _cache_put(key, desc, value, list_typ)
            return value
        raise JoltError("E0903", f"sc each 输出不符合类型（已重试一次）: {last}", line) from None
    finally:
        if HUD:
            HUD("done_call", {"desc": f"{desc} ×{n}",
                              "usage": dict(jolt_ai.LAST_USAGE),
                              "ms": (time.time() - t0) * 1000.0})
def run_sc(desc, materials, typ, role, line, model=None, fresh=False):
    """查缓存 → 调用模型 → 写缓存；输出不合法就带着原因重试一次"""
    provider = _provider_for(model, line)
    key = _cache_key(desc, materials, typ, role, provider.model)

    chars = sum(len(t) for _, t in materials)
    mat_text = "".join(t for _, t in materials)
    est = est_tokens(mat_text)
    if chars >= 8000:
        print(f"jolt: W: 素材 {chars} 字，这次调用大约 {est} token", file=sys.stderr)

    if DRY:
        hit_value, hit = _cache_get(key, typ)
        DRY_STATS["calls"] += 1
        DRY_STATS["chars"] += chars
        DRY_STATS["tokens"] += est
        if hit:
            DRY_STATS["cached"] += 1
        tag = "已缓存" if hit else "将调用"
        shown = desc or "(无描述符)"
        print(f"  sc   {shown}   素材 {chars} 字   约 {est} token   → {tag}")
        return hit_value if hit else jolt_ai.mock_value(typ, desc)
    hit_value, hit = _cache_get(key, typ)
    if hit:
        jolt_ai.LAST_USAGE.clear()
        if HUD:
            HUD("call", {"desc": desc})
            HUD("done_call", {"desc": desc, "usage": {}, "ms": 0.0, "cached": True})
        return hit_value

    prompt = jolt_ai.build_prompt(desc, materials, typ)
    last = None
    t0 = time.time()
    if HUD:
        HUD("call", {"desc": desc})
    try:
        for _ in range(2):
            try:
                raw = provider.complete(prompt, temperature=0.85 if fresh else 0)
            except RuntimeError as ex:
                raise JoltError("E0902", f"sc 调用失败: {ex}", line) from None
            if raw is None:
                value = jolt_ai.mock_value(typ, desc)
                if not fresh:
                    _cache_put(key, desc, value, typ)
                return value
            try:
                value = jolt_ai.parse_reply(raw, typ)
            except Exception as ex:
                last = ex
                prompt = (jolt_ai.build_prompt(desc, materials, typ)
                          + f"\n\n上一次输出不合法（{ex}）。请严格按要求，只输出结果本身。")
                continue
            if not fresh:
                    _cache_put(key, desc, value, typ)
            return value
        raise JoltError("E0903", f"sc 输出不符合类型（已重试一次）: {last}", line) from None
    finally:
        if HUD:
            HUD("done_call", {"desc": desc,
                              "usage": dict(jolt_ai.LAST_USAGE),
                              "ms": (time.time() - t0) * 1000.0})


class Env:
    def __init__(self, parent=None):
        self.vars = {}
        self.types = {}
        self.parent = parent

    def declare(self, name, val, line, typ=None):
        e = self
        while e is not None:
            if name in e.vars:
                raise JoltError("E0510", f"变量 {name} 重名（禁止 shadow）", line)
            e = e.parent
        self.vars[name] = val
        self.types[name] = typ

    def get(self, name, line=0):
        e = self
        while e is not None:
            if name in e.vars:
                return e.vars[name]
            e = e.parent
        raise JoltError("E0201", f"未定义变量 {name}", line)

    def get_type(self, name, line=0):
        e = self
        while e is not None:
            if name in e.vars:
                return e.types.get(name)
            e = e.parent
        raise JoltError("E0201", f"未定义变量 {name}", line)

    def has(self, name):
        e = self
        while e is not None:
            if name in e.vars:
                return True
            e = e.parent
        return False

    def set(self, name, val, line=0):
        e = self
        while e is not None:
            if name in e.vars:
                e.vars[name] = val
                return
            e = e.parent
        raise JoltError("E0201", f"未定义变量 {name}", line)

    def assign_aug(self, name, val, line):
        self.set(name, val, line)


# ============================================================
# 中断信号
# ============================================================

class BreakSig(Exception):
    pass


class ContinueSig(Exception):
    pass


# ============================================================
# 解释器
# ============================================================

class Interp:
    def __init__(self, script_path):
        self.base = os.path.dirname(os.path.abspath(script_path))
        self.staged = []
        self.out = []
        self.budget = None
        self.used = 0
        self.read_files = {}

    # --- 编译：把 AST 一次性编成闭包，运行时不再递归分派 ---
    def get_slot(self, p, line):
        if isinstance(p, VarSlot):
            return p.get(line)
        return p.get(line)

    def set_slot(self, p, value, line, env=None):
        if isinstance(p, VarSlot):
            typ = p.env.get_type(p.name, line)
            if typ is not None:
                self.check_type(typ, value, p.name, line)
            p.env.set(p.name, value, line)
            return
        # 容器指针：按容器声明的元素类型检查（否则 setptr 能绕过 list[int] 约束）
        if env is not None and type(p.box) is list:
            e = env
            while e is not None:
                for vname, val in e.vars.items():
                    if val is p.box:
                        typ = e.types.get(vname)
                        if isinstance(typ, tuple) and len(typ) == 2 and typ[0] == "list":
                            self.check_scalar(typ[1], value, vname, line)
                            p.set(value, line)
                            return
                e = e.parent
        p.set(value, line)

    def envelope_vars(self, env):
        """把当前作用域里能存进 JSON 的变量做成快照。"""
        import json as _json
        chain = []
        e = env
        while e is not None:
            chain.append(e)
            e = e.parent
        snap = {}
        for e in reversed(chain):
            for vname, val in e.vars.items():
                try:
                    _json.dumps(val)
                except Exception:
                    continue
                typ = e.types.get(vname)
                snap[vname] = {"v": val,
                               "t": list(typ) if isinstance(typ, tuple) else typ}
        return snap

    def restore_vars(self, env, saved):
        """从检查点把被跳过阶段声明过的变量补回环境。"""
        if not isinstance(saved, dict):
            return
        for name, item in saved.items():
            if env.has(name) or not isinstance(item, dict):
                continue
            t = item.get("t")
            if isinstance(t, list):
                t = tuple(t)
            val = item.get("v")
            try:
                if t is not None:
                    self.check_type(t, val, name, 0)
                env.declare(name, val, 0, typ=t)
            except JoltError:
                continue

    def beacon(self, name, line, smart=False, env=None):
        """信标：提交已写文件，记下变量快照与已读文件指纹，供续跑使用。"""
        import time as _time
        import json as _json
        now = _time.time()
        print(f"jolt: 信标 {name}", flush=True)
        try:
            # 先把之前的 put 落盘，避免续跑依赖的文件其实还没写
            self.commit()
        except Exception:
            pass
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            bp = os.path.join(CACHE_DIR, "beacons.json")
            data = {}
            if os.path.isfile(bp):
                with open(bp, "r", encoding="utf-8") as fh:
                    data = _json.load(fh)
            key = os.path.abspath(SCRIPT_PATH) if SCRIPT_PATH else ""
            data[key] = {"last": name, "line": line, "time": now, "done": False,
                         "smart": bool(smart),
                         "args": list(SCRIPT_ARGS),
                         "vars": self.envelope_vars(env) if env is not None else {},
                         "deps": dict(self.read_files),
                         "mtime": os.path.getmtime(SCRIPT_PATH)
                         if SCRIPT_PATH and os.path.isfile(SCRIPT_PATH) else 0}
            with open(bp, "w", encoding="utf-8") as fh:
                _json.dump(data, fh, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def run(self, stmts, env):
        for f in self.compile_program(stmts):
            f(env)

    def compile_program(self, stmts):
        return [self.compile_stmt(s) for s in stmts]


    # --- shoot / look ---
    def compile_visual_src(self, src):
        kind = src[0]
        if kind == "screen":
            return lambda env: "\x00screen"
        if kind == "window":
            title = src[1]
            return lambda env: "\x00window:" + title
        return self.compile_expr(src[1])

    def compile_stmt(self, s):
        k = s[0]
        me = self

        if k == "block":
            body = self.compile_program(s[1])

            def _block(env):
                inner = Env(env)
                for f in body:
                    f(inner)
            return _block

        if k == "decl":
            _, typ, name, e, line = s
            ev = self.compile_expr(e)
            is_float = typ == "float"

            def _decl(env):
                val = ev(env)
                if is_float and isinstance(val, int) and not isinstance(val, bool):
                    val = float(val)
                me.check_type(typ, val, name, line)
                env.declare(name, val, line, typ)
            return _decl

        if k == "beacon":
            bname = s[1]
            bline = s[2]
            bsmart = s[3] if len(s) > 3 else False

            def _beacon(env):
                me.beacon(bname, bline, bsmart, env)
            return _beacon

        if k == "expr_stmt":
            ev = self.compile_expr(s[1])
            line = s[2]

            def _expr_stmt(env):
                ev(env)
            return _expr_stmt

        if k == "deref_set":
            _, ptr_e, val_e, dline = s
            ptr_c = self.compile_expr(ptr_e)
            val_c = self.compile_expr(val_e)

            def _dset(env):
                p = ptr_c(env)
                if not isinstance(p, (Slot, VarSlot)):
                    raise JoltError("E0301", "只能通过指针赋值，实际 " + typename(p), dline)
                me.set_slot(p, val_c(env), dline, env)
            return _dset

        if k == "deref_aug":
            _, ptr_e, val_e, dline = s
            ptr_c = self.compile_expr(ptr_e)
            val_c = self.compile_expr(val_e)

            def _daug(env):
                p = ptr_c(env)
                if not isinstance(p, (Slot, VarSlot)):
                    raise JoltError("E0301", "只能通过指针赋值，实际 " + typename(p), dline)
                new_v = me.op_aug(me.get_slot(p, dline), val_c(env), dline)
                me.set_slot(p, new_v, dline, env)
            return _daug

        if k == "assign":
            _, name, e, line = s
            ev = self.compile_expr(e)
            # 变量禁止 shadow，所以一个名字的类型全局唯一，首次解析后缓存即可
            cache = [None, False]

            def _assign(env):
                if not env.has(name):
                    # 没声明过：当成声明，类型从值推出来
                    val = ev(env)
                    t = typename(val)
                    env.declare(name, val, line, typ=t)
                    cache[0], cache[1] = t, True
                    return
                if not cache[1]:
                    cache[0] = env.get_type(name, line)
                    cache[1] = True
                typ = cache[0]
                val = ev(env)
                if typ == "float" and type(val) is int:
                    val = float(val)
                if typ is not None:
                    me.check_type(typ, val, name, line)
                env.set(name, val, line)
            return _assign

        if k == "index_set":
            _, name, idxs, e, line = s
            idxfns = [self.compile_expr(x) for x in idxs]
            ev = self.compile_expr(e)

            def _index_set(env):
                cur = env.get(name, line)
                for i in range(len(idxfns) - 1):
                    cur = me.index_get(cur, idxfns[i](env), line)
                last = idxfns[-1](env)
                if isinstance(cur, dict):
                    if not is_key(last):
                        raise JoltError("E0301", "map 的键只能是 string 或 int", line)
                    cur[last] = ev(env)
                    return
                if not isinstance(cur, list):
                    raise JoltError("E0301", f"不能索引 {typename(cur)}", line)
                if not isinstance(last, int) or isinstance(last, bool):
                    raise JoltError("E0301", "索引必须是整数", line)
                if last < 1 or last > len(cur):
                    raise JoltError("E0304", f"索引越界 {last}（长度 {len(cur)}）", line)
                cur[last - 1] = ev(env)
            return _index_set

        if k == "declare_call":
            _, call_node, name, line = s
            fn = self.compile_expr(call_node)

            def _decl(env):
                env.declare(name, fn(env), line, typ="string")
            return _decl

        if k == "open":
            _, e, line = s
            ev = self.compile_expr(e)

            def _open(env):
                target = str(ev(env))
                self.commit()          # put 是延迟写入，先把排队的文件落盘
                if "://" in target:
                    import webbrowser
                    webbrowser.open(target)
                    return
                base = self.base
                path = target if os.path.isabs(target) else os.path.join(base, target)
                if not os.path.exists(path):
                    raise JoltError("E0500", f"打不开，文件不存在: {target}", line)
                try:
                    os.startfile(path)
                except AttributeError:
                    import webbrowser
                    webbrowser.open("file://" + path.replace("\\", "/"))
                except OSError as ex:
                    raise JoltError("E0501", f"打不开 {target}: {ex}", line)
            return _open

        if k == "draw":
            _, target, op, args, line = s
            fns = [self.compile_expr(a) for a in args]

            def _draw(env):
                import jolt_img
                path = env.get(target, line)
                v = [f(env) for f in fns]
                if op == "text":
                    out = jolt_img.draw_text(path, str(v[0]), int(v[1]), int(v[2]),
                                             size=int(v[3]), color=str(v[4]))
                elif op == "scale":
                    out = jolt_img.scale(path, float(v[0]))
                elif op == "tune":
                    import jolt_img_edit
                    out = jolt_img_edit.tune(path, v[0], v[1], v[2], v[3])
                elif op == "rotate":
                    import jolt_img_edit
                    out = jolt_img_edit.rotate(path, v[0])
                elif op == "filter":
                    import jolt_img_edit
                    out = jolt_img_edit.apply_filter(path, str(v[0]))
                elif op == "dpi":
                    import jolt_img_edit
                    out = jolt_img_edit.set_dpi(path, v[0])
                elif op == "crop":
                    out = jolt_img.crop(path, v[0], v[1], v[2], v[3])
                elif op == "blur":
                    out = jolt_img.blur(path, v[0], v[1], v[2], v[3])
                elif op == "rect":
                    extra = v[4:] or ["red", 3]
                    out = jolt_img.rect(path, v[0], v[1], v[2], v[3],
                                        color=str(extra[0]),
                                        width=int(extra[1]) if len(extra) > 1 else 3)
                else:
                    raise JoltError("E0102", f"draw 不认识的操作: {op}", line)
                env.set(target, out, line)
            return _draw

        if k == "act":
            _, op, args, line = s
            fns = [self.compile_expr(a) for a in args]

            def _act(env):
                vals = [f(env) for f in fns]
                import jolt_act
                if op == 1:
                    jolt_act.execute(1, int(vals[0]), int(vals[1]))
                elif op in (2, 3, 5):
                    jolt_act.execute(op, 0, 0, str(vals[0]))
                else:
                    jolt_act.execute(4, int(vals[0]), 0)
            return _act

        if k == "shoot":
            _, src, name, line = s
            src_fn = self.compile_visual_src(src)

            def _shoot(env):
                path = capture_image(src_fn(env), line)
                env.declare(name, path, line, typ="string")
            return _shoot

        if k == "look":
            _, src, typ, name, line = s
            src_fn = self.compile_visual_src(src)

            def _look(env):
                v = src_fn(env)
                path = v.get("path") if isinstance(v, dict) else v
                if not path:
                    raise JoltError("E0301", "look 需要一个图像（先用 shoot 截图）", line)
                res = run_look(path, typ, line)
                if name:
                    env.declare(name, res, line, typ=None)
            return _look

        if k == "grid":
            _, base, name, dims, line = s
            dim_ev = [self.compile_expr(d) for d in dims]

            def _grid(env):
                sizes = [dv(env) for dv in dim_ev]
                total = 1
                for sz in sizes:
                    if not isinstance(sz, int) or isinstance(sz, bool) or sz < 1:
                        raise JoltError("E0301", "数组维度必须是正整数", line)
                    total *= sz
                if total > 5_000_000:
                    raise JoltError("E0301", f"数组太大：{total} 个元素", line)

                def build(depth):
                    if depth == len(sizes) - 1:
                        return [0] * sizes[depth]
                    return [build(depth + 1) for _ in range(sizes[depth])]

                env.declare(name, build(0), line, typ=None)

            return _grid

        if k == "aug":
            _, name, e, line = s
            ev = self.compile_expr(e)

            def _aug(env):
                old = env.get(name, line)
                typ = env.get_type(name, line)
                val = ev(env)
                # 列表追加只校验新元素，不能重扫整个列表（否则 += 退化成 O(n²)）
                if isinstance(typ, tuple) and isinstance(old, list):
                    me.check_scalar(typ[1], val, name, line)
                    old.append(val)
                    return
                new = me.op_aug(old, val, line)
                if typ is not None:
                    me.check_type(typ, new, name, line)
                env.assign_aug(name, new, line)
            return _aug

        if k == "put_screen":
            ev = self.compile_expr(s[1])

            def _put_screen(env):
                val = ev(env)
                if isinstance(val, list):
                    for item in val:
                        me.write_out(to_str(item))
                else:
                    me.write_out(to_str(val))
            return _put_screen

        if k == "put_file":
            _, e, target_e, mode, line = s
            ev = self.compile_expr(e)
            tev = self.compile_expr(target_e)

            def _put_file(env):
                val = ev(env)
                target = tev(env)
                if isinstance(target, FileHandle):
                    path = target.path
                elif isinstance(target, str):
                    path = target
                else:
                    raise JoltError("E0301", f"path 需要字符串或文件句柄，实际 {typename(target)}", line)
                if not os.path.isabs(path):
                    path = os.path.join(me.base, path)
                content = to_str(val)
                if isinstance(val, list):
                    content += "\n"
                me.staged.append((path, content, mode, line))
            return _put_file

        if k == "if":
            _, cond, body, orelse, line = s
            c = self.compile_expr(cond)
            b = self.compile_program(body)
            o = self.compile_program(orelse) if orelse is not None else None

            bdecl = has_decl(body)
            odecl = has_decl(orelse) if orelse is not None else False

            def _if(env):
                if truthy(c(env)):
                    inner = Env(env) if bdecl else env
                    for f in b:
                        f(inner)
                elif o is not None:
                    inner = Env(env) if odecl else env
                    for f in o:
                        f(inner)
            return _if

        if k == "for":
            _, n1, n2, e1, e2, where, body, line = s
            ev1 = self.compile_expr(e1)
            ev2 = self.compile_expr(e2) if e2 is not None else None
            ew = self.compile_expr(where) if where is not None else None
            b = self.compile_program(body)

            bdecl = has_decl(body)

            def _for(env):
                items1 = me.iter_values(ev1(env), line)
                scope = Env(env)
                scope.types[n1] = None
                if n2 is not None:
                    items2 = me.iter_values(ev2(env), line)
                    if len(items1) != len(items2):
                        raise JoltError("E0422", f"并行集合长度不等: {len(items1)} vs {len(items2)}", line)
                    scope.types[n2] = None
                    for va, vb in zip(items1, items2):
                        scope.vars[n1] = va
                        scope.vars[n2] = vb
                        if ew is not None and not truthy(ew(scope)):
                            continue
                        inner = Env(scope) if bdecl else scope
                        try:
                            for f in b:
                                f(inner)
                        except ContinueSig:
                            continue
                        except BreakSig:
                            break
                else:
                    for item in items1:
                        scope.vars[n1] = item
                        if ew is not None and not truthy(ew(scope)):
                            continue
                        inner = Env(scope) if bdecl else scope
                        try:
                            for f in b:
                                f(inner)
                        except ContinueSig:
                            continue
                        except BreakSig:
                            break
            return _for

        if k == "break":
            def _break(env):
                raise BreakSig()
            return _break

        if k == "continue":
            def _continue(env):
                raise ContinueSig()
            return _continue

        if k == "commit":
            def _commit(env):
                me.commit()
            return _commit

        if k == "budget":
            n = s[1]

            def _budget(env):
                me.budget = n * (1000 if n < 1000 else 1)
            return _budget

        if k == "mount":
            _, path, pattern, flags, target, line = s

            def _mount(env):
                arr = me.do_mount(path, pattern, flags, line)
                env.declare(target, arr, line)
            return _mount

        if k == "bind_model":
            _, alias, profile, line = s

            def _bind(env):
                MODEL_ALIASES[alias] = profile
            return _bind

        if k == "sc":
            _, desc, mats, typ, name, role, line, kind, lang, each, alias, fresh = s
            mat_fns = [self.compile_expr(m) for m in mats]

            def _sc(env):
                model = None
                if alias:
                    model = MODEL_ALIASES.get(alias)
                    if not model:
                        raise JoltError(
                            "E0201", f'未定义的模型别名 @{alias}，先写 let @{alias} = "配置名"', line)
                if each:
                    seq = mat_fns[0](env)
                    if not isinstance(seq, list):
                        raise JoltError("E0301", "sc each 需要列表素材", line)
                    items = [material_of(v, kind, lang) for v in flatten_leaves(seq)]
                    res = run_sc_each(desc, items, typ, role, line, model=model)
                else:
                    vals = [fn(env) for fn in mat_fns]
                    materials = [material_of(v, kind, lang) for v in vals]
                    res = run_sc(desc, materials, typ, role, line, model=model, fresh=fresh)
                if name:
                    t = None if isinstance(typ, tuple) else typ
                    env.declare(name, res, line, typ=t)
            return _sc

        raise JoltError("E0101", f"未知语句 {k}", 0)

    # --- 类型 ---
    def check_type(self, typ, val, name, line):
        if isinstance(typ, tuple):
            if not isinstance(val, list):
                raise JoltError("E0301", f"{name} 需要 list，实际 {typename(val)}", line)
            inner = typ[1]
            for it in val:
                self.check_scalar(inner, it, name, line)
            return
        self.check_scalar(typ, val, name, line)

    def check_scalar(self, typ, val, name, line):
        t = type(val)
        if typ == "int":
            if t is int:
                return
        elif typ == "string":
            if t is str:
                return
        elif typ == "float":
            if t is float or t is int:
                return
        elif typ == "bool" or typ == "object":
            return
        elif typ == "file":
            if t is FileHandle:
                return
        elif typ == "map":
            if t is dict:
                return
        elif typ == "ptr":
            if t is Slot or t is VarSlot:
                return
        else:
            return
        raise JoltError("E0301", f"{name} 需要 {typ}，实际 {typename(val)}", line)

    # --- 运算 ---
    def op_bit(self, op, a, b, line):
        if not (isinstance(a, int) and isinstance(b, int)) or isinstance(a, bool) or isinstance(b, bool):
            raise JoltError("E0301", f"位运算需要整数: {typename(a)} {op} {typename(b)}", line)
        if op in ("<<", ">>") and b < 0:
            raise JoltError("E0301", "移位位数不能为负", line)
        return _BITOPS[op](a, b)

    def op_aug(self, old, val, line):
        # 列表追加必须原地做；old + [val] 会复制整个列表，退化成 O(n²)
        if isinstance(old, list):
            old.append(val)
            return old
        if isinstance(old, bool) or isinstance(val, bool):
            raise JoltError("E0301", "bool 不支持 +=", line)
        if is_num(old) and is_num(val):
            return old + val
        if isinstance(old, str) and isinstance(val, str):
            return old + val
        raise JoltError("E0301", f"+= 类型不匹配: {typename(old)} 与 {typename(val)}", line)

    def op_bin(self, op, a, b, line):
        if op == "*" and isinstance(b, int) and not isinstance(b, bool):
            # "─" * 30、[1,2] * 3：快速重复，省掉写循环
            if isinstance(a, str) or isinstance(a, list):
                if b < 0:
                    raise JoltError("E0301", "重复次数不能是负数", line)
                return a * b
        if op == "+":
            if isinstance(a, bool) or isinstance(b, bool):
                raise JoltError("E0301", "bool 不参与算术", line)
            if isinstance(a, str) and isinstance(b, str):
                return a + b
            if is_num(a) and is_num(b):
                return a + b
            raise JoltError("E0301", f"类型不匹配: {typename(a)} + {typename(b)}", line)

        if not (is_num(a) and is_num(b)):
            raise JoltError(
                "E0301", f"运算需要数字: {typename(a)} {op} {typename(b)}", line
            )

        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            if b == 0:
                raise JoltError("E0303", "除零", line)
            # 两个整数 => 整除并向零截断；有浮点 => 真除法
            if isinstance(a, int) and isinstance(b, int):
                q = abs(a) // abs(b)
                return q if (a < 0) == (b < 0) else -q
            return a / b
        if op == "%":
            if b == 0:
                raise JoltError("E0303", "取余除零", line)
            return a % b
        raise JoltError("E0101", f"未知运算符 {op}", line)

    # --- 表达式编译 ---
    def compile_expr(self, e):
        k = e[0]
        me = self

        if k == "num":
            v = e[1]
            return lambda env: v
        if k == "bool":
            v = e[1]
            return lambda env: v
        if k == "str":
            raw = e[1]
            if "{" not in raw:
                return lambda env: raw
            return lambda env: me.interp_str(raw, env)
        if k == "var":
            name, line = e[1], e[2]
            return lambda env: env.get(name, line)
        if k == "range":
            a = self.compile_expr(e[1])
            b = self.compile_expr(e[2])

            def _range(env):
                x = a(env)
                y = b(env)
                if not (isinstance(x, int) and isinstance(y, int)) or isinstance(x, bool) or isinstance(y, bool):
                    raise JoltError("E0301", "区间界必须是整数", 0)
                return Range(x, y)
            return _range
        if k == "listlit":
            fs = [self.compile_expr(x) for x in e[1]]
            return lambda env: [f(env) for f in fs]
        if k == "dictlit":
            pairs = [(self.compile_expr(kk), self.compile_expr(vv)) for kk, vv in e[1]]

            def _dict(env):
                d = {}
                for kf, vf in pairs:
                    key = kf(env)
                    if not is_key(key):
                        raise JoltError("E0301", "map 的键只能是 string 或 int", 0)
                    d[key] = vf(env)
                return d
            return _dict
        if k == "neg":
            a = self.compile_expr(e[1])

            def _neg(env):
                v = a(env)
                if type(v) is int or type(v) is float:
                    return -v
                raise JoltError("E0301", "取负需要数字", 0)
            return _neg
        if k == "not":
            a = self.compile_expr(e[1])
            return lambda env: not truthy(a(env))
        if k == "and":
            a = self.compile_expr(e[1])
            b = self.compile_expr(e[2])

            def _and(env):
                if not truthy(a(env)):
                    return False
                return truthy(b(env))
            return _and
        if k == "or":
            a = self.compile_expr(e[1])
            b = self.compile_expr(e[2])

            def _or(env):
                if truthy(a(env)):
                    return True
                return truthy(b(env))
            return _or
        if k == "cmp":
            op = e[1]
            a = self.compile_expr(e[2])
            b = self.compile_expr(e[3])
            if op == "==":
                return lambda env: me.eq(a(env), b(env))
            if op == "!=":
                return lambda env: not me.eq(a(env), b(env))
            return lambda env: me.eval_cmp(op, a(env), b(env))
        if k == "bin":
            op = e[1]
            a = self.compile_expr(e[2])
            b = self.compile_expr(e[3])
            if op == "+":
                def _add(env):
                    x = a(env)
                    y = b(env)
                    if type(x) is int and type(y) is int:
                        return x + y
                    return me.op_bin("+", x, y, 0)
                return _add
            if op == "-":
                def _sub(env):
                    x = a(env)
                    y = b(env)
                    if type(x) is int and type(y) is int:
                        return x - y
                    return me.op_bin("-", x, y, 0)
                return _sub
            if op == "*":
                def _mul(env):
                    x = a(env)
                    y = b(env)
                    if type(x) is int and type(y) is int:
                        return x * y
                    return me.op_bin("*", x, y, 0)
                return _mul
            if op in ("&", "|", "^", "<<", ">>"):
                fn = _BITOPS[op]

                def _bit(env):
                    x = a(env)
                    y = b(env)
                    if type(x) is int and type(y) is int:
                        return fn(x, y)
                    return me.op_bit(op, x, y, 0)
                return _bit
            return lambda env: me.op_bin(op, a(env), b(env), 0)
        if k == "addr":
            inner = e[1]
            if inner[0] == "index":
                base_c = self.compile_expr(inner[1])
                idx_c = self.compile_expr(inner[2])

                def _addr(env):
                    base = base_c(env)
                    idx = idx_c(env)
                    if type(base) is list:
                        if type(idx) is not int or not (1 <= idx <= len(base)):
                            raise JoltError("E0304", "取地址：列表下标越界", 0)
                        return Slot(base, idx - 1)
                    if type(base) is dict:
                        return Slot(base, idx)
                    raise JoltError("E0301", "取地址只能用在列表元素或映射键上", 0)
                return _addr
            if inner[0] == "field":
                base_c = self.compile_expr(inner[1])
                fkey = inner[2]

                def _addr_f(env):
                    base = base_c(env)
                    if type(base) is dict:
                        return Slot(base, fkey)
                    raise JoltError("E0301", "取地址只能用在列表元素或映射键上", 0)
                return _addr_f
            if inner[0] == "var":
                vname = inner[1]
                vline = inner[2]

                def _addr_var(env):
                    if not env.has(vname):
                        raise JoltError("E0201", "未定义变量 " + vname, vline)
                    return VarSlot(env, vname, vline)
                return _addr_var
            raise JoltError("E0101", "取地址写法：&xs[1]、&m[\"键\"] 或 &变量", 0)
        if k == "deref":
            inner_c = self.compile_expr(e[1])

            def _deref(env):
                p = inner_c(env)
                if not isinstance(p, (Slot, VarSlot)):
                    raise JoltError("E0301", "只能解引用指针，实际 " + typename(p), 0)
                return me.get_slot(p, 0)
            return _deref
        if k == "wild":
            return self.compile_expr(e[1])
        if k == "index":
            a = self.compile_expr(e[1])
            i = self.compile_expr(e[2])

            def _index(env):
                base = a(env)
                idx = i(env)
                # 最常见的「列表 + 整数下标」直接走快路径
                if type(base) is list and type(idx) is int:
                    n = len(base)
                    if 1 <= idx <= n:
                        return base[idx - 1]
                return me.index_get(base, idx, 0)
            return _index
        if k == "field":
            a = self.compile_expr(e[1])
            name = e[2]

            def _field(env):
                base = a(env)
                if isinstance(base, FileHandle):
                    try:
                        return getattr(base, name)
                    except AttributeError:
                        raise JoltError("E0305", f"文件句柄没有字段 .{name}", 0)
                if isinstance(base, dict):
                    if name in base:
                        return base[name]
                    have = ", ".join(str(k) for k in list(base)[:8])
                    raise JoltError(
                        "E0305", f"对象没有字段 .{name}（现有：{have}）", 0)
                raise JoltError("E0305", f"{typename(base)} 没有字段 .{name}", 0)
            return _field
        if k == "call":
            fname = e[1]
            line = e[3]
            fs = [self.compile_expr(x) for x in e[2]]

            # 常用单参函数在编译期特化，绕开运行期的名字分派
            if fname == "num" and len(fs) == 1:
                g = fs[0]

                def _num(env):
                    v = g(env)
                    if not isinstance(v, str):
                        raise JoltError("E0301", f"num 第 1 个参数需要 string，实际 {typename(v)}", line)
                    s = v.strip()
                    try:
                        return int(s)
                    except ValueError:
                        pass
                    try:
                        return float(s)
                    except ValueError:
                        # 不中断，但要让人知道——否则错答案会一路跑下去
                        print(f"jolt: W: num({s[:20]!r}) 不是数字，按 0 处理",
                              file=sys.stderr)
                        return 0
                return _num
            if fname == "str" and len(fs) == 1:
                g = fs[0]
                return lambda env: to_str(g(env))
            if fname == "len" and len(fs) == 1:
                g = fs[0]

                def _len(env):
                    v = g(env)
                    if isinstance(v, (str, list, dict)):
                        return len(v)
                    raise JoltError("E0301", f"len 不支持 {typename(v)}", line)
                return _len

            if fname == "has" and len(fs) == 2:
                g0, g1 = fs

                def _has(env):
                    m = g0(env)
                    key = g1(env)
                    if type(m) is dict:
                        return key in m
                    raise JoltError("E0301", f"has 需要 map，实际 {typename(m)}", line)
                return _has
            if fname == "count" and len(fs) == 2:
                g0, g1 = fs

                def _count(env):
                    s = g0(env)
                    sub = g1(env)
                    if isinstance(s, str) and isinstance(sub, str):
                        return s.count(sub)
                    raise JoltError("E0301", f"count 需要两个 string，实际 {typename(s)} 与 {typename(sub)}", line)
                return _count

            def _call(env):
                return me.apply_builtin(fname, [f(env) for f in fs], line, env)
            return _call

        raise JoltError("E0101", f"未知表达式 {k}", 0)

    def index_get(self, base, idx, line):
        if isinstance(base, dict):
            if not is_key(idx):
                raise JoltError("E0301", "map 的键只能是 string 或 int", line)
            if idx not in base:
                raise JoltError("E0305", f"map 里没有键 {to_str(idx)}", line)
            return base[idx]
        if not isinstance(idx, int) or isinstance(idx, bool):
            raise JoltError("E0301", "索引必须是整数", line)
        if not isinstance(base, list):
            raise JoltError("E0301", f"不能索引 {typename(base)}", line)
        if idx < 1 or idx > len(base):
            raise JoltError("E0304", f"索引越界 {idx}（长度 {len(base)}）", line)
        return base[idx - 1]

    def eval_cmp(self, op, a, b):
        if op == "==":
            return self.eq(a, b)
        if op == "!=":
            return not self.eq(a, b)
        if isinstance(a, str) and isinstance(b, str):
            pass
        elif is_num(a) and is_num(b):
            pass
        else:
            raise JoltError("E0301", f"比较需要同类型: {typename(a)} 与 {typename(b)}", 0)
        if op == ">":
            return a > b
        if op == "<":
            return a < b
        if op == ">=":
            return a >= b
        if op == "<=":
            return a <= b
        raise JoltError("E0101", f"未知比较符 {op}", 0)

    def eq(self, a, b):
        ta = type(a)
        tb = type(b)
        if ta is tb:
            if ta is FileHandle:
                return a.path == b.path
            return a == b
        if (ta is int and tb is float) or (ta is float and tb is int):
            return a == b
        return False

    # --- 内建函数 ---
    def apply_builtin(self, name, vals, line, env=None):
        def need(n):
            if len(vals) != n:
                raise JoltError("E0306", f"{name} 需要 {n} 个参数，实际 {len(vals)}", line)

        def s_at(i):
            if not isinstance(vals[i], str):
                raise JoltError("E0301", f"{name} 第 {i+1} 个参数需要 string，实际 {typename(vals[i])}", line)
            return vals[i]

        def i_at(i):
            if not isinstance(vals[i], int) or isinstance(vals[i], bool):
                raise JoltError("E0301", f"{name} 第 {i+1} 个参数需要 int，实际 {typename(vals[i])}", line)
            return vals[i]

        if name == "len":
            need(1)
            v = vals[0]
            if isinstance(v, (str, list, dict)):
                return len(v)
            raise JoltError("E0301", f"len 不支持 {typename(v)}", line)

        if name == "count":
            need(2)
            return s_at(0).count(s_at(1))

        if name == "startswith":
            need(2)
            return s_at(0).startswith(s_at(1))

        if name == "endswith":
            need(2)
            return s_at(0).endswith(s_at(1))

        if name == "split":
            need(2)
            sep = s_at(1)
            if sep == "":
                raise JoltError("E0302",
                                "split 的分隔符不能为空；逐字拆分请用 chars(s)", line)
            return s_at(0).split(sep)

        if name == "join":
            need(2)
            if not isinstance(vals[0], list):
                raise JoltError("E0301", f"join 第一个参数需要 list，实际 {typename(vals[0])}", line)
            return s_at(1).join(to_str(x) for x in vals[0])

        if name == "upper":
            need(1)
            return s_at(0).upper()

        if name == "lower":
            need(1)
            return s_at(0).lower()

        if name == "trim":
            need(1)
            return s_at(0).strip()

        if name == "replace":
            need(3)
            return s_at(0).replace(s_at(1), s_at(2))

        if name == "chars":
            need(1)
            return list(s_at(0))

        if name == "regex_replace":
            need(3)
            import re as _re
            try:
                return _re.sub(s_at(1), s_at(2), s_at(0))
            except _re.error as ex:
                raise JoltError("E0302", "regex_replace 正则非法：" + str(ex), line) from None

        if name == "json":
            need(1)
            import json as _json
            try:
                return _json.loads(s_at(0))
            except Exception as ex:
                raise JoltError("E0302", f"json 解析失败：{ex}", line) from None

        if name == "setptr":
            need(2)
            p = vals[0]
            if not isinstance(p, (Slot, VarSlot)):
                raise JoltError("E0301", "setptr 第一个参数需要指针，实际 " + typename(p), line)
            self.set_slot(p, vals[1], line, env)
            return vals[1]

        if name == "refs":
            need(1)
            v = vals[0]
            if isinstance(v, list):
                return [Slot(v, i) for i in range(len(v))]
            if isinstance(v, dict):
                return [Slot(v, k) for k in v.keys()]
            raise JoltError("E0301", "refs 需要 list 或 map，实际 " + typename(v), line)

        if name == "deref":
            need(2)
            p = vals[0]
            if not isinstance(p, (Slot, VarSlot)):
                raise JoltError("E0301", "deref 第一个参数需要指针，实际 " + typename(p), line)
            try:
                return p.get(line)
            except JoltError:
                return vals[1]

        if name == "shell":
            need(1)
            import subprocess
            try:
                r = subprocess.run(s_at(0), shell=True, capture_output=True,
                                   text=True, encoding="utf-8", errors="replace",
                                   timeout=1800)
            except subprocess.TimeoutExpired:
                raise JoltError("E0905", "shell 执行超时（1800 秒）", line) from None
            if r.returncode != 0:
                tail = ((r.stderr or "") + (r.stdout or ""))[-400:]
                raise JoltError("E0906", f"命令失败（退出码 {r.returncode}）：{tail}", line) from None
            return r.stdout

        if name == "read":
            need(1)
            p = s_at(0)
            if not os.path.isabs(p):
                p = os.path.join(self.base, p)
            if not os.path.exists(p):
                raise JoltError("E0501", f"文件不存在: {vals[0]}", line)
            fh = FileHandle(p, 1)
            try:
                self.read_files[os.path.abspath(p)] = hashlib.sha1(
                    (fh.text or "").encode("utf-8", "replace")).hexdigest()[:16]
            except Exception:
                pass
            return fh.text

        if name == "exists":
            need(1)
            p = vals[0]
            if not isinstance(p, str):
                raise JoltError("E0301", "exists 需要字符串路径", line)
            if not os.path.isabs(p):
                p = os.path.join(self.base, p)
            return os.path.exists(p)

        if name == "num":
            need(1)
            s = s_at(0).strip()
            try:
                return int(s)
            except ValueError:
                pass
            try:
                return float(s)
            except ValueError:
                # 不中断，但要让人知道输入不像数字——否则错答案会一路跑下去
                pos = f"第 {line} 行" if line else ""
                print(f"jolt: W: {pos} num({s[:20]!r}) 不是数字，按 0 处理",
                      file=sys.stderr)
                return 0

        if name == "input":
            need(0)
            if sys.stdin is None:
                raise JoltError(
                    "E0301",
                    "没有标准输入（pythonw 启动时 stdin 为空），请用 python 启动或改用 studio 的输入框",
                    line)
            line = sys.stdin.readline()
            return line.lstrip("\ufeff").rstrip("\n").rstrip("\r")

        if name == "input_all":
            need(0)
            if sys.stdin is None:
                raise JoltError(
                    "E0301",
                    "没有标准输入（pythonw 启动时 stdin 为空），请用 python 启动或改用 studio 的输入框",
                    line)
            return sys.stdin.read().lstrip("\ufeff")

        if name == "split_ws":
            need(1)
            return s_at(0).split()

        if name == "abs":
            need(1)
            v = vals[0]
            if not is_num(v):
                raise JoltError("E0301", f"abs 需要数字，实际 {typename(v)}", line)
            return abs(v)

        if name == "round":
            need(1)
            v = vals[0]
            if not is_num(v):
                raise JoltError("E0301", f"round 需要数字，实际 {typename(v)}", line)
            # 四舍五入，远离零
            return int(math.floor(v + 0.5)) if v >= 0 else -int(math.floor(-v + 0.5))

        if name == "floor":
            need(1)
            v = vals[0]
            if not is_num(v):
                raise JoltError("E0301", f"floor 需要数字，实际 {typename(v)}", line)
            return int(math.floor(v))

        if name == "ceil":
            need(1)
            v = vals[0]
            if not is_num(v):
                raise JoltError("E0301", f"ceil 需要数字，实际 {typename(v)}", line)
            return int(math.ceil(v))

        if name == "sqrt":
            need(1)
            v = vals[0]
            if not is_num(v):
                raise JoltError("E0301", f"sqrt 需要数字，实际 {typename(v)}", line)
            if v < 0:
                raise JoltError("E0310", "sqrt 不接受负数", line)
            return math.sqrt(float(v))

        if name in ("min", "max"):
            fn = min if name == "min" else max
            if len(vals) == 1 and isinstance(vals[0], list):
                lst = vals[0]
                if not lst:
                    raise JoltError("E0301", f"{name} 不接受空列表", line)
                if not all(is_num(x) for x in lst):
                    raise JoltError("E0301", f"{name} 的列表里必须是数字", line)
                return fn(lst)
            if len(vals) == 2:
                if not (is_num(vals[0]) and is_num(vals[1])):
                    raise JoltError("E0301", f"{name} 需要两个数字", line)
                return fn(vals[0], vals[1])
            raise JoltError("E0306", f"{name} 需要 1 个列表或 2 个数字", line)

        if name == "pad":
            need(2)
            return s_at(0).ljust(i_at(1))

        if name == "sort":
            need(1)
            v = vals[0]
            if not isinstance(v, list):
                raise JoltError("E0301", f"sort 需要 list，实际 {typename(v)}", line)
            try:
                return sorted(v)
            except TypeError:
                raise JoltError(
                    "E0301", "sort 只支持全数字或全字符串的列表", line
                )

        if name == "reverse":
            need(1)
            v = vals[0]
            if not isinstance(v, list):
                raise JoltError("E0301", f"reverse 需要 list，实际 {typename(v)}", line)
            return list(reversed(v))

        if name == "slice":
            need(3)
            v = vals[0]
            if not isinstance(v, list):
                raise JoltError("E0301", f"slice 需要 list，实际 {typename(v)}", line)
            a = i_at(1)
            b = i_at(2)
            if a < 1:
                a = 1
            if b > len(v):
                b = len(v)
            if a > b:
                return []
            return v[a - 1:b]

        if name == "sum":
            need(1)
            v = vals[0]
            if not isinstance(v, list):
                raise JoltError("E0301", f"sum 需要 list，实际 {typename(v)}", line)
            total = 0
            for x in v:
                if not is_num(x):
                    raise JoltError("E0301", "sum 的列表里必须是数字", line)
                total += x
            return total

        if name == "avg":
            need(1)
            v = vals[0]
            if not isinstance(v, list):
                raise JoltError("E0301", f"avg 需要 list，实际 {typename(v)}", line)
            if not v:
                return 0.0
            total = 0
            for x in v:
                if not is_num(x):
                    raise JoltError("E0301", "avg 的列表里必须是数字", line)
                total += x
            return total / len(v)

        if name == "index":
            need(2)
            v = vals[0]
            if not isinstance(v, list):
                raise JoltError("E0301", f"index 需要 list，实际 {typename(v)}", line)
            for i, x in enumerate(v):
                if self.eq(x, vals[1]):
                    return i + 1
            return 0

        if name == "has":
            need(2)
            v = vals[0]
            if not isinstance(v, dict):
                raise JoltError("E0301", f"has 需要 map，实际 {typename(v)}", line)
            if not is_key(vals[1]):
                raise JoltError("E0301", "map 的键只能是 string 或 int", line)
            return vals[1] in v

        if name == "keys":
            need(1)
            v = vals[0]
            if not isinstance(v, dict):
                raise JoltError("E0301", f"keys 需要 map，实际 {typename(v)}", line)
            return list(v.keys())

        if name == "values":
            need(1)
            v = vals[0]
            if not isinstance(v, dict):
                raise JoltError("E0301", f"values 需要 map，实际 {typename(v)}", line)
            return list(v.values())

        if name == "strip_fence":
            need(1)
            t = to_str(vals[0])
            fence = chr(96) * 3
            for tag in ("jolt", "ail", ""):
                t = t.replace(fence + tag, "")
            return t.replace(fence, "").strip()

        if name == "syntax_ok":
            need(1)
            try:
                Parser(to_str(vals[0]), "check.jol").program()
                return True
            except Exception:
                return False

        if name in ("edit", "imageedit"):
            if len(vals) < 2:
                raise JoltError("E0306", "imageedit 需要图片路径和提示词", line)
            import jolt_image
            src = to_str(vals[0])
            if not os.path.isabs(src):
                base = os.path.dirname(os.path.abspath(SCRIPT_PATH)) if SCRIPT_PATH else os.getcwd()
                src = os.path.join(base, src)
            prompt = to_str(vals[1])
            denoise = float(vals[2]) if len(vals) > 2 else 0.6
            seed = int(vals[3]) if len(vals) > 3 else 42
            out = os.path.join(
                os.environ.get("JOLT_OUT_DIR") or os.path.dirname(src), "图片")
            try:
                return jolt_image.edit(src, prompt, out, denoise=denoise, seed=seed)
            except jolt_image.ComfyDown as ex:
                raise JoltError("E0904", str(ex), line) from None
            except RuntimeError as ex:
                raise JoltError("E0902", f"修图失败：{ex}", line) from None

        if name in ("vec", "vectorize"):
            if not vals:
                raise JoltError("E0306", "vectorize 需要图片路径", line)
            import jolt_vector
            src = to_str(vals[0])
            if not os.path.isabs(src):
                base = os.path.dirname(os.path.abspath(SCRIPT_PATH)) if SCRIPT_PATH else os.getcwd()
                src = os.path.join(base, src)
            n_colors = int(vals[1]) if len(vals) > 1 else 8
            level = to_str(vals[2]) if len(vals) > 2 else "medium"
            try:
                return jolt_vector.vectorize(src, n_colors, level)
            except Exception as ex:
                raise JoltError("E0301", f"矢量化失败：{ex}", line) from None

        if name == "basename":
            need(1)
            return os.path.basename(to_str(vals[0]).replace(chr(92), "/"))

        if name == "dirname":
            need(1)
            return os.path.dirname(to_str(vals[0]).replace(chr(92), "/")) or "."

        if name == "can_gen":
            try:
                import jolt_image
                return bool(jolt_image.alive())
            except Exception:
                return False

        if name == "can_ai":
            p2 = jolt_ai.Provider()
            return (not p2.offline) and bool(p2.key)

        if name in ("gen", "imagegen"):
            if not vals:
                raise JoltError("E0306", "imagegen 需要提示词", line)
            import jolt_image
            prompt = to_str(vals[0])
            w = int(vals[1]) if len(vals) > 1 else 1024
            h = int(vals[2]) if len(vals) > 2 else w
            seed = int(vals[3]) if len(vals) > 3 else 42
            base = os.environ.get("JOLT_OUT_DIR") or (
                os.path.dirname(os.path.abspath(SCRIPT_PATH)) if SCRIPT_PATH else os.getcwd())
            out = os.path.join(base, "图片")
            try:
                return jolt_image.generate(prompt, out, width=w, height=h, seed=seed)
            except jolt_image.ComfyDown as ex:
                raise JoltError("E0904", str(ex), line) from None
            except RuntimeError as ex:
                raise JoltError("E0902", f"出图失败：{ex}", line) from None

        if name in ("paint", "repaint"):
            if not vals:
                raise JoltError("E0306", "repaint 需要图片路径", line)
            import jolt_img
            src = to_str(vals[0])
            if not os.path.isabs(src):
                src = os.path.join(os.path.dirname(os.path.abspath(SCRIPT_PATH)), src)
            layers = int(vals[1]) if len(vals) > 1 else 5
            return jolt_img.repaint(src, layers=layers)

        if name == "args":
            return list(SCRIPT_ARGS)

        if name == "opt":
            need(2)
            flag_name = to_str(vals[0])
            default = to_str(vals[1])
            for k, item in enumerate(SCRIPT_ARGS):
                if item == flag_name and k + 1 < len(SCRIPT_ARGS):
                    return SCRIPT_ARGS[k + 1]
                if item.startswith(flag_name + "="):
                    return item[len(flag_name) + 1:]
            return default

        if name == "has_arg":
            need(1)
            flag_name = to_str(vals[0])
            return any(a == flag_name or a.startswith(flag_name + "=") for a in SCRIPT_ARGS)

        if name == "esc":
            need(1)
            t = to_str(vals[0])
            t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            return t.replace('"', "&quot;")

        if name == "tag":
            need(2)
            return "<" + to_str(vals[0]) + ">" + to_str(vals[1]) + "</" + to_str(vals[0]) + ">"

        if name == "tagc":
            need(3)
            return ("<" + to_str(vals[0]) + " class='" + to_str(vals[2]) + "'>"
                    + to_str(vals[1]) + "</" + to_str(vals[0]) + ">")

        if name == "nl":
            return "\n"

        if name == "tab":
            return "\t"

        if name == "str":
            need(1)
            return to_str(vals[0])

        raise JoltError("E0307", f"未知函数 {name}", line)

    # --- 字符串插值 ---
    def interp_str(self, s, env):
        if "{" not in s:
            return s
        s = s.replace("{{", "\x00").replace("}}", "\x01")

        def rep(m):
            path = m.group(1).split(".")
            try:
                v = env.get(path[0])
            except JoltError:
                return m.group(0)
            for p in path[1:]:
                if isinstance(v, FileHandle):
                    v = getattr(v, p, "")
                else:
                    return m.group(0)
            return to_str(v)

        s = re.sub(r"\{([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)?)\}", rep, s)
        return s.replace("\x00", "{").replace("\x01", "}")

    # --- 循环 ---
    def iter_values(self, seq, line):
        if isinstance(seq, Range):
            return list(range(seq.start, seq.end + 1))
        if isinstance(seq, dict):
            return list(seq.keys())
        if isinstance(seq, list):
            if seq and all(isinstance(x, list) for x in seq):
                flat = []
                for g in seq:
                    flat.extend(g)
                return flat
            return list(seq)
        raise JoltError("E0302", f"for 只能遍历列表或区间，实际 {typename(seq)}", line)

    # --- 挂载 ---
    def do_mount(self, path, pattern, flags, line):
        p = path
        if not os.path.isabs(p):
            p = os.path.join(self.base, p)
        if not os.path.isdir(p):
            raise JoltError("E0501", f"目录不存在: {path}", line)

        recursive = "recursive" in flags
        groups = []

        if recursive:
            for root, dirs, files in os.walk(p):
                dirs.sort()
                hit = sorted(f for f in files if fnmatch.fnmatch(f, pattern))
                if hit:
                    groups.append([
                        FileHandle(os.path.join(root, f), i + 1)
                        for i, f in enumerate(hit)
                    ])
        else:
            hit = sorted(
                f for f in os.listdir(p)
                if os.path.isfile(os.path.join(p, f)) and fnmatch.fnmatch(f, pattern)
            )
            groups.append([
                FileHandle(os.path.join(p, f), i + 1)
                for i, f in enumerate(hit)
            ])

        return groups

    # --- 输出 ---
    def write_out(self, s):
        self.out.append(s)
        print(s)

    # --- 提交 ---
    def commit(self):
        while self.staged:
            path, content, mode, line = self.staged.pop(0)
            try:
                if mode == "new" and os.path.exists(path):
                    raise JoltError("E0710", f"new 模式但文件已存在: {path}", line)
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "a" if mode == "append" else "w",
                          encoding="utf-8", newline="\n") as fh:
                    fh.write(content + "\n")
            except OSError as ex:
                raise JoltError("E0711", f"写入失败 {path}: {ex}", line)


# ============================================================
# 入口
# ============================================================

USAGE = """Jolt v{ver}

用法:
    jolt <脚本.jol>            跑脚本
    jolt studio [文件]         打开工作室
    jolt blocks               积木编辑器（拓展插件，装好可用）
    jolt plugin list          插件管理（头文件 / 拓展）
    jolt setup                配置模型
    jolt config               看当前模型与来源
    jolt use <配置名>          切换模型
    jolt cache [clear]        看 / 清缓存
    jolt hud <脚本.jol>        带实时监控跑
    jolt --version            版本

脚本参数:
    --dry-run                 只报计划，不调模型
    --no-cache                跳过缓存

其他后端:
    python joltcc.py <脚本.jol>   编译成机器码（算法子集，约 30 倍）

例子:
    jolt playground.jol
    jolt 脚本.jol --dry-run
"""


def cache_command(argv):
    """jolt cache [clear] [目录]"""
    here = os.path.abspath(argv[-1]) if argv and os.path.isdir(argv[-1]) else os.getcwd()
    d = os.environ.get("JOLT_CACHE_DIR") or os.path.join(here, ".jol-cache")

    if argv and argv[0] == "clear":
        n = 0
        if os.path.isdir(d):
            for fn in os.listdir(d):
                try:
                    os.remove(os.path.join(d, fn))
                    n += 1
                except OSError:
                    pass
        print(f"已清空 {n} 条缓存: {d}")
        return 0

    if not os.path.isdir(d):
        print(f"缓存目录还没生成: {d}")
        print("跑一次带 sc 的脚本就会出现。")
        return 0

    files = [f for f in os.listdir(d) if f.endswith(".json")]
    total = sum(os.path.getsize(os.path.join(d, f)) for f in files)
    print(f"缓存目录: {d}")
    print(f"条目:     {len(files)}")
    print(f"大小:     {total / 1024:.1f} KB")
    print()
    print("清空: jolt cache clear")
    print("跳过: jolt script.jol --no-cache")
    return 0


def main(argv):
    # 统一 UTF-8 + LF 输出，跨平台字节一致，便于管道与测试比对
    try:
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    if len(argv) >= 2 and argv[1] in ("--version", "-v"):
        print(f"Jolt {VERSION}")
        return 0

    if len(argv) >= 2 and argv[1] == "config":
        p = PROVIDER
        profiles, active = jolt_ai.load_profiles()
        print("已配置的模型：")
        if not profiles:
            print("  （还没有，运行 jolt setup 添加）")
        for name in sorted(profiles):
            p2 = profiles[name]
            mark = "●" if name == active else " "
            key = "有 key" if p2.get("api_key") else "无 key"
            print(f"  {mark} {name:<14}{p2.get('model', ''):<20}{key}")
        print()
        print("配置文件：")
        for cp in jolt_ai.config_paths():
            mark = "x" if os.path.isfile(cp) else " "
            print(f"  [{mark}] {cp}")
        print()
        print(f"状态:     {p.describe()}")
        print(f"BASE_URL: {p.base}")
        print(f"MODEL:    {p.model}")
        print(f"API_KEY:  {'已设置' if p.key else '未设置（走离线 mock）'}")
        if os.environ.get("JOLT_API_KEY"):
            print("来源:     环境变量 JOLT_API_KEY（它会覆盖配置文件，改文件不会生效）")
        elif os.path.isfile(jolt_ai.config_paths()[0]) or os.path.isfile(
                jolt_ai.config_paths()[1]):
            print("来源:     配置文件")
        print()
        print("改配置: jolt setup")
        return 0

    if len(argv) >= 2 and argv[1] == "setup":
        import jolt_setup
        return jolt_setup.main(argv[2:]) or 0

    if len(argv) >= 2 and argv[1] == "hud":
        import jolt_hud
        return jolt_hud.main(argv[2:]) or 0

    if len(argv) >= 2 and argv[1] == "studio":
        import jolt_studio
        return jolt_studio.main(argv[2:]) or 0

    if len(argv) >= 2 and argv[1] == "plugin":
        import jolt_plugin
        return jolt_plugin.main(argv[2:]) or 0

    if len(argv) >= 2 and argv[1] == "use":
        profiles, active = jolt_ai.load_profiles()
        if len(argv) < 3:
            print("当前：" + (active or "（未配置）"))
            print("用法: jolt use <配置名>")
            return 0
        name = argv[2]
        if name not in profiles:
            print(f"没有这个配置: {name}")
            print("可用: " + ", ".join(sorted(profiles)) if profiles else "（无）")
            return 1
        jolt_ai.save_profiles(profiles, name)
        print(f"当前模型切换为: {name}（{profiles[name].get('model', '')}）")
        return 0

    if len(argv) >= 2 and argv[1] == "serve":
        import jolt_server
        return jolt_server.main(argv[2:])

    # 拓展插件：命令名由插件的 plugin.json 声明（如 blocks）
    if len(argv) >= 2:
        try:
            import jolt_plugin
            _plug = jolt_plugin.command(argv[1])
        except Exception:
            _plug = None
        if _plug is not None:
            return jolt_plugin.run_extension(_plug, argv[2:]) or 0

    if len(argv) >= 2 and argv[1] == "cache":
        return cache_command(argv[2:])

    # --no-cache / --dry-run 可以出现在任意位置
    global CACHE_ENABLED, DRY
    if any(a in ("--no-cache", "--nocache") for a in argv):
        CACHE_ENABLED = False
        argv = [a for a in argv if a not in ("--no-cache", "--nocache")]
    if any(a in ("--dry-run", "--dry") for a in argv):
        DRY = True
        argv = [a for a in argv if a not in ("--dry-run", "--dry")]

    if len(argv) < 2:
        print(USAGE.format(ver=VERSION), file=sys.stderr)
        return 2

    path = argv[1]
    if not os.path.exists(path):
        print(f"E0500: 文件不存在: {path}", file=sys.stderr)
        return 1

    global SCRIPT_ARGS, SCRIPT_PATH
    SCRIPT_ARGS = list(argv[2:])
    SCRIPT_PATH = path

    global CACHE_DIR
    CACHE_DIR = os.environ.get("JOLT_CACHE_DIR") or os.path.join(
        os.path.dirname(os.path.abspath(path)), ".jol-cache")

    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            src = fh.read()
    except UnicodeDecodeError:
        with open(path, "r", encoding="gbk") as fh:
            src = fh.read()

    try:
        parser = Parser(src, path)
        stmts = parser.program()
        # 信标续跑：--from 名字 从该处继续；--resume 从上次停下的信标继续
        resume_name = None
        from_val = None
        for ai, a in enumerate(SCRIPT_ARGS):
            if a == "--from" and ai + 1 < len(SCRIPT_ARGS):
                from_val = SCRIPT_ARGS[ai + 1]
            elif a.startswith("--from="):
                from_val = a[len("--from="):]
        if from_val:
            resume_name = from_val
        else:
            manual = "--resume" in SCRIPT_ARGS
            auto_ok = ("--no-resume" not in SCRIPT_ARGS
                       and "--重来" not in SCRIPT_ARGS
                       and "--从头" not in SCRIPT_ARGS)
            if manual or auto_ok:
                try:
                    import json as _json
                    bp = os.path.join(CACHE_DIR, "beacons.json")
                    if os.path.isfile(bp):
                        with open(bp, "r", encoding="utf-8") as fh:
                            bd = _json.load(fh)
                        rec = bd.get(os.path.abspath(path)) or {}
                        if rec.get("done"):
                            if manual:
                                print("jolt: 上次已完整跑完，这次从头开始")
                        elif rec.get("last"):
                            cur_mtime = os.path.getmtime(path)
                            if manual:
                                resume_name = rec["last"]
                            elif (rec.get("smart") and rec.get("mtime") == cur_mtime
                                  and rec.get("args") == list(SCRIPT_ARGS)):
                                deps = rec.get("deps") or {}
                                changed = []
                                for dp, h in deps.items():
                                    try:
                                        with open(dp, "rb") as fh2:
                                            cur = __import__("hashlib").sha1(
                                                fh2.read()).hexdigest()[:16]
                                    except OSError:
                                        cur = ""
                                    if cur != h:
                                        changed.append(os.path.basename(dp))
                                if changed:
                                    print("jolt: 依赖文件有变化（"
                                          + "、".join(changed[:3])
                                          + "），智能续跑作废，从头开始")
                                else:
                                    resume_name = rec["last"]
                                    print("jolt: 智能续跑：上次停在「" + resume_name
                                          + "」，自动继续（加 --重来 1 可禁用）")
                except Exception:
                    resume_name = None
        if resume_name:
            b_all = [si for si, s1 in enumerate(stmts)
                     if isinstance(s1, tuple) and s1 and s1[0] == "beacon"]
            bidx = None
            for si in b_all:
                if stmts[si][1] == resume_name:
                    bidx = si
                    break
            if bidx is None:
                print(f"jolt: 找不到信标「{resume_name}」", file=sys.stderr)
                return 1
            # 信标之前的第一段（变量声明、参数等前置）每次都要跑，
            # 只跳过「第一个信标 .. 目标信标」之间的已完成阶段
            head = stmts[:b_all[0]] if b_all else []
            rest = stmts[bidx:]
            stmts = head + rest
            print(f"jolt: 从信标「{resume_name}」继续")
        else:
            head = rest = None

        it = Interp(path)
        if DRY:
            print(f"jolt: 预演 {os.path.basename(path)}（不调用模型）")
        if rest is not None:
            env = Env()
            it.run(head, env)
            try:
                import json as _json
                bp = os.path.join(CACHE_DIR, "beacons.json")
                if os.path.isfile(bp):
                    with open(bp, "r", encoding="utf-8") as fh:
                        bd = _json.load(fh)
                    rec2 = bd.get(os.path.abspath(path)) or {}
                    it.restore_vars(env, rec2.get("vars"))
            except Exception:
                pass
            it.run(rest, env)
        else:
            it.run(stmts, Env())
        it.commit()
        try:
            import json as _json
            bp = os.path.join(CACHE_DIR, "beacons.json")
            if os.path.isfile(bp):
                with open(bp, "r", encoding="utf-8") as fh:
                    bd = _json.load(fh)
                bkey = os.path.abspath(path)
                if bkey in bd:
                    bd[bkey]["done"] = True
                    with open(bp, "w", encoding="utf-8") as fh:
                        _json.dump(bd, fh, ensure_ascii=False, indent=1)
        except Exception:
            pass
        if DRY:
            c = DRY_STATS["calls"]
            hit = DRY_STATS["cached"]
            real = c - hit
            print()
            print(f"合计 {c} 次 AI 调用：{real} 次将真的发出，{hit} 次命中缓存")
            print(f"素材 {DRY_STATS['chars']} 字，粗估 {DRY_STATS['tokens']} token")
            if DRY_STATS["items"]:
                print(f"其中 each 合并 {DRY_STATS['items']} 份素材")
        return 0
    except JoltError as e:
        print(f"jolt: {e}", file=sys.stderr)
        return 1
    except BreakSig:
        print("jolt: E0400 break 不在循环内", file=sys.stderr)
        return 1
    except ContinueSig:
        print("jolt: E0400 continue 不在循环内", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
