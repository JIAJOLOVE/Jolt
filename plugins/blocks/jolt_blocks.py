#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt Blocks —— 积木式 Jolt 编辑器。

不需要记住语法：从左面板点积木，中间拼顺序，右边实时出代码，点运行看结果。
**拼出来的代码天生合法**，不会有括号漏了、缩进错了这类问题。
"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

BG = "#1b1c1f"
PANEL = "#212328"
CARD = "#26282e"
FG = "#d7d9dd"
MUTED = "#8b9099"
ACCENT = "#4db6ac"
WARN = "#d9a441"
ERR = "#d97b7b"
SEL = "#2f3238"
LINE = "#33363d"

CATS = [
    ("变量", "#82aaff", [
        ("声明 string", "decl", {"typ": "string", "name": "文本", "value": '""'}),
        ("声明 int", "decl", {"typ": "int", "name": "数量", "value": "0"}),
        ("声明 bool", "decl", {"typ": "bool", "name": "开关", "value": "false"}),
        ("声明列表", "decl", {"typ": "list[string]", "name": "项目", "value": "[]"}),
        ("赋值", "assign", {"name": "数量", "value": "0"}),
        ("累加 +=", "aug", {"name": "数量", "value": "1"}),
    ]),
    ("控制", "#c792ea", [
        ("如果", "if", {"cond": "数量 > 0"}, True),
        ("否则", "else", {}, True),
        ("循环区间", "for", {"var": "i", "a": "1", "b": "10"}, True),
        ("遍历列表", "foreach", {"var": "x", "list": "项目"}, True),
        ("跳出", "break", {}, False),
        ("继续", "continue", {}, False),
    ]),
    ("AI", "#f78c6c", [
        ("调用模型", "sc", {"desc": "提取关键词", "mat": "文本",
                          "typ": "list[string]", "name": "结果"}),
        ("看图", "look", {"src": "截图", "typ": "string", "name": "描述"}),
    ]),
    ("图片", "#a5d6a7", [
        ("读图", "shoot", {"path": '"素材/图.png"', "name": "图"}),
        ("矢量化", "vec", {"src": "图", "name": "矢量"}),
        ("一笔一笔重绘", "paint", {"src": "图", "name": "画"}),
        ("本地出图", "gen", {"prompt": '"水墨风景"', "name": "新图"}),
        ("图上写字", "draw_text", {"src": "图", "text": '"标题"',
                              "x": "40", "y": "40", "size": "48",
                              "color": '"white"'}),
    ]),
    ("文件", "#89ddff", [
        ("挂载目录", "mount", {"dir": "素材", "pattern": "*.png", "name": "文件列表"}),
        ("读文件", "read_file", {"path": '"任务/任务.txt"', "name": "内容"}),
    ]),
    ("动作", "#ff8b8b", [
        ("点击", "act_click", {"x": "100", "y": "100"}),
        ("输入文字", "act_type", {"text": '"你好"'}),
    ]),
    ("输出", "#f0c674", [
        ("打印", "put_screen", {"expr": '"你好"'}),
        ("写文件", "put_path", {"expr": "文本", "path": '"成品/输出.txt"'}),
        ("打开文件", "open", {"path": '"成品/输出.txt"'}),
        ("分隔线", "rule", {}),
    ]),
]

TYPE_CHOICES = ["string", "int", "bool", "float", "list[string]", "list[int]"]

TEMPLATES = {
    "decl":    '{typ} {name} = {value}',
    "assign":  '{name} = {value}',
    "aug":     '{name} += {value}',
    "if":      'if {cond} {',
    "else":    'else {',
    "for":     'for {var} in {a}..{b} {',
    "foreach": 'for {var} in {list} {',
    "break":   'break',
    "continue": 'continue',
    "sc":      'sc - "{desc}" {mat} -> {typ} {name}',
    "look":    'look - {src} -> {typ} {name}',
    "shoot":   'shoot - {path} -> image {name}',
    "vec":     'vec - {src} -> string {name}',
    "paint":   'paint - {src} -> image {name}',
    "gen":     'gen - {prompt} -> image {name}',
    "put_screen": 'put - {expr} to screen',
    "put_path":   'put - {expr} path: {path}',
    "open":    'open - {path}',
    "rule":    'put - "─" * 40 to screen',
    "mount":     'mount - {dir} - {pattern} - order -> array {name}',
    "read_file": 'string {name} = read({path})',
    "act_click": 'act - click {x}, {y}',
    "act_type":  'act - type {text}',
    "draw_text": 'draw - {src} text {text} at {x}, {y} size {size} color {color}',
}

CLOSERS = {"if", "else", "for", "foreach"}


def dark_title(hwnd):
    try:
        hwnd = ctypes.windll.user32.GetParent(hwnd)
        v = ctypes.c_int(1)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(v), ctypes.sizeof(v)) == 0:
                break
    except Exception:
        pass


class Block:
    __slots__ = ("kind", "params", "depth")

    def __init__(self, kind, params=None, depth=0):
        self.kind = kind
        self.params = dict(params or {})
        self.depth = depth

    def code(self):
        tpl = TEMPLATES.get(self.kind, "// ?")
        out = tpl
        for k, v in self.params.items():
            out = out.replace("{" + k + "}", str(v))
        return out


class App:
    def __init__(self, root, jolt_path):
        self.root = root
        self.jolt_path = jolt_path
        self.blocks = []
        self.project_path = None

        root.title("Jolt Blocks")
        root.geometry("1180x720")
        root.minsize(980, 600)
        root.configure(bg=BG)
        dark_title(root.winfo_id())

        fams = set(tkfont.families(root))
        self.ui = next((f for f in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")
                        if f in fams), "TkDefaultFont")
        self.mono = next((f for f in ("Cascadia Mono", "Consolas") if f in fams), "Courier New")

        # 底部按钮先占位
        bar = tk.Frame(root, bg=PANEL, height=48)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)

        def btn(text, cmd, accent=False):
            b = tk.Button(bar, text=text, command=cmd, bd=0,
                          bg=ACCENT if accent else PANEL,
                          fg="#101315" if accent else FG,
                          activebackground=ACCENT if accent else SEL,
                          activeforeground="#101315" if accent else FG,
                          font=(self.ui, 10), padx=14, pady=4, cursor="hand2")
            b.pack(side="left", padx=(10, 0), pady=9)
            return b

        btn("运行  Ctrl+Enter", self.run, accent=True)
        btn("上移", lambda: self.move(-1))
        btn("下移", lambda: self.move(1))
        btn("缩进", lambda: self.indent(1))
        btn("取消缩进", lambda: self.indent(-1))
        btn("删除", self.delete)
        btn("清空", self.clear)
        btn("保存 .jol", self.save)
        btn("打开工程", self.open_project)
        btn("保存工程", self.save_project)
        self.lbl = tk.Label(bar, text="", bg=PANEL, fg=MUTED, font=(self.ui, 9))
        self.lbl.pack(side="right", padx=12)

        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True)

        # 左：积木面板
        left = tk.Frame(body, bg=PANEL, width=210)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(left, text="积木", bg=PANEL, fg=MUTED, font=(self.ui, 9),
                 anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        # 积木太多会撑高窗口，放进可滚动区域
        pal_wrap = tk.Frame(left, bg=PANEL)
        pal_wrap.pack(fill="both", expand=True, padx=(0, 2), pady=(0, 6))
        pal_canvas = tk.Canvas(pal_wrap, bg=PANEL, bd=0, highlightthickness=0)
        pal_sb = tk.Scrollbar(pal_wrap, command=pal_canvas.yview, width=10,
                              bg=PANEL, troughcolor=PANEL, bd=0)
        pal_canvas.configure(yscrollcommand=pal_sb.set)
        pal_sb.pack(side="right", fill="y")
        pal_canvas.pack(side="left", fill="both", expand=True)
        pal = tk.Frame(pal_canvas, bg=PANEL)
        pal_canvas.create_window((0, 0), window=pal, anchor="nw")
        pal.bind("<Configure>",
                 lambda e: pal_canvas.configure(scrollregion=pal_canvas.bbox("all")))
        pal_canvas.bind("<Configure>",
                        lambda e: pal_canvas.itemconfigure(1, width=e.width))

        def pal_wheel(ev):
            pal_canvas.yview_scroll(int(-1 * (ev.delta / 120)), "units")
        pal_canvas.bind_all("<MouseWheel>", pal_wheel)

        for cat, color, items in CATS:
            tk.Label(pal, text=cat, bg=PANEL, fg=color, font=(self.ui, 9),
                     anchor="w").pack(fill="x", padx=6, pady=(8, 2))
            for item in items:
                label, kind, params = item[0], item[1], item[2]
                opens = item[3] if len(item) > 3 else False
                tk.Button(pal, text="  " + label, bd=0, bg=CARD, fg=FG,
                          activebackground=SEL, activeforeground=FG,
                          anchor="w", font=(self.ui, 9), padx=6, pady=4,
                          cursor="hand2",
                          command=lambda k=kind, p=params, o=opens: self.add(k, p, o)
                          ).pack(fill="x", padx=4, pady=1)

        # 右：代码 + 输出
        right = tk.Frame(body, bg=BG)
        right.pack(side="right", fill="both", expand=True)

        vpane = tk.PanedWindow(right, orient="vertical", bg=LINE, sashwidth=4,
                               bd=0, showhandle=False)
        vpane.pack(fill="both", expand=True)

        out_wrap = tk.Frame(vpane, bg=BG, height=150)
        out_wrap.pack_propagate(False)
        tk.Label(out_wrap, text="输出", bg=BG, fg=MUTED, font=(self.ui, 9),
                 anchor="w").pack(fill="x", padx=10, pady=(6, 0))
        self.out = tk.Text(out_wrap, bg=PANEL, fg=FG, bd=0, highlightthickness=0,
                           wrap="word", font=(self.mono, 10), padx=10, pady=8,
                           state="disabled")
        self.out.pack(fill="both", expand=True, padx=10, pady=(2, 8))
        self.out.tag_configure("err", foreground=ERR)

        code_wrap = tk.Frame(vpane, bg=BG)
        tk.Label(code_wrap, text="生成的代码（可直接保存）", bg=BG, fg=MUTED,
                 font=(self.ui, 9), anchor="w").pack(fill="x", padx=10, pady=(6, 0))
        self.code = tk.Text(code_wrap, bg=BG, fg=FG, insertbackground=ACCENT,
                            bd=0, highlightthickness=0, wrap="none",
                            font=(self.mono, 11), padx=10, pady=8)
        self.code.pack(fill="both", expand=True, padx=10, pady=(2, 8))
        self.code.tag_configure("kw", foreground="#c792ea")
        self.code.tag_configure("verb", foreground=ACCENT)
        self.code.tag_configure("str", foreground="#c3e88d")
        self.code.tag_configure("cmt", foreground="#5f6672")

        vpane.add(code_wrap, minsize=200, stretch="always")
        vpane.add(out_wrap, minsize=90, stretch="never")

        # 中：脚本区
        mid = tk.Frame(body, bg=BG, width=430)
        mid.pack(side="left", fill="both", padx=(0, 0))
        mid.pack_propagate(False)
        head = tk.Frame(mid, bg=BG)
        head.pack(fill="x", padx=10, pady=(8, 2))
        tk.Label(head, text="脚本", bg=BG, fg=MUTED, font=(self.ui, 9),
                 anchor="w").pack(side="left")
        self.lbl_count = tk.Label(head, text="0 块", bg=BG, fg=MUTED,
                                  font=(self.ui, 9))
        self.lbl_count.pack(side="right")

        wrap = tk.Frame(mid, bg=BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.canvas = tk.Canvas(wrap, bg=PANEL, bd=0, highlightthickness=0)
        sb = tk.Scrollbar(wrap, command=self.canvas.yview, width=12,
                          bg=PANEL, troughcolor=BG, bd=0)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=PANEL)
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))

        self.selected = None
        # 控件都建完再钉一次尺寸，否则内容会把窗口撑出屏幕、底部工具栏看不见
        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w = min(1180, sw - 80)
        h = min(720, int(sh * 0.78))
        root.geometry(f"{w}x{h}+{(sw - w) // 2}+30")
        root.bind("<Control-Return>", lambda e: self.run())
        root.bind("<Control-s>", lambda e: self.save_project())
        root.bind("<Control-o>", lambda e: self.open_project())
        self.refresh()

    # ---------- 数据 ----------
    def add(self, kind, params, opens):
        b = Block(kind, params)
        if self.blocks:
            b.depth = self.blocks[-1].depth
            if self.blocks[-1].kind in CLOSERS:
                b.depth = self.blocks[-1].depth + 1
        self.blocks.append(b)
        self.selected = len(self.blocks) - 1
        self.refresh()

    def selected_index(self):
        return self.selected if self.selected is not None else len(self.blocks) - 1

    def move(self, delta):
        i = self.selected_index()
        j = i + delta
        if 0 <= i < len(self.blocks) and 0 <= j < len(self.blocks):
            self.blocks[i], self.blocks[j] = self.blocks[j], self.blocks[i]
            self.selected = j
            self.refresh()

    def indent(self, delta):
        i = self.selected_index()
        if 0 <= i < len(self.blocks):
            self.blocks[i].depth = max(0, self.blocks[i].depth + delta)
            self.refresh()

    def delete(self):
        i = self.selected_index()
        if 0 <= i < len(self.blocks):
            self.blocks.pop(i)
            self.selected = min(i, len(self.blocks) - 1) if self.blocks else None
            self.refresh()

    def clear(self):
        if self.blocks and not messagebox.askyesno("Jolt Blocks", "清空当前脚本？"):
            return
        self.blocks = []
        self.selected = None
        self.refresh()

    # ---------- 渲染 ----------
    def refresh(self):
        for w in self.inner.winfo_children():
            w.destroy()
        for idx, b in enumerate(self.blocks):
            row = tk.Frame(self.inner, bg=PANEL)
            row.pack(fill="x", pady=1, padx=(6 + b.depth * 22, 6))
            sel = (idx == self.selected)
            card = tk.Frame(row, bg=SEL if sel else CARD)
            card.pack(fill="x")
            left_bar = tk.Frame(card, bg=ACCENT if sel else LINE, width=3)
            left_bar.pack(side="left", fill="y")
            tk.Label(card, text=b.code(), bg=SEL if sel else CARD, fg=FG,
                     font=(self.mono, 10), anchor="w", justify="left",
                     padx=8, pady=5).pack(side="left", fill="x", expand=True)
            row.bind("<Button-1>", lambda e, i=idx: self.pick(i))
            row.bind("<Double-Button-1>", lambda e, i=idx: self.edit_params(i))
            for ch in card.winfo_children():
                ch.bind("<Button-1>", lambda e, i=idx: self.pick(i))
                ch.bind("<Double-Button-1>", lambda e, i=idx: self.edit_params(i))
            card.bind("<Button-1>", lambda e, i=idx: self.pick(i))
            card.bind("<Double-Button-1>", lambda e, i=idx: self.edit_params(i))
        self.lbl_count.config(text=f"{len(self.blocks)} 块")
        self.sync_code()

    def pick(self, i):
        self.selected = i
        self.refresh()

    # ---------- 参数编辑 ----------
    LABELS = {
        "typ": "类型", "name": "变量名", "value": "值", "cond": "条件",
        "var": "循环变量", "a": "从", "b": "到", "list": "列表",
        "desc": "描述符", "mat": "素材", "src": "源", "path": "路径",
        "expr": "内容", "prompt": "提示词", "dir": "目录",
        "pattern": "匹配", "text": "文字", "x": "X", "y": "Y",
        "size": "字号", "color": "颜色",
    }

    def edit_params(self, i):
        if not (0 <= i < len(self.blocks)):
            return
        b = self.blocks[i]
        if not b.params:
            self.lbl.config(text="这块没有参数")
            return

        win = tk.Toplevel(self.root)
        win.title("编辑积木参数")
        win.configure(bg=BG)
        win.geometry("460x" + str(90 + 46 * len(b.params)))
        win.minsize(400, 200)
        dark_title(win.winfo_id())
        win.transient(self.root)

        tk.Label(win, text=b.code(), bg=BG, fg=MUTED, font=(self.mono, 9),
                 anchor="w", wraplength=420, justify="left").pack(
            fill="x", padx=16, pady=(12, 8))

        vars_ = {}
        for key in b.params:
            row = tk.Frame(win, bg=BG)
            row.pack(fill="x", padx=16, pady=3)
            tk.Label(row, text=self.LABELS.get(key, key), bg=BG, fg=MUTED,
                     font=(self.ui, 9), width=8, anchor="w").pack(side="left")
            v = tk.StringVar(value=str(b.params[key]))
            vars_[key] = v
            if key == "typ":
                cb = ttk.Combobox(row, textvariable=v, values=TYPE_CHOICES,
                                  state="readonly", font=(self.mono, 10))
                cb.pack(side="left", fill="x", expand=True)
            else:
                e = tk.Entry(row, textvariable=v, bg=PANEL, fg=FG,
                             insertbackground=ACCENT, bd=0, font=(self.mono, 10))
                e.pack(side="left", fill="x", expand=True, ipady=4)
                if key in ("value", "expr", "path", "prompt", "cond"):
                    e.focus_set()

        bar = tk.Frame(win, bg=BG)
        bar.pack(side="bottom", fill="x", padx=16, pady=10)

        def ok():
            for key, v in vars_.items():
                b.params[key] = v.get()
            win.destroy()
            self.refresh()

        def cancel():
            win.destroy()

        tk.Button(bar, text="确定", command=ok, bd=0, bg=ACCENT, fg="#101315",
                  font=(self.ui, 10), padx=18, pady=4, cursor="hand2").pack(side="right")
        tk.Button(bar, text="取消", command=cancel, bd=0, bg=PANEL, fg=FG,
                  font=(self.ui, 10), padx=14, pady=4, cursor="hand2").pack(
            side="right", padx=(0, 8))
        win.bind("<Return>", lambda e: ok())
        win.bind("<Escape>", lambda e: cancel())

    # ---------- 代码 ----------
    def build_code(self):
        lines = ["// 由 Jolt Blocks 生成", ""]
        depth = 0
        for b in self.blocks:
            while depth > b.depth:
                depth -= 1
                lines.append("    " * depth + "}")
            if b.kind == "else":
                # 上一步的 while 已经关掉了 if 主体，这里只开 else
                lines.append("    " * b.depth + "else {")
                depth = b.depth + 1
                continue
            lines.append("    " * b.depth + b.code())
            if b.kind in CLOSERS:
                depth = b.depth + 1
        while depth > 0:
            depth -= 1
            lines.append("    " * depth + "}")
        return "\n".join(lines) + "\n"

    def sync_code(self):
        src = self.build_code()
        self.code.delete("1.0", "end")
        self.code.insert("1.0", src)
        self.highlight()

    def highlight(self):
        import re
        src = self.code.get("1.0", "end-1c")
        for tag in ("kw", "verb", "str", "cmt"):
            self.code.tag_remove(tag, "1.0", "end")
        for m in re.finditer(r"//[^\n]*", src):
            self.code.tag_add("cmt", f"1.0+{m.start()}c", f"1.0+{m.end()}c")
        for m in re.finditer(r'"[^"\n]*"', src):
            self.code.tag_add("str", f"1.0+{m.start()}c", f"1.0+{m.end()}c")
        for m in re.finditer(r"\b(if|else|for|in|where|break|continue)\b", src):
            self.code.tag_add("kw", f"1.0+{m.start()}c", f"1.0+{m.end()}c")
        for m in re.finditer(r"\b(sc|look|put|shoot|vec|gen|paint|open|mount)\b", src):
            self.code.tag_add("verb", f"1.0+{m.start()}c", f"1.0+{m.end()}c")

    # ---------- 运行 ----------
    def out_write(self, text, tag=None):
        self.out.config(state="normal")
        self.out.insert("end", text, tag or "")
        self.out.see("end")
        self.out.config(state="disabled")

    def run(self):
        src = self.build_code()
        if len(self.blocks) == 0:
            self.lbl.config(text="还没有积木")
            return
        tmp = os.path.join(tempfile.gettempdir(), "jolt_blocks_run.jol")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(src)
        self.out.config(state="normal")
        self.out.delete("1.0", "end")
        self.out.config(state="disabled")
        self.lbl.config(text="运行中…")
        self.root.update_idletasks()

        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        try:
            p = subprocess.run([sys.executable, self.jolt_path, tmp],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=env, timeout=300)
        except subprocess.TimeoutExpired:
            self.out_write("超时（300 秒）\n", "err")
            self.lbl.config(text="超时")
            return
        if p.stdout:
            self.out_write(p.stdout)
        if p.stderr:
            self.out_write(p.stderr, "err")
        self.lbl.config(text=("完成" if p.returncode == 0 else f"失败（退出码 {p.returncode}）")
                        + "  Ctrl+Enter 再跑")

    def save(self):
        p = filedialog.asksaveasfilename(
            title="保存脚本", defaultextension=".jol",
            filetypes=[("Jolt", "*.jol")], initialfile="积木脚本.jol")
        if not p:
            return
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.build_code())
        self.lbl.config(text="已保存 " + os.path.basename(p))

    # ---------- 工程（积木本身） ----------
    def save_project(self):
        p = filedialog.asksaveasfilename(
            title="保存积木工程", defaultextension=".jolb",
            filetypes=[("Jolt 积木工程", "*.jolb")], initialfile="我的积木.jolb")
        if not p:
            return
        data = {
            "format": "jolt-blocks/1",
            "blocks": [{"kind": b.kind, "params": b.params, "depth": b.depth}
                       for b in self.blocks],
        }
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        self.project_path = p
        self.lbl.config(text="工程已保存 " + os.path.basename(p))

    def open_project(self):
        p = filedialog.askopenfilename(
            title="打开积木工程",
            filetypes=[("Jolt 积木工程", "*.jolb"), ("全部", "*.*")])
        if not p:
            return
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as ex:
            messagebox.showerror("Jolt Blocks", "读不了这个工程：\n" + str(ex))
            return
        raw = data.get("blocks") if isinstance(data, dict) else data
        if not isinstance(raw, list):
            messagebox.showerror("Jolt Blocks", "工程格式不对：缺少 blocks")
            return
        self.blocks = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind", "")
            if kind not in TEMPLATES:
                continue
            self.blocks.append(Block(kind, item.get("params") or {},
                                     int(item.get("depth") or 0)))
        self.project_path = p
        self.selected = len(self.blocks) - 1 if self.blocks else None
        self.refresh()
        self.lbl.config(text=f"已打开 {os.path.basename(p)}（{len(self.blocks)} 块）")


def main(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    # 作为插件放在 plugins/blocks/ 下：从当前目录往上找 jolt.py
    jolt_path = None
    probe = here
    for _ in range(4):
        cand = os.path.join(probe, "jolt.py")
        if os.path.isfile(cand):
            jolt_path = cand
            break
        probe = os.path.dirname(probe)
    if not jolt_path:
        jolt_path = os.path.join(here, "jolt.py")
    root = tk.Tk()
    App(root, jolt_path)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
