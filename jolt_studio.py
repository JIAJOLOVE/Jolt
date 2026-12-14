#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt Studio —— 编辑器 + 文件树 + 多标签 + 运行 + token 统计。

    jolt studio              打开工作室
    jolt studio 目录         左边的文件树从这个目录开始
    jolt studio 文件.jol     打开并载入

零依赖，全部 tkinter。
"""
import ctypes
import io
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import jolt
import jolt_ai

try:
    import tkinter as tk
    from tkinter import filedialog, simpledialog, font as tkfont, messagebox, ttk
except ImportError:
    tk = None

BG = "#1b1c1f"
PANEL = "#212328"
CARD = "#24262a"
LINE = "#33363c"
FG = "#d7d9dd"
MUTED = "#8b9099"
ACCENT = "#4db6ac"
WARN = "#d9a441"
ERR = "#d97b7b"
SEL = "#2f3238"

KW = {"let", "if", "else", "for", "in", "where", "break", "continue",
      "and", "or", "not", "true", "false", "macro", "include", "each"}
VERBS = {"sc", "look", "shoot", "read", "put", "draw", "open", "act",
         "vec", "gen", "edit", "paint",
         "to", "screen", "path", "mount", "budget", "commit",
         "append", "new", "order", "recursive", "信标"}
TYPES = {"string", "int", "float", "bool", "file", "list", "object", "map",
         "point", "array", "ptr"}
KINDS = {"wenben", "code", "data", "image", "office", "bin"}
BUILTINS = {"abs", "args", "avg", "ceil", "count", "endswith", "esc", "exists",
            "floor", "has", "has_arg", "imagegen", "imageedit", "input", "input_all", "index", "join",
            "keys", "len", "lower", "max", "min", "nl", "num", "opt", "pad",
            "read", "replace", "chars", "regex_replace", "json", "shell", "setptr", "refs", "deref", "repaint", "reverse", "round", "syntax_ok", "tag", "tagc", "strip_fence", "vectorize",
            "vec", "gen", "edit", "paint", "can_gen", "can_ai", "basename", "dirname",
            "slice", "sort", "split", "split_ws", "sqrt", "startswith", "str",
            "strip_fence", "sum", "tab", "tag", "tagc", "trim", "upper",
            "values"}

COMMENT = "//"
INDENT = "    "


def indent_lines(lines):
    """Tab：非空行整体缩进一级，空行不碰（VSCode 也这样）"""
    return [INDENT + s if s.strip() else s for s in lines]


def dedent_lines(lines):
    """Shift+Tab：去掉行首一级缩进；不够一级就把行首空白清掉"""
    out = []
    for s in lines:
        if s.startswith(INDENT):
            out.append(s[len(INDENT):])
        elif s[:1] in (" ", "\t"):
            out.append(s.lstrip(" \t"))
        else:
            out.append(s)
    return out


def auto_indent_width(line):
    """Enter 之后新行缩进几个空格：跟上这一行；以 { 结尾多一级；本行以 } 开头少一级。

    注释行（// 开头）不参与判断——里面写个 { 不该把下一行推深。
    """
    stripped = line.lstrip(" ")
    indent = len(line) - len(stripped)
    if stripped.startswith(COMMENT):
        return indent
    if stripped.startswith("}"):
        return max(0, indent - len(INDENT))
    if stripped.rstrip().endswith("{"):
        return indent + len(INDENT)
    return indent


def toggle_comment_lines(lines):
    """VSCode 的 Ctrl+/：整块都注释了就取消，否则每行加 // ——缩进不动，空行不动。

    加的时候补「// 」一个空格，取消的时候连那个空格一起去掉，
    所以按两次能回到原样。
    """
    def body(s):
        return s.lstrip(" \t")

    indents = [len(s) - len(body(s)) for s in lines]
    bodies = [body(s) for s in lines]
    real = [b for b in bodies if b.strip()]
    if not real:
        return list(lines)
    commented = all(b.startswith(COMMENT) for b in real)

    out = []
    for s, ind, b in zip(lines, indents, bodies):
        if not b.strip():
            out.append(s)
            continue
        prefix = s[:ind]
        if not commented:
            out.append(prefix + COMMENT + " " + b)
        elif b.startswith(COMMENT + " "):
            out.append(prefix + b[len(COMMENT) + 1:])
        else:
            out.append(prefix + b[len(COMMENT):])
    return out

TEXT_EXT = (".jol", ".jolh", ".md", ".txt", ".json", ".py", ".cmd", ".ps1")
SKIP_DIRS = {".git", ".jol-cache", "__pycache__", "dist", "node_modules",
             ".vscode", ".github"}


def icon_path():
    """窗口和任务栏图标：开发时在 assets/，打包后在 _MEIPASS/assets/"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "assets", "jolt.ico")
    return path if os.path.exists(path) else None


def enable_dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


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


class Tab:
    """一个打开的文件"""

    def __init__(self, path, frame, text, numbers):
        self.path = path
        self.frame = frame
        self.text = text
        self.numbers = numbers
        self.dirty = False


def lint_src(src):
    """静态检查：只读代码，不调模型。返回 [(行号, 级别, 说明)]"""
    out = []
    lines = src.split("\n")
    descs = {}
    depth_for = 0
    for i, raw in enumerate(lines, 1):
        line = raw.split("//")[0]
        st = line.strip()
        if not st:
            continue

        # 1) 字符串里写了反斜杠 n
        if chr(92) + "n" in st and '"' in st:
            out.append((i, "warn", "字符串不转义，反斜杠 n 会原样输出；换行用 nl() 或多行 put"))

        # 2) while 不存在
        if st.startswith("while"):
            out.append((i, "err", "Jolt 没有 while，用 for 或改写逻辑"))

        # 3) 循环里调模型
        if st.startswith("for "):
            depth_for += 1
        if st == "}":
            depth_for = max(0, depth_for - 1)
        if st.startswith("sc ") and "each" not in st and depth_for:
            out.append((i, "warn", "循环里逐条调模型：改用 sc ... each 批量，省 N-1 次请求"))

        # 4) 描述符看着是纯计算
        if st.startswith("sc ") and '"' in st:
            d = st.split('"')[1] if st.count('"') >= 2 else ""
            for word, hint in (("排序", "sort"), ("求和", "sum"), ("统计", "count"),
                               ("最长", "循环比较"), ("最大", "循环比较"), ("最小", "循环比较")):
                if word in d:
                    out.append((i, "warn", f"「{word}」内建函数能做（{hint}），不必花 token"))
                    break
            if d:
                descs.setdefault(d, []).append(i)

        # 5) 素材是写死的字符串
        if st.startswith("sc ") and st.count('"') >= 4:
            out.append((i, "info", "素材是写死的字符串：放进文件用 read() 更好维护"))

    # 6) index() 的结果直接当索引用
    for i, raw in enumerate(lines, 1):
        st = raw.split("//")[0]
        if "index(" in st and "[" in st and st.find("[") < st.find("index("):
            out.append((i, "warn", "index() 找不到会返回 0，而 0 不是合法下标（索引从 1 开始）"))

    # 7) read() 之前没有做过检查
    if "read(" in src and "exists(" not in src:
        for i, raw in enumerate(lines, 1):
            if "read(" in raw.split("//")[0]:
                out.append((i, "info", "读取前没检查存在：文件不在会直接报错，可先用 exists()"))
                break

    # 8) put 到文件但路径没有目录
    for i, raw in enumerate(lines, 1):
        st = raw.split("//")[0]
        if "path:" in st and '"' in st:
            tail = st.split("path:", 1)[1]
            if '"' in tail and "/" not in tail and chr(92) not in tail:
                out.append((i, "info", "路径没有目录：文件会落在脚本所在目录，确认是有意的"))

    # 9) for i in 1..len(x) 但循环里没用到 i
    for i, raw in enumerate(lines, 1):
        st = raw.split("//")[0].strip()
        if st.startswith("for ") and "1..len(" in st.replace(" ", ""):
            var = st.split()[1] if len(st.split()) > 1 else ""
            block_end = min(i + 12, len(lines))
            body = "\n".join(lines[i:block_end])
            body = body.split("}")[0]
            if var and var not in body:
                out.append((i, "info", f"循环变量 {var} 没用过：可以直接 for x in 列表"))

    # 10) 同一描述符重用
    for d, ls in descs.items():
        if len(ls) > 1:
            out.append((ls[1], "info",
                        f"同一描述符出现 {len(ls)} 次（行 {', '.join(map(str, ls))}），可考虑 sc ... each"))

    out.sort(key=lambda x: (x[0], x[1] != "err"))
    return out


class Studio:
    def __init__(self, target=None):
        self.q = queue.Queue()
        self.tabs = {}            # 绝对路径 -> Tab
        self.order = []           # 标签顺序
        self.root_dir = None
        self.running = False
        self.calls = 0
        self.tok_in = 0
        self.tok_out = 0
        self.started = 0.0
        self.stdin_text = ""
        self.fsize = 11           # 编辑器字号，Ctrl+加号/减号 调
        self._find = ""           # 上一次查找的词

        self.root = tk.Tk()
        self.root.title("Jolt Studio")
        self.root.geometry("1180x760")
        self.root.minsize(900, 560)
        self.root.configure(bg=BG)
        dark_title(self.root.winfo_id())
        ico = icon_path()
        if ico:
            try:
                self.root.iconbitmap(ico)      # 不然任务栏是 tk 默认的羽毛
            except tk.TclError:
                pass

        self.ui = self._pick("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")
        self.mono = self._pick("Cascadia Mono", "Consolas", "Courier New")

        self._build()
        self._bind_keys()

        if target:
            if os.path.isdir(target):
                self._set_root(target)
            elif os.path.isfile(target):
                self._set_root(os.path.dirname(os.path.abspath(target)))
                self.open_path(target)
        if not self.tabs:
            self.new_file()
        if os.environ.get("JOLT_STUDIO_AUTORUN") == "1":
            self.root.after(500, self.run_code)
        self.root.after(80, self._poll)

    def _pick(self, *names):
        fams = set(tkfont.families(self.root))
        for n in names:
            if n in fams:
                return n
        return "TkDefaultFont"

    # ---------------- 界面 ----------------
    def _build(self):
        # 工具栏
        bar = tk.Frame(self.root, bg=PANEL, height=44)
        bar.pack(fill="x")
        bar.pack_propagate(False)

        def btn(text, cmd, accent=False):
            b = tk.Button(bar, text=text, command=cmd, bd=0,
                          bg=ACCENT if accent else PANEL,
                          fg="#101315" if accent else FG,
                          activebackground=ACCENT if accent else SEL,
                          activeforeground="#101315" if accent else FG,
                          font=(self.ui, 10), padx=12, pady=4, cursor="hand2")
            b.pack(side="left", padx=(8, 0), pady=7)
            return b

        btn("新建  Ctrl+N", self.new_file)
        btn("打开  Ctrl+O", self.open_file)
        btn("打开文件夹", self.open_folder)
        btn("保存  Ctrl+S", self.save_file)
        btn("运行  Ctrl+Enter", self.run_code, accent=True)
        btn("☰", self.toggle_side)

        def tools_menu():
            m = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=FG,
                        activebackground=SEL, activeforeground=FG, bd=0)
            m.add_command(label="输入（给脚本喂数据）", command=self.edit_input)
            m.add_command(label="AI 帮写", command=self.ai_write)
            m.add_separator()
            m.add_command(label="另存为   Ctrl+Shift+S", command=self.save_as)
            m.add_command(label="跳转到行   Ctrl+G", command=self.goto_line)
            m.add_command(label="查找下一个   Ctrl+F", command=self.find_next)
            m.add_command(label="快捷键一览", command=self.shortcuts)
            m.add_separator()
            m.add_command(label="配置模型", command=self.open_setup)
            m.tk_popup(bar.winfo_rootx() + 8, bar.winfo_rooty() + bar.winfo_height())

        tk.Button(bar, text="工具 ▾", command=tools_menu, bd=0, bg=PANEL, fg=FG,
                  activebackground=SEL, activeforeground=FG, font=(self.ui, 10),
                  padx=12, pady=4, cursor="hand2").pack(side="left", padx=(8, 0), pady=7)
        self.lbl_title = tk.Label(bar, text="", bg=PANEL, fg=MUTED,
                                  font=(self.ui, 9))
        self.lbl_title.pack(side="right", padx=12)

        # 状态栏（先占位）
        foot = tk.Frame(self.root, bg=PANEL, height=28)
        foot.pack(side="bottom", fill="x")
        foot.pack_propagate(False)
        self.lbl_model = tk.Label(foot, text="", bg=PANEL, fg=MUTED,
                                  font=(self.ui, 9))
        self.lbl_model.pack(side="left", padx=12)
        self.lbl_pos = tk.Label(foot, text="行 1, 列 1", bg=PANEL, fg=MUTED,
                                font=(self.ui, 9))
        self.lbl_pos.pack(side="left", padx=12)
        self.lbl_stats = tk.Label(foot, text="", bg=PANEL, fg=MUTED,
                                  font=(self.ui, 9))
        self.lbl_stats.pack(side="right", padx=12)

        # 主体：左树 + 右编辑
        split = tk.PanedWindow(self.root, orient="horizontal", bg=LINE,
                               sashwidth=4, bd=0, showhandle=False)
        split.pack(fill="both", expand=True)

        side = tk.Frame(split, bg=PANEL, width=240)
        side.pack_propagate(False)
        tk.Label(side, text="资源管理器", bg=PANEL, fg=MUTED,
                 font=(self.ui, 9), anchor="w").pack(fill="x", padx=12, pady=(8, 4))
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Side.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=FG, borderwidth=0, rowheight=24,
                        font=(self.ui, 10))
        style.map("Side.Treeview", background=[("selected", SEL)])
        self.tree = ttk.Treeview(side, show="tree", style="Side.Treeview")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewOpen>>", self._on_tree_open)
        self.tree.bind("<Button-3>", self._tree_menu)
        self.tree.bind("<ButtonRelease-1>", self._on_tree_click)
        self.tree.bind("<Double-1>", self._on_tree_double)
        self.tree.bind("<Return>", self._on_tree_double)
        self.split, self.side = split, side
        split.add(side, minsize=160)

        right = tk.Frame(split, bg=BG)
        self.right = right
        split.add(right, minsize=520)

        # 上下可拖：上面编辑器，下面输出。小窗时也不会把输出挤没
        vpane = tk.PanedWindow(right, orient="vertical", bg=LINE,
                               sashwidth=4, bd=0, showhandle=False)
        vpane.pack(fill="both", expand=True)

        out_wrap = tk.Frame(vpane, bg=BG, height=170)
        out_wrap.pack_propagate(False)
        head = tk.Frame(out_wrap, bg=BG)
        head.pack(fill="x", padx=12, pady=(6, 2))
        tk.Label(head, text="输出", bg=BG, fg=MUTED,
                 font=(self.ui, 9)).pack(side="left")
        self.lbl_state = tk.Label(head, text="就绪", bg=BG, fg=MUTED,
                                  font=(self.ui, 9))
        self.lbl_state.pack(side="right")
        self.out = tk.Text(out_wrap, bg=PANEL, fg=FG, bd=0, highlightthickness=0,
                           wrap="word", font=(self.mono, 10), padx=12, pady=8,
                           height=5, state="disabled")
        self.out.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        # 图片预览层（和文本互斥显示）
        self.out_img_wrap = tk.Frame(out_wrap, bg=PANEL)
        self.out_img = tk.Label(self.out_img_wrap, bg=PANEL, bd=0)
        self.out_img.pack(expand=True)
        self._preview_photo = None

        self.out.tag_configure("err", foreground=ERR)     # 红：跑不下去
        self.out.tag_configure("warn", foreground=WARN)   # 黄：能跑但可疑

        # 右下角提醒台：纯静态检查，不花 token
        tips = tk.Frame(out_wrap, bg=BG, width=260)
        tips.pack(side="right", fill="y", padx=(0, 12), pady=(0, 8))
        tips.pack_propagate(False)
        tk.Label(tips, text="提醒", bg=BG, fg=MUTED,
                 font=(self.ui, 9), anchor="w").pack(fill="x")
        self.tips = tk.Text(tips, bg=PANEL, fg=FG, bd=0, highlightthickness=0,
                            wrap="word", font=(self.ui, 9), padx=8, pady=6,
                            state="disabled", width=30)
        self.tips.pack(fill="both", expand=True, pady=(2, 0))
        self.tips.tag_configure("t_warn", foreground=WARN)
        self.tips.tag_configure("t_info", foreground=MUTED)

        # 标签页
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=PANEL, foreground=MUTED,
                        padding=(12, 5), borderwidth=0, font=(self.ui, 9))
        style.map("TNotebook.Tab",
                  background=[("selected", BG)],
                  foreground=[("selected", FG)])
        self.nb = ttk.Notebook(vpane, style="TNotebook")
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._on_tab_changed())
        self.nb.bind("<Button-1>", self._on_tab_click)

        vpane.add(self.nb, minsize=200, stretch="always")
        vpane.add(out_wrap, minsize=90, stretch="never")

        self._refresh_model()

    def _bind_keys(self):
        r = self.root
        r.bind("<Control-n>", lambda e: (self.new_file(), "break")[1])
        r.bind("<Control-o>", lambda e: (self.open_file(), "break")[1])
        r.bind("<Control-s>", lambda e: (self.save_file(), "break")[1])
        r.bind("<Control-Shift-S>", lambda e: (self.save_as(), "break")[1])
        r.bind("<Control-w>", lambda e: (self.close_tab(), "break")[1])
        r.bind("<Control-b>", lambda e: (self.toggle_side(), "break")[1])
        r.bind("<Control-Return>", lambda e: (self.run_code(), "break")[1])
        r.bind("<Control-slash>", lambda e: (self.toggle_comment(), "break")[1])
        r.bind("<Control-d>", lambda e: (self.duplicate_line(), "break")[1])
        r.bind("<Control-Shift-K>", lambda e: (self.delete_line(), "break")[1])
        r.bind("<Control-g>", lambda e: (self.goto_line(), "break")[1])
        r.bind("<Control-f>", lambda e: (self.find_next(), "break")[1])
        r.bind("<Control-y>", lambda e: (self.redo(), "break")[1])
        r.bind("<Control-equal>", lambda e: (self.zoom(1), "break")[1])
        r.bind("<Control-plus>", lambda e: (self.zoom(1), "break")[1])
        r.bind("<Control-minus>", lambda e: (self.zoom(-1), "break")[1])
        r.bind("<Control-Key-0>", lambda e: (self.zoom(0), "break")[1])

    # ---------------- 文件树 ----------------
    def _tree_menu(self, evt):
        """右键：新建文件 / 新建文件夹 / 刷新"""
        iid = self.tree.identify_row(evt.y)
        target = self.root_dir
        if iid:
            try:
                v = self.tree.item(iid, "values")
                if v and v[0]:
                    target = v[0] if os.path.isdir(v[0]) else os.path.dirname(v[0])
            except tk.TclError:
                pass
        if not target:
            return
        m = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=FG,
                    activebackground=SEL, activeforeground=FG, bd=0)

        def new_file():
            name = simpledialog.askstring("新建文件", "文件名（可省略 .jol）：",
                                          parent=self.root)
            if not name:
                return
            if not name.lower().endswith((".jol", ".jolh", ".md", ".txt")):
                name += ".jol"
            p = os.path.join(target, name)
            try:
                with open(p, "w", encoding="utf-8", newline="\n") as f:
                    f.write("")
            except OSError as ex:
                messagebox.showerror("Jolt", f"建不了：{ex}")
                return
            self._set_root(self.root_dir)
            self.open_path(p)

        def new_dir():
            name = simpledialog.askstring("新建文件夹", "文件夹名：", parent=self.root)
            if not name:
                return
            try:
                os.makedirs(os.path.join(target, name), exist_ok=True)
            except OSError as ex:
                messagebox.showerror("Jolt", f"建不了：{ex}")
                return
            self._set_root(self.root_dir)

        m.add_command(label="新建文件", command=new_file)
        m.add_command(label="新建文件夹", command=new_dir)
        m.add_separator()
        m.add_command(label="刷新", command=lambda: self._set_root(self.root_dir))
        m.add_command(label="在资源管理器中显示",
                      command=lambda: os.startfile(target))
        m.tk_popup(evt.x_root, evt.y_root)

    def _set_root(self, d):
        self.root_dir = os.path.abspath(d)
        self.tree.delete(*self.tree.get_children())
        node = self.tree.insert("", "end", text="  " + os.path.basename(self.root_dir) or self.root_dir,
                                open=True, values=[self.root_dir])
        self._fill_node(node, self.root_dir)
        self.lbl_title.config(text=self.root_dir)

    def _fill_node(self, node, path):
        try:
            entries = sorted(os.listdir(path),
                             key=lambda n: (not os.path.isdir(os.path.join(path, n)), n.lower()))
        except OSError:
            return
        for name in entries:
            if name in SKIP_DIRS or name.startswith("."):
                continue
            full = os.path.join(path, name)
            is_dir = os.path.isdir(full)
            if not is_dir and not name.lower().endswith(TEXT_EXT):
                continue
            child = self.tree.insert(node, "end",
                                     text=("  " if is_dir else "    ") + name,
                                     values=[full], open=False)
            if is_dir:
                self.tree.insert(child, "end", text="…", values=[""])  # 占位，展开时才填

    def _on_tree_open(self, _evt=None):
        """点箭头展开时补填子节点。

        不能用 focus()：点箭头不会把焦点移到那个节点上，所以常常「展不开」。
        这里直接扫一遍所有已展开的节点。
        """
        def walk(parent):
            for kid in self.tree.get_children(parent):
                if self.tree.item(kid, "open"):
                    vals = self.tree.item(kid, "values")
                    kids = self.tree.get_children(kid)
                    if (vals and vals[0] and len(kids) == 1
                            and self.tree.item(kids[0], "text") == "…"):
                        self.tree.delete(kids[0])
                        self._fill_node(kid, vals[0])
                walk(kid)
        walk("")

    def toggle_side(self):
        """收起/展开资源管理器（Ctrl+B）"""
        if getattr(self, "side_visible", True):
            self.split.forget(self.side)
            self.side_visible = False
        else:
            self.split.add(self.side, minsize=160, before=self.right)
            self.side_visible = True

    def _on_tree_double(self, _evt=None):
        node = self.tree.focus()
        if node:
            vals = self.tree.item(node, "values")
            path = vals[0] if vals else ""
            if path and os.path.isdir(path):
                opened = self.tree.item(node, "open")
                self.tree.item(node, open=not opened)
                self._on_tree_open()
                return
        if not node:
            return
        vals = self.tree.item(node, "values")
        if not vals or not vals[0]:
            return
        path = vals[0]
        if os.path.isfile(path):
            self.open_path(path)
        else:
            self.tree.item(node, open=not self.tree.item(node, "open"))
            self._on_tree_open()

    def open_folder(self):
        d = filedialog.askdirectory(title="打开文件夹")
        if d:
            self._set_root(d)

    # ---------------- 标签 ----------------
    def _current(self):
        cur = self.nb.select()
        for t in self.tabs.values():
            if str(t.frame) == cur:
                return t
        return None

    def _on_tab_changed(self):
        t = self._current()
        if t:
            t.text.focus_set()
            self._update_pos(t)
            self._mark_title()

    def _tab_label(self, t):
        name = os.path.basename(t.path) if t.path else "未命名"
        return ("● " + name if t.dirty else name) + "  ✕"

    def _on_tab_click(self, evt):
        """点标签右边的 ✕ 就关掉它"""
        try:
            idx = self.nb.index(f"@{evt.x},{evt.y}")
        except tk.TclError:
            return
        box = self.nb.bbox(idx)
        if not box:
            return
        if evt.x > box[0] + box[2] - 22:
            self.nb.select(idx)
            self.close_tab()

    def new_file(self):
        t = self._add_tab(None, "")
        if t and len(self.tabs) == 1:
            demo = ('// 欢迎使用 Jolt Studio\n'
                    '// 改点东西，按 Ctrl+Enter 运行。\n\n'
                    'string text = "这家店的汤太咸了，但老板人很好"\n\n'
                    'sc - "提取关键词" text -> list[string] keys\n'
                    'sc - "判断情感" text -> "positive"|"negative"|"neutral" mood\n\n'
                    'put - join(slice(keys, 1, 3), " ") to screen\n'
                    'put - mood to screen\n')
            t.text.insert("1.0", demo)
            t.text.edit_modified(False)
            t.dirty = False
            self.highlight(t)
            self._renumber(t)
        return t

    def open_file(self):
        p = filedialog.askopenfilename(
            title="打开 .jol", filetypes=[("Jolt", "*.jol"), ("全部", "*.*")])
        if p:
            self.open_path(p)

    def open_path(self, path):
        path = os.path.abspath(path)
        if path in self.tabs:
            t = self.tabs[path]
            self.nb.select(t.frame)
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                src = f.read()
        except OSError as ex:
            messagebox.showerror("Jolt", f"打不开：{ex}")
            return
        self._add_tab(path, src)

    def _add_tab(self, path, src):
        frame = tk.Frame(self.nb, bg=BG)
        wrap = tk.Frame(frame, bg=BG)
        wrap.pack(fill="both", expand=True)

        numbers = tk.Text(wrap, width=4, bg=BG, fg="#4a4f58", bd=0,
                          highlightthickness=0, font=(self.mono, self.fsize),
                          padx=4, pady=10, takefocus=0, state="disabled")
        numbers.pack(side="left", fill="y")

        text = tk.Text(wrap, bg=BG, fg=FG, insertbackground=ACCENT, bd=0,
                       highlightthickness=0, wrap="none", font=(self.mono, self.fsize),
                       undo=True, selectbackground=SEL, padx=10, pady=10)
        text.pack(side="left", fill="both", expand=True)

        sb = tk.Scrollbar(wrap, command=text.yview, width=12, bg=PANEL,
                          troughcolor=BG, bd=0)
        sb.pack(side="right", fill="y")
        text.config(yscrollcommand=lambda a, b: (sb.set(a, b), self._sync_scroll(text, numbers)))

        t = Tab(path, frame, text, numbers)
        for tag, opt in (
                ("kw", {"foreground": "#c792ea"}),
                ("verb", {"foreground": ACCENT, "font": (self.mono, self.fsize, "bold")}),
                ("type", {"foreground": "#82aaff"}),
                ("kind", {"foreground": WARN}),
                ("builtin", {"foreground": "#a5d6a7"}),
                ("str", {"foreground": "#c3e88d"}),
                ("cmt", {"foreground": "#5f6672",
                         "font": (self.mono, max(8, self.fsize - 1), "italic")}),
                ("num", {"foreground": "#f78c6c"})):
            text.tag_configure(tag, **opt)

        text.insert("1.0", src)
        text.edit_modified(False)
        text.bind("<<Modified>>", lambda e, tb=t: self._on_modified(tb))
        text.bind("<KeyRelease>", lambda e, tb=t: self._update_pos(tb))
        text.bind("<ButtonRelease-1>", lambda e, tb=t: self._update_pos(tb))
        # Tab / Shift+Tab / Enter 要在控件自己身上拦，类绑定会先把 Tab 当制表符插进去
        text.bind("<Tab>", lambda e, tb=t: self._indent_key(tb, False))
        text.bind("<Shift-Tab>", lambda e, tb=t: self._indent_key(tb, True))
        text.bind("<Return>", lambda e, tb=t: self._on_enter(tb))
        # 自动补全：打字时筛选，上下移动，回车/Tab 采纳，Esc 关闭
        text.bind("<KeyRelease>", lambda e, tb=t: self._ac_update(tb, e), add="+")
        text.bind("<Up>", lambda e, tb=t: self._ac_move(tb, -1))
        text.bind("<Down>", lambda e, tb=t: self._ac_move(tb, 1))
        text.bind("<Escape>", lambda e, tb=t: self._ac_escape(tb))
        text.bind("<Button-1>", lambda e, tb=t: self._ac_close(), add="+")

        self.nb.add(frame, text=self._tab_label(t))
        self.tabs[path] = t
        self.order.append(path)
        self.nb.select(frame)
        self._renumber(t)
        self.highlight(t)
        self._update_pos(t)
        self._mark_title()
        return t

    def close_tab(self):
        t = self._current()
        if not t:
            return
        if t.dirty:
            r = messagebox.askyesnocancel("Jolt", f"{os.path.basename(t.path or '未命名')} 还没保存，关闭吗？")
            if r is None:
                return
            if r:
                self.save_file()
        idx = self.nb.index(t.frame)
        self.nb.forget(t.frame)
        self.tabs.pop(t.path, None)
        if t.path in self.order:
            self.order.remove(t.path)
        if not self.tabs:
            self.new_file()

    # ---------------- 编辑 ----------------
    def _on_modified(self, t):
        self._tip_timer()
        if not t.text.edit_modified():
            return
        t.text.edit_modified(False)
        if not t.dirty:
            t.dirty = True
            self.nb.tab(t.frame, text=self._tab_label(t))
        self.highlight(t)
        self._renumber(t)

    def _renumber(self, t):
        n = int(t.text.index("end-1c").split(".")[0])
        t.numbers.config(state="normal")
        t.numbers.delete("1.0", "end")
        t.numbers.insert("1.0", "\n".join(str(i) for i in range(1, n + 1)))
        t.numbers.config(state="disabled")
        self._sync_scroll(t.text, t.numbers)

    def _sync_scroll(self, text, numbers):
        try:
            numbers.yview_moveto(text.yview()[0])
        except tk.TclError:
            pass

    def highlight(self, t):
        text = t.text.get("1.0", "end-1c")
        for tag in ("kw", "verb", "type", "kind", "builtin", "str", "cmt", "num"):
            t.text.tag_remove(tag, "1.0", "end")

        def mark(tag, pattern):
            for m in re.finditer(pattern, text):
                t.text.tag_add(tag, f"1.0+{m.start()}c", f"1.0+{m.end()}c")

        mark("cmt", r"//[^\n]*")
        mark("str", r'"(?:[^"\\]|\\.)*"')
        for tag, words in (("kw", KW), ("verb", VERBS), ("type", TYPES),
                           ("kind", KINDS), ("builtin", BUILTINS)):
            if words:
                mark(tag, r"\b(" + "|".join(sorted(words)) + r")\b")
        mark("num", r"\b\d+(?:\.\d+)?\b")

    # ---------------- 自动补全 ----------------
    def _ac_words(self):
        kw = ["let", "if", "else", "for", "in", "where", "break", "continue",
              "macro", "include", "each", "and", "or", "not", "true", "false",
              "budget", "commit", "信标", "智能信标"]
        return kw + sorted(TYPES) + sorted(VERBS) + sorted(BUILTINS)

    def _ac_prefix(self, t):
        text = t.text
        line = text.index("insert").split(".")[0]
        s = text.get(line + ".0", "insert")
        m = re.search(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*$", s)
        return m.group(0) if m else ""

    def _ac_items(self, t, p):
        pl = p.lower()
        seen = set()
        out = []
        src = t.text.get("1.0", "end-1c")
        dyn = []
        for m in re.finditer(r"macro\s+([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)", src):
            dyn.append(m.group(1))
        for m in re.finditer(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*", src):
            dyn.append(m.group(0))
        for w in self._ac_words() + dyn:
            if w != p and w.lower().startswith(pl) and w not in seen:
                seen.add(w)
                out.append(w)
                if len(out) >= 80:
                    break
        return out

    def _ac_ensure(self):
        if getattr(self, "_ac_win", None):
            return
        self._ac_win = tk.Toplevel(self.root)
        self._ac_win.withdraw()
        self._ac_win.overrideredirect(True)
        self._ac_win.configure(bg=PANEL)
        self._ac_lb = tk.Listbox(
            self._ac_win, bg=PANEL, fg=FG, bd=0, highlightthickness=1,
            highlightcolor=ACCENT, activestyle="none", selectmode="browse",
            font=(self.mono, self.fsize), width=24, height=8, exportselection=False)
        self._ac_lb.pack(fill="both", expand=True)
        self._ac_lb.bind("<ButtonRelease-1>", lambda e: self._ac_click())

    def _ac_show(self, t, p, items):
        self._ac_ensure()
        self._ac_items_now = items
        self._ac_lb.delete(0, "end")
        for it in items:
            self._ac_lb.insert("end", it)
        self._ac_lb.selection_clear(0, "end")
        self._ac_lb.selection_set(0)
        self._ac_lb.activate(0)
        bbox = t.text.bbox("insert")
        if not bbox:
            return
        x = t.text.winfo_rootx() + bbox[0]
        y = t.text.winfo_rooty() + bbox[1] + bbox[3] + 2
        self._ac_lb.config(height=min(8, len(items)))
        self._ac_win.geometry("+%d+%d" % (x, y))
        self._ac_win.deiconify()
        self._ac_win.lift()
        self._ac_tb = t
        self._ac_word = p
        self._ac_open = True

    def _ac_close(self):
        if getattr(self, "_ac_open", False):
            try:
                self._ac_win.withdraw()
            except tk.TclError:
                pass
        self._ac_open = False

    def _ac_move(self, t, d):
        if not getattr(self, "_ac_open", False):
            return None
        n = self._ac_lb.size()
        if n == 0:
            return "break"
        cur = self._ac_lb.curselection()
        i = (cur[0] if cur else 0) + d
        i = max(0, min(n - 1, i))
        self._ac_lb.selection_clear(0, "end")
        self._ac_lb.selection_set(i)
        self._ac_lb.activate(i)
        self._ac_lb.see(i)
        return "break"

    def _ac_escape(self, t):
        if getattr(self, "_ac_open", False):
            self._ac_close()
            return "break"
        return None

    def _ac_accept(self, t):
        if not getattr(self, "_ac_open", False) or getattr(self, "_ac_tb", None) is not t:
            return False
        cur = self._ac_lb.curselection()
        if not cur:
            self._ac_close()
            return False
        word = self._ac_items_now[cur[0]]
        n = len(getattr(self, "_ac_word", ""))
        try:
            t.text.delete("insert - %dc" % n, "insert")
        except tk.TclError:
            pass
        t.text.insert("insert", word)
        self._ac_close()
        self._update_pos(t)
        return True

    def _ac_click(self):
        t = getattr(self, "_ac_tb", None)
        if t is not None:
            self._ac_accept(t)

    def _ac_update(self, t, e):
        try:
            ch = getattr(e, "char", "")
            if ch:
                word = ch.isalnum() or ch == "_" or ord(ch) > 127
                if not word:
                    self._ac_close()
                    return
            p = self._ac_prefix(t)
            if not p:
                self._ac_close()
                return
            if not ch and not getattr(self, "_ac_open", False):
                return
            items = self._ac_items(t, p)
            if not items:
                self._ac_close()
                return
            self._ac_show(t, p, items)
        except tk.TclError:
            pass

    def _update_pos(self, t):
        try:
            line, col = t.text.index("insert").split(".")
            self.lbl_pos.config(text=f"行 {line}, 列 {int(col) + 1}")
        except (tk.TclError, ValueError):
            pass

    # ---------------- 编辑：行级操作 ----------------
    def _line_range(self, t):
        """返回 (Text, 起始行, 结束行)：有选区就按选区，没选区就是当前行"""
        text = t.text
        try:
            first = int(text.index("sel.first").split(".")[0])
            last = int(text.index("sel.last").split(".")[0])
            # 选区正好停在行首时，那一行其实没被选中
            if first != last and text.index("sel.last").split(".")[1] == "0":
                last -= 1
        except tk.TclError:
            first = last = int(text.index("insert").split(".")[0])
        return text, first, last

    def _replace_lines(self, t, first, last, new):
        text = t.text
        text.delete(f"{first}.0", f"{last}.end")
        text.insert(f"{first}.0", "\n".join(new))
        self.highlight(t)
        self._renumber(t)
        self._update_pos(t)

    def toggle_comment(self):
        """Ctrl+/：注释或取消注释选中的行；没选中就当前行。和 VSCode 一致"""
        t = self._current()
        if not t:
            return
        text, first, last = self._line_range(t)
        lines = [text.get(f"{i}.0", f"{i}.end") for i in range(first, last + 1)]
        new = toggle_comment_lines(lines)
        if new != lines:
            self._replace_lines(t, first, last, new)

    def indent_selection(self, outdent=False):
        """整块缩进 / 反缩进（Tab、Shift+Tab 走这里）"""
        t = self._current()
        if not t:
            return
        text, first, last = self._line_range(t)
        lines = [text.get(f"{i}.0", f"{i}.end") for i in range(first, last + 1)]
        new = dedent_lines(lines) if outdent else indent_lines(lines)
        if new != lines:
            self._replace_lines(t, first, last, new)

    def _indent_key(self, t, outdent):
        """有选区就整块缩进；没选区时 Tab 插一级、Shift+Tab 反缩进当前行"""
        if not outdent and self._ac_accept(t):
            return "break"
        if outdent or t.text.tag_ranges("sel"):
            self.indent_selection(outdent)
        else:
            t.text.insert("insert", INDENT)
            self._update_pos(t)
        return "break"

    def _on_enter(self, t):
        """Enter 自动缩进：{ 后面多一级，} 开头少一级"""
        if self._ac_accept(t):
            return "break"
        text = t.text
        if text.tag_ranges("sel"):
            return None
        line = text.index("insert").split(".")[0]
        width = auto_indent_width(text.get(f"{line}.0", f"{line}.end"))
        text.insert("insert", "\n" + " " * width)
        text.see("insert")
        self._update_pos(t)
        return "break"

    def duplicate_line(self):
        """Ctrl+D：把选中的行（没选就当前行）复制一份塞到下面"""
        t = self._current()
        if not t:
            return
        text, first, last = self._line_range(t)
        lines = [text.get(f"{i}.0", f"{i}.end") for i in range(first, last + 1)]
        self._replace_lines(t, first, last, lines + lines)

    def delete_line(self):
        """Ctrl+Shift+K：整行删掉，连带换行一起删，不留空行"""
        t = self._current()
        if not t:
            return
        text, first, last = self._line_range(t)
        total = int(text.index("end-1c").split(".")[0])
        if last < total:
            text.delete(f"{first}.0", f"{last + 1}.0")
        else:
            text.delete(f"{first}.0", f"{last}.end")
        self.highlight(t)
        self._renumber(t)
        self._update_pos(t)

    def redo(self):
        """Ctrl+Y：重做（Ctrl+Z 撤销是 tkinter Text 自带的）"""
        t = self._current()
        if not t:
            return
        try:
            t.text.edit_redo()
        except tk.TclError:
            pass

    def goto_line(self):
        """Ctrl+G：跳到某一行"""
        t = self._current()
        if not t:
            return
        total = int(t.text.index("end-1c").split(".")[0])
        n = simpledialog.askinteger("跳到行", f"行号（1 - {total}）：",
                                    parent=self.root, minvalue=1, maxvalue=total)
        if not n:
            return
        t.text.mark_set("insert", f"{n}.0")
        t.text.see("insert")
        t.text.focus_set()
        self._update_pos(t)

    def find_next(self):
        """Ctrl+F：查找并选中命中；再按一次从当前位置往下找，到底回到开头"""
        t = self._current()
        if not t:
            return
        needle = simpledialog.askstring("查找", "查找什么？",
                                        initialvalue=getattr(self, "_find", ""),
                                        parent=self.root)
        if not needle:
            return
        self._find = needle
        text = t.text
        idx = text.search(needle, "insert", stopindex="end", nocase=True)
        if not idx:
            idx = text.search(needle, "1.0", stopindex="end", nocase=True)
        if not idx:
            self.lbl_stats.config(text=f"没找到：{needle}")
            return
        end = f"{idx}+{len(needle)}c"
        text.tag_remove("sel", "1.0", "end")
        text.tag_add("sel", idx, end)
        text.mark_set("insert", end)
        text.see(idx)
        self._update_pos(t)

    def zoom(self, delta):
        """Ctrl+加号 / Ctrl+减号 调字号，Ctrl+0 还原到 11"""
        self.fsize = 11 if delta == 0 else max(8, min(22, self.fsize + delta))
        for t in self.tabs.values():
            self._apply_font(t)

    def _apply_font(self, t):
        size = self.fsize
        t.text.config(font=(self.mono, size))
        t.numbers.config(font=(self.mono, size))
        t.text.tag_configure("verb", font=(self.mono, size, "bold"))
        t.text.tag_configure("cmt", font=(self.mono, max(8, size - 1), "italic"))

    def shortcuts(self):
        """工具 → 快捷键一览"""
        messagebox.showinfo("快捷键", "\n".join((
            "Ctrl+N / Ctrl+O / Ctrl+S   新建 / 打开 / 保存",
            "Ctrl+Shift+S               另存为",
            "Ctrl+W                     关闭当前标签",
            "Ctrl+Enter                 运行",
            "Ctrl+B                     收起 / 展开左边",
            "Ctrl+/                     注释 / 取消注释",
            "Tab / Shift+Tab            缩进 / 反缩进",
            "Ctrl+D                     复制当前行",
            "Ctrl+Shift+K               删掉当前行",
            "Ctrl+G                     跳到某一行",
            "Ctrl+F                     查找下一个",
            "Ctrl+Z / Ctrl+Y            撤销 / 重做",
            "Ctrl+加号 / Ctrl+减号      字号；Ctrl+0 还原",
        )), parent=self.root)

    def _mark_title(self):
        t = self._current()
        self.root.title("Jolt Studio" + (f" — {os.path.basename(t.path)}" if t and t.path else ""))

    # ---------------- 保存 ----------------
    def save_file(self):
        t = self._current()
        if not t:
            return
        if not t.path:
            p = filedialog.asksaveasfilename(
                title="另存为", defaultextension=".jol",
                filetypes=[("Jolt", "*.jol")])
            if not p:
                return
            t.path = os.path.abspath(p)
            self.tabs[t.path] = t
            self.order.append(t.path)
        try:
            with open(t.path, "w", encoding="utf-8", newline="\n") as f:
                f.write(t.text.get("1.0", "end-1c") + "\n")
        except OSError as ex:
            messagebox.showerror("Jolt", f"写不了：{ex}")
            return
        t.dirty = False
        self.nb.tab(t.frame, text=self._tab_label(t))
        self._mark_title()
        self._refresh_tips()

    def save_as(self):
        """另存为：给当前内容换一个文件名"""
        t = self._current()
        if not t:
            return
        p = filedialog.asksaveasfilename(
            title="另存为", defaultextension=".jol",
            initialdir=self.root_dir or os.getcwd(),
            initialfile=os.path.basename(t.path) if t.path else "未命名.jol",
            filetypes=[("Jolt", "*.jol"), ("全部", "*.*")])
        if not p:
            return
        p = os.path.abspath(p)
        try:
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(t.text.get("1.0", "end-1c") + "\n")
        except OSError as ex:
            messagebox.showerror("Jolt", f"写不了：{ex}")
            return
        if t.path in self.tabs:
            self.tabs.pop(t.path, None)
        t.path = p
        self.tabs[p] = t
        if p not in self.order:
            self.order.append(p)
        t.dirty = False
        self.nb.tab(t.frame, text=self._tab_label(t))
        self._mark_title()
        if self.root_dir:
            self._set_root(self.root_dir)

    # ---------------- 运行 ----------------
    def _writer(self):
        q = self.q

        class W(io.TextIOBase):
            def write(self, s):
                if s:
                    q.put(("out", s))
                return len(s)

            def flush(self):
                pass

        return W()

    def run_code(self):
        if self.running:
            return
        t = self._current()
        if not t:
            return
        self.save_file()
        if not t.path:
            return

        self._out_clear()
        # 读 stdin 却没给输入——先提醒，省得看到莫名其妙的越界错误
        src = t.text.get("1.0", "end-1c")
        if not self.stdin_text.strip() and re.search(r"\b(input|input_all)\s*\(", src):
            self._out_write("jolt: W: 这个脚本读取标准输入，但「输入」还是空的——"
                            "点工具栏「输入」贴上数据再运行\n\n")
        self.calls = 0
        self.tok_in = self.tok_out = 0
        self.started = time.time()
        self.running = True
        self.lbl_state.config(text="运行中…", fg=WARN)
        self._refresh_stats()

        script = t.path
        q = self.q

        def worker():
            code = 0
            old = sys.stdout
            old_err = sys.stderr
            old_in = sys.stdin
            try:
                # 每次运行都重读配置，改完 key 不用重启窗口
                jolt.PROVIDER = jolt_ai.Provider()
                q.put(("model", None))
                jolt.HUD = lambda kind, info: q.put(("hud", (kind, info)))
                w = self._writer()
                sys.stdout = w
                sys.stderr = w          # 错误也要进输出面板，不能只显示退出码
                sys.stdin = io.StringIO(self.stdin_text)
                code = jolt.main(["jolt", script]) or 0
            except SystemExit as ex:
                code = ex.code or 0
            except Exception as ex:
                q.put(("out", f"\n{ex}\n"))
                code = 1
            finally:
                jolt.HUD = None
                sys.stdout = old
                sys.stderr = old_err
                sys.stdin = old_in
            q.put(("done", code))

        threading.Thread(target=worker, daemon=True).start()

    def _out_clear(self):
        self.out.config(state="normal")
        self.out.delete("1.0", "end")
        self.out.config(state="disabled")
        self._pending = ""
        self._media_shown = set()
        self._out_photos = []
        self._media_re_c = None

    def _out_write(self, s):
        self.out.config(state="normal")
        start = self.out.index("end-1c")
        self.out.insert("end", s)
        text = s.lstrip()
        if "jolt: W:" in s:
            self.out.tag_add("warn", start, "end-1c")     # 黄色：能跑，但可疑
        elif text.startswith("jolt:") or re.search(r"\bE0\d{3}\b", s):
            self.out.tag_add("err", start, "end-1c")      # 红色：跑不下去了
        try:
            self._out_media(s)                            # 输出里出现图片/视频就直接显示
        except Exception:
            pass
        self.out.see("end")
        self.out.config(state="disabled")

    def _poll(self):
        dirty = False
        while True:
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                break
            if kind == "out":
                self._out_write(payload)
            elif kind == "model":
                self._refresh_model()
            elif kind == "hud":
                ev, info = payload
                if ev == "done_call":
                    self.calls += 1
                    u = info.get("usage") or {}
                    self.tok_in += int(u.get("prompt_tokens") or 0)
                    self.tok_out += int(u.get("completion_tokens") or 0)
                    dirty = True
            elif kind == "done":
                self.running = False
                ok = payload == 0
                self.lbl_state.config(
                    text=(f"完成 · {time.time() - self.started:.2f}s" if ok
                          else f"结束（退出码 {payload}）"),
                    fg=ACCENT if ok else ERR)
                self._refresh_model()
        if dirty:
            self._refresh_stats()
        self.root.after(80, self._poll)

    def _refresh_stats(self):
        self.lbl_stats.config(
            text=(f"调用 {self.calls} · 输入 {self.tok_in} · 输出 {self.tok_out}"
                  if self.calls else ""))

    def _refresh_model(self):
        p = jolt_ai.Provider()
        self.lbl_model.config(
            text=("离线 mock · 未配置 API Key" if p.offline
                  else f"{p.model} @ {p.base}"),
            fg=WARN if p.offline else ACCENT)

    def edit_input(self):
        """给脚本喂 stdin —— pythonw 启动时没有标准输入"""
        win = tk.Toplevel(self.root)
        win.title("程序输入（stdin）")
        win.geometry("720x440")
        win.minsize(420, 260)
        win.configure(bg=BG)
        dark_title(win.winfo_id())

        # 按钮栏先占底部，输入框再伸展——否则按钮会被挤出窗口
        bar2 = tk.Frame(win, bg=BG)
        bar2.pack(side="bottom", fill="x", pady=8)
        tk.Label(bar2, text="粘贴测试数据，Ctrl+Enter 确定",
                 bg=BG, fg=MUTED, font=(self.ui, 9)).pack(side="left", padx=12)
        tk.Button(bar2, text="取消", command=win.destroy, bg=PANEL, fg=FG,
                  bd=0, padx=16, pady=4, activebackground=SEL,
                  activeforeground=FG, font=(self.ui, 10),
                  cursor="hand2").pack(side="right", padx=(0, 8))
        tk.Button(bar2, text="确定", bg=ACCENT, fg="#101315",
                  bd=0, padx=18, pady=4, activebackground=ACCENT,
                  activeforeground="#101315", font=(self.ui, 10),
                  cursor="hand2").pack(side="right", padx=(0, 10))

        txt = tk.Text(win, bg=BG, fg=FG, insertbackground=ACCENT, bd=0,
                      highlightthickness=0, font=(self.mono, 11),
                      padx=10, pady=8, wrap="none", undo=True)
        txt.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        txt.insert("1.0", self.stdin_text)
        txt.focus_set()

        def ok():
            self.stdin_text = txt.get("1.0", "end-1c")
            win.destroy()
            self.lbl_state.config(
                text=f"输入已设置（{len(self.stdin_text)} 字符）", fg=MUTED)
            if self.stdin_text.strip():
                self.root.after(200, self.run_code)   # 给完输入自动跑一次

        # 确定按钮要拿到 ok，所以绑在这里
        for child in bar2.winfo_children():
            if isinstance(child, tk.Button) and child.cget("text") == "确定":
                child.config(command=ok)
        win.bind("<Control-Return>", lambda e: ok())

    def ai_write(self):
        """AI 帮写：说想要什么，生成 Jolt 代码，插到光标处"""
        win = tk.Toplevel(self.root)
        win.title("AI 帮写")
        win.geometry("700x520")
        win.minsize(540, 420)
        win.configure(bg=BG)
        dark_title(win.winfo_id())

        # 按钮栏先占底部，编辑区最后伸展
        bar = tk.Frame(win, bg=BG)
        bar.pack(side="bottom", fill="x", pady=8)
        lbl = tk.Label(bar, text="", bg=BG, fg=MUTED, font=(self.ui, 9))
        lbl.pack(side="left", padx=12)

        out = tk.Text(win, bg=PANEL, fg=FG, insertbackground=ACCENT, bd=0,
                      highlightthickness=0, wrap="word", font=(self.mono, 10),
                      padx=10, pady=8)
        out.pack(fill="both", expand=True, padx=12, pady=(4, 8))

        ask_wrap = tk.Frame(win, bg=BG)
        ask_wrap.pack(side="top", fill="x", padx=12, pady=(12, 0))
        tk.Label(ask_wrap, text="你想要什么？（比如：读一个文件，统计出现次数最多的词）",
                 bg=BG, fg=MUTED, font=(self.ui, 9), anchor="w").pack(fill="x")
        ask = tk.Text(ask_wrap, bg=PANEL, fg=FG, insertbackground=ACCENT, bd=0,
                      highlightthickness=0, wrap="word", font=(self.ui, 10),
                      padx=10, pady=6, height=3)
        ask.pack(fill="x", pady=(4, 0))
        ask.focus_set()

        def do_insert():
            code = out.get("1.0", "end-1c").strip()
            if not code:
                lbl.config(text="还没有代码")
                return
            code = code.strip("`")
            for pre in ("jolt\n", "ail\n"):
                if code.startswith(pre):
                    code = code[len(pre):]
            t = self._current()
            if not t:
                t = self.new_file()
            try:
                if t.text.tag_ranges("sel"):
                    t.text.delete("sel.first", "sel.last")
                t.text.insert("insert", code + "\n")
            except tk.TclError:
                t.text.insert("end", "\n" + code + "\n")
            self.highlight(t)
            self._renumber(t)
            win.destroy()

        def do_gen():
            want = ask.get("1.0", "end-1c").strip()
            if not want:
                lbl.config(text="先说说你想要什么")
                return
            lbl.config(text="正在写…")
            out.delete("1.0", "end")
            btn_gen.config(state="disabled")
            btn_ins.config(state="disabled")

            def worker():
                try:
                    import jolt_ai
                    import jolt_skills
                    p = jolt_ai.Provider()
                    # 提示词本体在 jolt_skills.py；实测「规则 + 一个例子」比「只有规则」高得多
                    prompt = jolt_skills.write_prompt_example(want, BUILTINS)
                    code = p.complete(prompt) or ""
                except Exception as ex:
                    code = "// 生成失败：" + str(ex)
                win.after(0, lambda: done(code))

            def done(code):
                out.delete("1.0", "end")
                out.insert("1.0", code.strip())
                lbl.config(text="好了，按「插入到编辑器」")
                btn_gen.config(state="normal")
                btn_ins.config(state="normal")

            import threading
            threading.Thread(target=worker, daemon=True).start()

        btn_ins = tk.Button(bar, text="插入到编辑器", command=do_insert, bd=0,
                            bg=ACCENT, fg="#101315", font=(self.ui, 10),
                            padx=14, pady=4, cursor="hand2")
        btn_ins.pack(side="right", padx=(0, 10))
        btn_gen = tk.Button(bar, text="生成", command=do_gen, bd=0, bg=PANEL,
                            fg=FG, font=(self.ui, 10), padx=14, pady=4,
                            cursor="hand2")
        btn_gen.pack(side="right", padx=(0, 8))
        win.bind("<Control-Return>", lambda e: do_gen())

    # ---------------- 提醒台（纯静态，不花 token） ----------------
    def _tip_timer(self):
        """换行后延迟检查，避免每敲一个字都算"""
        if getattr(self, "_tip_job", None):
            try:
                self.root.after_cancel(self._tip_job)
            except tk.TclError:
                pass
        self._tip_job = self.root.after(700, self._refresh_tips)

    # ---------------- 输出框当查看器 ----------------
    IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico")
    VID_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")
    MEDIA_RE = re.compile(
        r"[A-Za-z]:[\\/][^\r\n\"'<>|]*?\.(?:png|jpe?g|gif|webp|bmp|ico|mp4|mov|m4v|webm|mkv|avi)",
        re.I)

    def _ffmpeg_path(self):
        """找 ffmpeg：环境变量 → PATH → 同目录 → 常见位置"""
        cands = [os.environ.get("JOLT_FFMPEG"),
                 "D:\\程序工艺\\jolt版动态歌词视频\\工具\\ffmpeg\\ffmpeg.exe",
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "ffmpeg.exe"),
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "工具", "ffmpeg", "ffmpeg.exe")]
        for c in cands:
            if c and os.path.isfile(c):
                return c
        for name in ("ffmpeg", "ffmpeg.exe"):
            p = shutil.which(name)
            if p:
                return p
        return None

    def _video_poster(self, path, at="1"):
        """用 ffmpeg 抽一帧当视频封面；没有 ffmpeg 就返回 None"""
        ff = self._ffmpeg_path()
        if not ff:
            return None
        tmp = os.path.join(tempfile.gettempdir(),
                           "jolt_poster_%d.png" % (abs(hash((os.path.abspath(path),
                                                              os.path.getmtime(path)))) % 10 ** 8))
        if not os.path.isfile(tmp):
            try:
                subprocess.run([ff, "-y", "-loglevel", "error", "-ss", str(at),
                                "-i", path, "-frames:v", "1", tmp],
                               capture_output=True, timeout=40)
            except Exception:
                return None
        return tmp if os.path.isfile(tmp) else None

    def _media_re(self):
        """图片 / 视频 / 头文件插件声明的扩展名，一起认出来。"""
        c = getattr(self, "_media_re_c", None)
        if c is not None:
            return c
        exts = list(self.IMG_EXT) + list(self.VID_EXT)
        try:
            import jolt_plugin
            exts += jolt_plugin.header_exts()
        except Exception:
            pass
        pat = r"[A-Za-z]:[\\/][^\r\n\"'<>|]*?\.(?:" + "|".join(
            re.escape(e.lstrip(".")) for e in exts) + ")"
        c = re.compile(pat, re.I)
        self._media_re_c = c
        return c

    def _out_media(self, s):
        """输出文本里出现存在的图片/视频路径 → 在输出框里直接画出来"""
        self._pending = getattr(self, "_pending", "") + s
        shown = getattr(self, "_media_shown", None)
        if shown is None:
            shown = self._media_shown = set()
        photos = getattr(self, "_out_photos", None)
        if photos is None:
            photos = self._out_photos = []
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            for m in self._media_re().finditer(line):
                p = m.group(0).rstrip("，。、；：)")
                if os.path.isfile(p):
                    self._media_inline(p, shown, photos)

    def _media_inline(self, path, shown, photos):
        try:
            key = (os.path.abspath(path), os.path.getmtime(path))
        except OSError:
            return
        if key in shown:
            return
        shown.add(key)
        low = path.lower()
        tag = "media%d" % len(shown)
        if low.endswith(self.VID_EXT):
            poster = self._video_poster(path)
            if poster is None:
                self.out.insert("end", "  ▶ " + os.path.basename(path) + "（点击播放）\n", (tag,))
                self.out.tag_config(tag, foreground=ACCENT, underline=1)
                self.out.tag_bind(tag, "<Button-1>", lambda e, p=path: os.startfile(p))
                return
            try:
                from PIL import Image, ImageTk
                im = Image.open(poster)
                im.thumbnail((520, 300))
                ph = ImageTk.PhotoImage(im)
            except Exception:
                return
            photos.append(ph)
            i0 = self.out.index("end-1c")
            self.out.image_create("end", image=ph)
            self.out.tag_add(tag, i0, self.out.index("end-1c"))
            self.out.insert("end", "  ▶ " + os.path.basename(path) + "（点击播放）\n", (tag,))
            self.out.tag_config(tag, foreground=ACCENT)
            self.out.tag_bind(tag, "<Button-1>", lambda e, p=path: os.startfile(p))
            return
        if low.endswith(self.IMG_EXT):
            try:
                from PIL import Image, ImageTk
                im = Image.open(path)
                im.thumbnail((520, 300))
                ph = ImageTk.PhotoImage(im)
            except Exception:
                return
            photos.append(ph)
            i0 = self.out.index("end-1c")
            self.out.image_create("end", image=ph)
            self.out.tag_add(tag, i0, self.out.index("end-1c"))
            self.out.insert("end", "  " + os.path.basename(path) + "\n", (tag,))
            self.out.tag_bind(tag, "<Button-1>", lambda e, p=path: self.preview_path(p))
            return

        # 头文件插件：.ai / .pdf 之类交给插件渲染成图
        try:
            import jolt_plugin
            png = jolt_plugin.preview(path)
        except Exception:
            png = None
        if png:
            try:
                from PIL import Image, ImageTk
                im = Image.open(png)
                im.thumbnail((520, 300))
                ph = ImageTk.PhotoImage(im)
            except Exception:
                return
            photos.append(ph)
            i0 = self.out.index("end-1c")
            self.out.image_create("end", image=ph)
            self.out.tag_add(tag, i0, self.out.index("end-1c"))
            self.out.insert("end", "  " + os.path.basename(path) + "（插件预览）\n", (tag,))
            self.out.tag_config(tag, foreground=ACCENT)
            self.out.tag_bind(tag, "<Button-1>", lambda e, p=path: self.preview_path(p))

    def preview_path(self, path):
        """在输出框里看文件：图片/视频直接显示，文本显示前 300 行"""
        if not path or not os.path.isfile(path):
            return
        low = path.lower()
        if low.endswith(self.VID_EXT):
            poster = self._video_poster(path)
            if poster:
                try:
                    from PIL import Image, ImageTk
                    im = Image.open(poster)
                except ImportError:
                    self._out_write("（预览视频需要 Pillow）\n")
                    return
                w = max(self.out.winfo_width(), 400) - 24
                h = max(self.out.winfo_height(), 200) - 16
                im.thumbnail((w, h))
                self._preview_photo = ImageTk.PhotoImage(im)
                self.out.pack_forget()
                self.out_img_wrap.pack(side="left", fill="both", expand=True, padx=12, pady=8)
                self.out_img.config(image=self._preview_photo,
                                    text=f"▶ {os.path.basename(path)}  点击播放",
                                    compound="top", fg=MUTED, font=(self.ui, 9))
                self.out_img.bind("<Button-1>", lambda e, p=path: os.startfile(p))
                self.lbl_state.config(text="预览：" + os.path.basename(path), fg=ACCENT)
                return
            os.startfile(path)
            return
        if low.endswith(self.IMG_EXT):
            try:
                from PIL import Image, ImageTk
            except ImportError:
                self._out_write(f"（看图片需要 Pillow）\n")
                return
            try:
                im = Image.open(path)
            except OSError as ex:
                self._out_write(f"打不开图片：{ex}\n")
                return
            w = max(self.out.winfo_width(), 400) - 24
            h = max(self.out.winfo_height(), 200) - 16
            im.thumbnail((w, h))
            self._preview_photo = ImageTk.PhotoImage(im)
            self.out.pack_forget()
            self.out_img_wrap.pack(side="left", fill="both", expand=True, padx=12, pady=8)
            self.out_img.config(image=self._preview_photo,
                                text=f"{os.path.basename(path)}  {im.width}×{im.height}",
                                compound="top", fg=MUTED, font=(self.ui, 9))
            self.lbl_state.config(text="预览：" + os.path.basename(path), fg=ACCENT)
            return

        # 头文件插件：不认识的扩展名（.ai / .pdf …）交给插件渲染
        try:
            import jolt_plugin
            png = jolt_plugin.preview(path)
        except Exception:
            png = None
        if png:
            try:
                from PIL import Image, ImageTk
                im = Image.open(png)
            except Exception:
                im = None
            if im is not None:
                w = max(self.out.winfo_width(), 400) - 24
                h = max(self.out.winfo_height(), 200) - 16
                im.thumbnail((w, h))
                self._preview_photo = ImageTk.PhotoImage(im)
                self.out.pack_forget()
                self.out_img_wrap.pack(side="left", fill="both", expand=True, padx=12, pady=8)
                self.out_img.config(image=self._preview_photo,
                                    text=f"{os.path.basename(path)}（插件渲染）  {im.width}×{im.height}",
                                    compound="top", fg=MUTED, font=(self.ui, 9))
                self.lbl_state.config(text="预览：" + os.path.basename(path), fg=ACCENT)
                return
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                lines = f.readlines()[:300]
        except (OSError, UnicodeDecodeError):
            self._out_write(f"（不是文本，也不是支持的图片：{os.path.basename(path)}）\n")
            return
        self._show_text_area()
        self._out_write("".join(lines))
        self.lbl_state.config(text="预览：" + os.path.basename(path), fg=ACCENT)

    def _show_text_area(self):
        """切回文本显示"""
        if self.out_img_wrap.winfo_ismapped():
            self.out_img_wrap.pack_forget()
        if not self.out.winfo_ismapped():
            self.out.pack(side="left", fill="both", expand=True, padx=12, pady=(0, 8))

    def _on_tree_click(self, evt):
        """点资源管理器里的文件 → 输出框显示"""
        iid = self.tree.identify_row(evt.y)
        if not iid:
            return
        vals = self.tree.item(iid, "values")
        if vals and vals[0] and os.path.isfile(vals[0]):
            self.preview_path(vals[0])

    def _refresh_tips(self):
        self._tip_job = None
        t = self._current()
        if not t:
            return
        src = t.text.get("1.0", "end-1c")
        items = lint_src(src)
        self.tips.config(state="normal")
        self.tips.delete("1.0", "end")
        if not items:
            self.tips.insert("end", "没有发现问题", "t_info")
        for line, level, msg in items[:40]:
            self.tips.insert("end", f"{line:>4}  {msg}\n", "t_warn" if level == "warn" else "t_info")
        self.tips.config(state="disabled")

    def open_setup(self):
        subprocess.Popen([sys.executable,
                          os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "jolt_setup.py")])
        self.root.after(1200, self._refresh_model)


def main(argv):
    if tk is None:
        print("这个 Python 没带 tkinter，无法启动工作室。", file=sys.stderr)
        return 2
    jolt.hide_own_console()
    enable_dpi()
    Studio(argv[0] if argv else None).root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
