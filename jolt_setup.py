#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt 模型配置：像选语言一样，从已配好的模型里挑一个。

    jolt setup          图形界面
    jolt setup --cli    终端问答

配置存在 ~/.jolt/config.json：
    {"active": "deepseek", "profiles": {"deepseek": {...}, "openai": {...}}}
"""
import ctypes
import json
import os
import sys

import jolt_ai

BG = "#1b1c1f"
PANEL = "#212328"
FG = "#d7d9dd"
MUTED = "#8b9099"
ACCENT = "#4db6ac"
WARN = "#d9a441"
ERR = "#d97b7b"
SEL = "#2f3238"

PRESETS = [
    ("DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"),
    ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
    ("通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    ("Kimi", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    ("本地 Ollama", "http://localhost:11434/v1", "llama3"),
]


def enable_dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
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


def run_cli():
    profiles, active = jolt_ai.load_profiles()
    print("已配置的模型：")
    for i, name in enumerate(sorted(profiles), 1):
        p = profiles[name]
        mark = "→" if name == active else " "
        key = "有 key" if p.get("api_key") else "无 key"
        print(f" {mark} {i}. {name:<12} {p.get('model', ''):<18} {key}")
    print()
    pick = input("选一个设为当前（回车跳过）: ").strip()
    if pick.isdigit() and 1 <= int(pick) <= len(profiles):
        active = sorted(profiles)[int(pick) - 1]
    print("\n新增/修改（回车保留原值）")
    for name, url, model in PRESETS:
        print(f"  · {name:<10} {url}")
    name = input("配置名 [新名字则新建]: ").strip() or active or "默认"
    cur = profiles.get(name, {})
    for key, label, secret in (("api_key", "API Key", True),
                               ("base_url", "Base URL", False),
                               ("model", "模型名", False)):
        shown = ("*" * 8) if (secret and cur.get(key)) else cur.get(key, "")
        v = input(f"{label} [{shown}]: ").strip()
        if v:
            cur[key] = v
    if cur:
        profiles[name] = cur
        active = name
    path = jolt_ai.save_profiles(profiles, active)
    print(f"\n已保存 {path}（当前：{active}）")


def run_gui():
    try:
        import tkinter as tk
        from tkinter import font as tkfont, messagebox
    except ImportError:
        return run_cli()

    from tkinter import ttk

    profiles, active = jolt_ai.load_profiles()
    if not profiles:
        profiles = {"默认": {"api_key": "", "base_url": "https://api.deepseek.com/v1",
                             "model": "gpt-4o-mini"}}
        active = "默认"

    root = tk.Tk()
    root.title("Jolt 模型配置")
    root.geometry("760x470")
    root.minsize(680, 420)
    root.configure(bg=BG)
    dark_title(root.winfo_id())
    ico = os.path.join(getattr(sys, "_MEIPASS",
                               os.path.dirname(os.path.abspath(__file__))),
                       "assets", "jolt.ico")
    if os.path.exists(ico):
        try:
            root.iconbitmap(ico)
        except tk.TclError:
            pass

    fams = set(tkfont.families(root))
    ui = next((f for f in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")
               if f in fams), "TkDefaultFont")
    mono = next((f for f in ("Cascadia Mono", "Consolas") if f in fams), "Courier New")

    state = {"active": active}

    # 底部按钮先占位
    bar = tk.Frame(root, bg=PANEL, height=48)
    bar.pack(side="bottom", fill="x")
    bar.pack_propagate(False)

    def btn(text, cmd, accent=False):
        b = tk.Button(bar, text=text, command=cmd, bd=0,
                      bg=ACCENT if accent else PANEL,
                      fg="#101315" if accent else FG,
                      activebackground=ACCENT if accent else SEL,
                      activeforeground="#101315" if accent else FG,
                      font=(ui, 10), padx=14, pady=4, cursor="hand2")
        b.pack(side="left", padx=(10, 0), pady=9)
        return b

    body = tk.Frame(root, bg=BG)
    body.pack(fill="both", expand=True)

    left = tk.Frame(body, bg=PANEL, width=230)
    left.pack(side="left", fill="y")
    left.pack_propagate(False)
    tk.Label(left, text="已配置的模型", bg=PANEL, fg=MUTED,
             font=(ui, 9), anchor="w").pack(fill="x", padx=12, pady=(12, 6))

    style = ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("P.Treeview", background=PANEL, fieldbackground=PANEL,
                    foreground=FG, borderwidth=0, rowheight=30, font=(ui, 10))
    style.map("P.Treeview", background=[("selected", SEL)])

    tree = ttk.Treeview(left, show="tree", style="P.Treeview")
    tree.pack(fill="both", expand=True, padx=4, pady=(0, 8))

    right = tk.Frame(body, bg=BG)
    right.pack(side="left", fill="both", expand=True, padx=18, pady=14)

    tk.Label(right, text="名称", bg=BG, fg=MUTED, font=(ui, 9),
             anchor="w").pack(fill="x")
    v_name = tk.StringVar()
    tk.Entry(right, textvariable=v_name, bg=PANEL, fg=FG, insertbackground=ACCENT,
             bd=0, font=(ui, 11)).pack(fill="x", ipady=5, pady=(2, 10))

    tk.Label(right, text="预设（选一个自动填下面两项）", bg=BG, fg=MUTED,
             font=(ui, 9), anchor="w").pack(fill="x")
    v_preset = tk.StringVar(value=PRESETS[0][0])
    ttk.Combobox(right, textvariable=v_preset, state="readonly",
                 values=[p[0] for p in PRESETS]).pack(fill="x", pady=(2, 10))

    fields = {}
    for key, label, secret in (("base_url", "Base URL", False),
                               ("model", "模型名", False),
                               ("api_key", "API Key", True)):
        tk.Label(right, text=label, bg=BG, fg=MUTED, font=(ui, 9),
                 anchor="w").pack(fill="x")
        v = tk.StringVar()
        e = tk.Entry(right, textvariable=v, bg=PANEL, fg=FG,
                     insertbackground=ACCENT, bd=0, font=(mono, 11),
                     show="*" if secret else "")
        e.pack(fill="x", ipady=5, pady=(2, 10))
        fields[key] = v

    status = tk.Label(root, text="", bg=BG, fg=MUTED, font=(ui, 9), anchor="w")
    status.pack(side="bottom", fill="x", padx=18, pady=(0, 4))

    def refresh(select=None):
        tree.delete(*tree.get_children())
        for name in sorted(profiles):
            mark = "● " if name == state["active"] else "   "
            tree.insert("", "end", text=mark + name, values=[name])
        for iid in tree.get_children():
            if tree.item(iid, "values")[0] == (select or state["active"]):
                tree.selection_set(iid)
                tree.focus(iid)
                break

    def load_into_form(name):
        p = profiles.get(name, {})
        v_name.set(name)
        fields["base_url"].set(p.get("base_url", ""))
        fields["model"].set(p.get("model", ""))
        fields["api_key"].set(p.get("api_key", ""))

    def on_select(_evt=None):
        sel = tree.selection()
        if sel:
            load_into_form(tree.item(sel[0], "values")[0])

    def apply_preset(_evt=None):
        for name, url, model in PRESETS:
            if name == v_preset.get():
                fields["base_url"].set(url)
                fields["model"].set(model)

    def do_save():
        name = v_name.get().strip()
        if not name:
            messagebox.showwarning("Jolt", "给这个配置起个名字")
            return
        profiles[name] = {
            "base_url": fields["base_url"].get().strip(),
            "model": fields["model"].get().strip(),
            "api_key": fields["api_key"].get().strip(),
        }
        state["active"] = name
        jolt_ai.save_profiles(profiles, state["active"])
        refresh(name)
        status.config(text=f"已保存并设为当前：{name}")

    def do_use():
        name = v_name.get().strip()
        if name in profiles:
            state["active"] = name
            jolt_ai.save_profiles(profiles, name)
            refresh(name)
            status.config(text=f"当前模型：{name}")

    def do_new():
        n = 1
        while f"模型{n}" in profiles:
            n += 1
        name = f"模型{n}"
        profiles[name] = {"base_url": "https://api.deepseek.com/v1",
                          "model": "deepseek-chat", "api_key": ""}
        refresh(name)
        load_into_form(name)

    def do_delete():
        name = v_name.get().strip()
        if name in profiles and len(profiles) > 1:
            if messagebox.askyesno("Jolt", f"删除 {name}？"):
                profiles.pop(name)
                state["active"] = sorted(profiles)[0]
                jolt_ai.save_profiles(profiles, state["active"])
                refresh()
                load_into_form(state["active"])

    def do_test():
        p = jolt_ai.Provider()
        status.config(text="当前生效：" + p.describe() +
                      ("" if not p.offline else "（没配 key，走离线 mock）"))

    btn("保存并设为当前", do_save, accent=True)
    btn("设为当前", do_use)
    btn("新建", do_new)
    btn("删除", do_delete)
    btn("测试", do_test)

    tree.bind("<<TreeviewSelect>>", on_select)
    for child in right.winfo_children():
        if isinstance(child, ttk.Combobox):
            child.bind("<<ComboboxSelected>>", apply_preset)

    refresh()
    load_into_form(state["active"])
    status.config(text="配置文件：" + jolt_ai.config_paths()[0])
    root.mainloop()


def main(argv):
    if "--cli" in argv or "-c" in argv:
        return run_cli()
    import jolt
    jolt.hide_own_console()
    enable_dpi()
    return run_gui()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
