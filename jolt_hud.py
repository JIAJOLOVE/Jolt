#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt 控制窗：实时显示用的是哪个模型、调了几次、花了多少 token。

    jolt hud script.jol

脚本在后台线程里跑，界面在主线程——Tk 只能这样用。
每次 sc 调用会往队列里塞一条事件，界面每 120ms 取一次。
"""
import ctypes
import queue
import sys
import threading
import time

import jolt_ai

try:
    import tkinter as tk
    from tkinter import font as tkfont
    from tkinter import ttk
except ImportError:
    tk = None

# 柔和一点的暗色，不用纯黑纯白，长看不刺眼
BG = "#1b1c1f"
CARD = "#24262a"
LINE = "#33363c"
FG = "#d7d9dd"
MUTED = "#8b9099"
ACCENT = "#4db6ac"
WARN = "#d9a441"
ERR = "#d97b7b"


def enable_dpi():
    """让 Windows 别拉伸窗口——不声明 DPI 感知的话字会糊成一团"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def pick_font(root, *candidates):
    families = set(tkfont.families(root))
    for name in candidates:
        if name in families:
            return name
    return "TkDefaultFont"


def dark_title_bar(root):
    """Windows 10/11：把标题栏也刷成深色，别让白条刺眼"""
    try:
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attr in (20, 19):          # DWMWA_USE_IMMERSIVE_DARK_MODE
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


class Hud:
    def __init__(self, script, provider):
        self.script = script
        self.provider = provider
        self.q = queue.Queue()
        self.calls = 0
        self.in_tok = 0
        self.out_tok = 0
        self.started = time.time()
        self.busy = False

        self.root = tk.Tk()
        self.root.title("Jolt 控制窗")
        self.root.geometry("720x580")
        self.root.minsize(640, 480)
        self.root.configure(bg=BG)
        self.root.attributes("-topmost", True)
        dark_title_bar(self.root)

        self.ui = pick_font(self.root, "Microsoft YaHei UI", "Microsoft YaHei",
                            "Segoe UI", "TkDefaultFont")
        self.mono = pick_font(self.root, "Cascadia Mono", "Consolas",
                              "Courier New", "TkFixedFont")

        self._build()
        self.root.after(120, self._poll)

    # ---------- 界面 ----------
    def _build(self):
        pad = 18

        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=pad, pady=(16, 0))

        tk.Label(head, text="当前模型", bg=BG, fg=MUTED,
                 font=(self.ui, 10)).pack(anchor="w")

        model_text = self.provider.model
        if self.provider.offline:
            model_text += "     （离线 mock）"
        self.lbl_model = tk.Label(
            head, text=model_text, bg=BG,
            fg=WARN if self.provider.offline else ACCENT,
            font=(self.ui, 17, "bold"))
        self.lbl_model.pack(anchor="w", pady=(2, 0))

        self.lbl_base = tk.Label(
            head, text=self.provider.base, bg=BG, fg=MUTED,
            font=(self.mono, 10))
        self.lbl_base.pack(anchor="w", pady=(2, 0))

        card = tk.Frame(self.root, bg=CARD)
        card.pack(fill="x", padx=pad, pady=(14, 0))

        self.lbl_state = tk.Label(
            card, text="准备中…", bg=CARD, fg=WARN, font=(self.ui, 11, "bold"))
        self.lbl_state.pack(anchor="w", padx=14, pady=(10, 0))

        self.lbl_stats = tk.Label(
            card, text="调用 0 次    输入 0    输出 0    用时 0.00s",
            bg=CARD, fg=FG, font=(self.ui, 11))
        self.lbl_stats.pack(anchor="w", padx=14, pady=(4, 12))

        tk.Label(self.root, text="最近调用", bg=BG, fg=MUTED,
                 font=(self.ui, 10)).pack(anchor="w", padx=pad, pady=(16, 6))

        # 底部先占位（side=bottom），表格再伸展，这样提示永远不会被挤掉
        self.lbl_foot = tk.Label(
            self.root,
            text="离线 mock 模式（未配置 API Key，结果由类型构造）"
            if self.provider.offline else "就绪",
            bg=BG, fg=MUTED, font=(self.ui, 9))
        self.lbl_foot.pack(side="bottom", anchor="w", padx=pad, pady=(6, 12))

        tk.Frame(self.root, bg=LINE, height=1).pack(
            side="bottom", fill="x", padx=pad, pady=(0, 6))

        wrap = tk.Frame(self.root, bg=BG)
        wrap.pack(fill="both", expand=True, padx=pad, pady=(0, 6))

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Jolt.Treeview",
                        background=BG, fieldbackground=BG, foreground=FG,
                        borderwidth=0, rowheight=28, font=(self.ui, 11))
        style.configure("Jolt.Treeview.Heading",
                        background=BG, foreground=MUTED, borderwidth=0,
                        font=(self.ui, 10))
        style.map("Jolt.Treeview",
                  background=[("selected", "#2f3238")],
                  foreground=[("selected", FG)])

        cols = ("t", "desc", "tok", "ms")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                 style="Jolt.Treeview")
        for c, w, txt, anchor in (("t", 112, "时间", "w"),
                                  ("desc", 360, "描述符", "w"),
                                  ("tok", 86, "token", "e"),
                                  ("ms", 74, "耗时", "e")):
            self.tree.heading(c, text=txt, anchor=anchor)
            self.tree.column(c, width=w, minwidth=w, anchor=anchor,
                             stretch=(c == "desc"))
        self.tree.pack(fill="both", expand=True)

    # ---------- 线程安全的事件入口 ----------
    def emit(self, kind, info):
        self.q.put((kind, dict(info), time.time()))

    def _poll(self):
        dirty = False
        while True:
            try:
                kind, info, ts = self.q.get_nowait()
            except queue.Empty:
                break
            dirty = True
            if kind == "call":
                self.busy = True
                self.calls += 1
                self.lbl_state.config(
                    text=f"调用中…  {info.get('desc') or ''}", fg=WARN)
            elif kind == "done_call":
                self.busy = False
                u = info.get("usage") or {}
                it = int(u.get("prompt_tokens") or 0)
                ot = int(u.get("completion_tokens") or 0)
                self.in_tok += it
                self.out_tok += ot
                self.lbl_state.config(text="运行中…", fg=ACCENT)
                cached = bool(info.get("cached"))
                if cached:
                    tok_txt = "缓存"
                elif u:
                    tok_txt = f"{it + ot}"
                else:
                    tok_txt = "—"
                self._add_row(ts, info.get("desc") or "", tok_txt,
                              info.get("ms") or 0.0, cached)
            elif kind == "error":
                self.lbl_state.config(text="出错：" + str(info.get("msg"))[:60], fg=ERR)
            elif kind == "done":
                code = info.get("code", 0)
                ok = code == 0
                self.lbl_state.config(
                    text=("完成" if ok else f"结束（退出码 {code}）"),
                    fg=ACCENT if ok else ERR)
                self._refresh_stats()

        if dirty:
            self._refresh_stats()
        self.root.after(120, self._poll)

    def _refresh_stats(self):
        self.lbl_stats.config(
            text=f"调用 {self.calls} 次    输入 {self.in_tok}    "
                 f"输出 {self.out_tok}    用时 {time.time() - self.started:.2f}s")

    def _add_row(self, ts, desc, tok, ms, cached=False):
        stamp = time.strftime("%H:%M:%S", time.localtime(ts))
        short = desc if len(desc) <= 24 else desc[:23] + "…"
        if cached:
            ms_txt = "0"
        elif isinstance(ms, (int, float)):
            ms_txt = "<1" if ms < 1 else f"{ms:.0f}"
        else:
            ms_txt = "—"
        self.tree.insert("", 0, values=(stamp, short, tok, ms_txt))
        kids = self.tree.get_children()
        for extra in kids[40:]:
            self.tree.delete(extra)


def main(argv):
    if not argv:
        print("用法: jolt hud script.jol", file=sys.stderr)
        return 2
    if tk is None:
        print("这个 Python 没有 tkinter，直接跑脚本。", file=sys.stderr)
        import jolt
        return jolt.main(["jolt"] + argv)

    enable_dpi()
    import jolt

    provider = jolt_ai.Provider()
    hud = Hud(argv[0], provider)

    def worker():
        code = 0
        try:
            jolt.HUD = hud.emit
            code = jolt.main(["jolt"] + argv) or 0
        except SystemExit as ex:
            code = ex.code or 0
        except Exception as ex:  # 让异常显示在窗口里，而不是消失
            hud.emit("error", {"msg": ex})
            code = 1
        finally:
            jolt.HUD = None
        hud.emit("done", {"code": code})

    threading.Thread(target=worker, daemon=True).start()
    hud.root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
