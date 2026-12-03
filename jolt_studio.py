#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt Studio —— 一个窗口写完、跑完、看得到花了多少。

    jolt studio            打开工作室
    jolt studio 文件.jol   打开并载入

零依赖：编辑器、运行、输出、token 统计全部用 tkinter。
不装 VS Code 也能用。
"""
import ctypes
import io
import os
import queue
import re
import subprocess
import sys
import threading
import time

import jolt
import jolt_ai

try:
    import tkinter as tk
    from tkinter import filedialog, font as tkfont, messagebox, ttk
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
VERBS = {"sc", "look", "shoot", "read", "put", "to", "screen", "path",
         "mount_dir", "budget", "commit", "append", "new", "order", "recursive"}
TYPES = {"string", "int", "float", "bool", "file", "list", "object", "map",
         "point", "array"}
KINDS = {"wenben", "code", "data", "image", "office", "bin"}
BUILTINS = {"len", "count", "startswith", "endswith", "split", "split_ws",
            "join", "upper", "lower", "trim", "replace", "pad", "slice",
            "num", "str", "read", "exists", "input", "input_all", "abs",
            "round", "floor", "ceil", "sqrt", "sum", "avg", "sort", "reverse",
            "index", "has", "keys", "values"}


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


class Studio:
    def __init__(self, path=None):
        self.path = path
        self.q = queue.Queue()
        self.running = False
        self.calls = 0
        self.tok_in = 0
        self.tok_out = 0
        self.started = 0.0

        self.root = tk.Tk()
        self.root.title("Jolt Studio")
        self.root.geometry("1040x720")
        self.root.minsize(760, 520)
        self.root.configure(bg=BG)
        dark_title(self.root.winfo_id())

        self.ui = self._pick("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")
        self.mono = self._pick("Cascadia Mono", "Consolas", "Courier New")

        self._build()
        if path and os.path.isfile(path):
            self.load(path)
        else:
            self._starter()
        if os.environ.get("JOLT_STUDIO_AUTORUN") == "1":
            self.root.after(500, self.run_code)
        self.root.after(80, self._poll)

    def _starter(self):
        demo = ('// 欢迎使用 Jolt Studio\n'
                '// 改点东西，按 Ctrl+Enter 运行。\n\n'
                'string text = "这家店的汤太咸了，但老板人很好"\n\n'
                'sc - "提取关键词" text -> list[string] keys\n'
                'sc - "判断情感" text -> "positive"|"negative"|"neutral" mood\n\n'
                'put - join(slice(keys, 1, 3), " ") to screen\n'
                'put - mood to screen\n')
        self.editor.insert("1.0", demo)
        self.editor.edit_modified(False)
        self.highlight()

    def _pick(self, *names):
        fams = set(tkfont.families(self.root))
        for n in names:
            if n in fams:
                return n
        return "TkDefaultFont"

    # ---------------- 界面 ----------------
    def _build(self):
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

        btn("打开", self.open_file)
        btn("保存", self.save_file)
        btn("运行  Ctrl+Enter", self.run_code, accent=True)
        btn("配置模型", self.open_setup)
        btn("清缓存", self.clear_cache)

        self.lbl_path = tk.Label(bar, text="未命名", bg=PANEL, fg=MUTED,
                                 font=(self.ui, 9))
        self.lbl_path.pack(side="right", padx=12)

        # 状态栏先占位（底部），主体再伸展
        foot = tk.Frame(self.root, bg=PANEL, height=28)
        foot.pack(side="bottom", fill="x")
        foot.pack_propagate(False)
        self.lbl_model = tk.Label(foot, text="", bg=PANEL, fg=MUTED,
                                  font=(self.ui, 9))
        self.lbl_model.pack(side="left", padx=12)
        self.lbl_stats = tk.Label(foot, text="", bg=PANEL, fg=MUTED,
                                  font=(self.ui, 9))
        self.lbl_stats.pack(side="right", padx=12)

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)

        # 输出面板也先占位，编辑器最后伸展
        out_wrap = tk.Frame(body, bg=BG, height=190)
        out_wrap.pack(side="bottom", fill="x")
        out_wrap.pack_propagate(False)

        head = tk.Frame(out_wrap, bg=BG)
        head.pack(fill="x", padx=12, pady=(6, 2))
        tk.Label(head, text="输出", bg=BG, fg=MUTED,
                 font=(self.ui, 9)).pack(side="left")
        self.lbl_state = tk.Label(head, text="就绪", bg=BG, fg=MUTED,
                                  font=(self.ui, 9))
        self.lbl_state.pack(side="right")

        self.out = tk.Text(out_wrap, bg=PANEL, fg=FG, bd=0,
                           highlightthickness=0, wrap="word",
                           font=(self.mono, 10), padx=12, pady=8, height=6)
        self.out.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.out.tag_configure("err", foreground=ERR)
        self.out.tag_configure("ok", foreground=ACCENT)

        tk.Frame(body, bg=LINE, height=1).pack(side="bottom", fill="x")

        # 编辑器
        wrap = tk.Frame(body, bg=BG)
        wrap.pack(side="top", fill="both", expand=True)

        self.editor = tk.Text(wrap, bg=BG, fg=FG, insertbackground=ACCENT,
                              bd=0, highlightthickness=0, wrap="none",
                              font=(self.mono, 11), undo=True,
                              selectbackground=SEL, padx=12, pady=10)
        self.editor.pack(side="left", fill="both", expand=True)

        sb = tk.Scrollbar(wrap, command=self.editor.yview, width=12,
                          bg=PANEL, troughcolor=BG, bd=0)
        sb.pack(side="right", fill="y")
        self.editor.config(yscrollcommand=sb.set)

        self.editor.tag_configure("kw", foreground="#c792ea")
        self.editor.tag_configure("verb", foreground=ACCENT, font=(self.mono, 11, "bold"))
        self.editor.tag_configure("type", foreground="#82aaff")
        self.editor.tag_configure("kind", foreground=WARN)
        self.editor.tag_configure("builtin", foreground="#a5d6a7")
        self.editor.tag_configure("str", foreground="#c3e88d")
        self.editor.tag_configure("cmt", foreground="#5f6672", font=(self.mono, 10, "italic"))
        self.editor.tag_configure("num", foreground="#f78c6c")
        self.editor.bind("<<Modified>>", self._on_modified)
        self.editor.bind("<Control-Return>", lambda e: (self.run_code(), "break")[1])
        self.editor.bind("<Control-s>", lambda e: (self.save_file(), "break")[1])

        self._refresh_model()

    def _refresh_model(self):
        p = jolt_ai.Provider()
        self.lbl_model.config(
            text=("离线 mock · 未配置 API Key" if p.offline
                  else f"{p.model} @ {p.base}"),
            fg=WARN if p.offline else ACCENT)

    # ---------------- 高亮 ----------------
    def _on_modified(self, _evt=None):
        if self.editor.edit_modified():
            self.editor.edit_modified(False)
            self.highlight()

    def highlight(self):
        text = self.editor.get("1.0", "end-1c")
        for tag in ("kw", "verb", "type", "kind", "builtin", "str", "cmt", "num"):
            self.editor.tag_remove(tag, "1.0", "end")

        def mark(tag, pattern, flags=0):
            for m in re.finditer(pattern, text, flags):
                self.editor.tag_add(tag, f"1.0+{m.start()}c", f"1.0+{m.end()}c")

        mark("cmt", r"//[^\n]*")
        mark("str", r'"(?:[^"\\]|\\.)*"')
        for tag, words in (("kw", KW), ("verb", VERBS), ("type", TYPES),
                           ("kind", KINDS), ("builtin", BUILTINS)):
            if words:
                mark(tag, r"\b(" + "|".join(sorted(words)) + r")\b")
        mark("num", r"\b\d+(?:\.\d+)?\b")

    # ---------------- 文件 ----------------
    def load(self, path):
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                src = f.read()
        except OSError as ex:
            messagebox.showerror("Jolt", f"打不开：{ex}")
            return
        self.path = path
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", src)
        self.lbl_path.config(text=os.path.basename(path))
        self.editor.edit_modified(False)
        self.highlight()
        self.root.title(f"Jolt Studio — {os.path.basename(path)}")

    def open_file(self):
        p = filedialog.askopenfilename(
            title="打开 .jol", filetypes=[("Jolt", "*.jol"), ("全部", "*.*")])
        if p:
            self.load(p)

    def save_file(self):
        if not self.path:
            p = filedialog.asksaveasfilename(
                title="另存为", defaultextension=".jol",
                filetypes=[("Jolt", "*.jol")])
            if not p:
                return
            self.path = p
            self.lbl_path.config(text=os.path.basename(p))
        src = self.editor.get("1.0", "end-1c")
        try:
            with open(self.path, "w", encoding="utf-8", newline="\n") as f:
                f.write(src + "\n")
        except OSError as ex:
            messagebox.showerror("Jolt", f"写不了：{ex}")
            return
        self.root.title(f"Jolt Studio — {os.path.basename(self.path)}")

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
        if not self.path:
            self.save_file()
            if not self.path:
                return
        self.save_file()

        self.out.delete("1.0", "end")
        self.calls = 0
        self.tok_in = self.tok_out = 0
        self.started = time.time()
        self.running = True
        self.lbl_state.config(text="运行中…", fg=WARN)
        self._refresh_stats()

        script = self.path
        q = self.q

        def worker():
            code = 0
            old_stdout = sys.stdout
            try:
                jolt.HUD = lambda kind, info: q.put(("hud", (kind, info)))
                sys.stdout = self._writer()
                code = jolt.main(["jolt", script]) or 0
            except SystemExit as ex:
                code = ex.code or 0
            except Exception as ex:
                q.put(("out", f"\n{ex}\n"))
                q.put(("err", str(ex)))
                code = 1
            finally:
                jolt.HUD = None
                sys.stdout = old_stdout
            q.put(("done", code))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        dirty = False
        while True:
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                break
            if kind == "out":
                self.out.insert("end", payload)
                self.out.see("end")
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
        if self.calls or self.tok_in or self.tok_out:
            self.lbl_stats.config(
                text=f"调用 {self.calls} · 输入 {self.tok_in} · 输出 {self.tok_out}")
        else:
            self.lbl_stats.config(text="")

    # ---------------- 其它命令 ----------------
    def open_setup(self):
        subprocess.Popen([sys.executable,
                          os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "jolt_setup.py")])
        self.root.after(1200, self._refresh_model)

    def clear_cache(self):
        d = os.path.join(os.path.dirname(os.path.abspath(self.path or ".")), ".jol-cache")
        n = 0
        if os.path.isdir(d):
            for fn in os.listdir(d):
                try:
                    os.remove(os.path.join(d, fn))
                    n += 1
                except OSError:
                    pass
        self.lbl_state.config(text=f"已清 {n} 条缓存", fg=MUTED)


def main(argv):
    if tk is None:
        print("这个 Python 没带 tkinter，无法启动工作室。", file=sys.stderr)
        return 2
    enable_dpi()
    path = argv[0] if argv else None
    Studio(path).root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
