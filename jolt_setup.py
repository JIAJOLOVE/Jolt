#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt 模型配置向导。

双击 / 右键菜单 / 终端 三种入口都能用：

    python jolt_setup.py          GUI（tkinter）
    python jolt_setup.py --cli    终端问答

配置写到 ~/.jolt/config.json，脚本里永远不含密钥。
环境变量仍然优先级最高，方便 CI 和临时覆盖。
"""
import json
import os
import sys

import jolt_ai

PRESETS = [
    ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
    ("DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"),
    ("通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    ("Kimi", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    ("本地 Ollama", "http://localhost:11434/v1", "llama3"),
]


def save_config(cfg):
    path = jolt_ai.user_config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return path


def run_cli():
    cfg = jolt_ai.load_config()
    print("Jolt 模型配置（直接回车保留当前值）\n")
    for i, (name, url, model) in enumerate(PRESETS, 1):
        print(f"  {i}. {name:<10} {url}")
    print()
    pick = input("选择预设编号（留空跳过）: ").strip()
    if pick.isdigit() and 1 <= int(pick) <= len(PRESETS):
        _, url, model = PRESETS[int(pick) - 1]
        cfg["base_url"], cfg["model"] = url, model

    for key, label, secret in (
        ("api_key", "API Key", True),
        ("base_url", "Base URL", False),
        ("model", "模型名", False),
    ):
        cur = cfg.get(key, "")
        shown = ("*" * 8) if (secret and cur) else cur
        val = input(f"{label} [{shown}]: ").strip()
        if val:
            cfg[key] = val

    path = save_config(cfg)
    print(f"\n已写入 {path}")
    p = jolt_ai.Provider()
    print(f"当前状态: {p.describe()}")


def run_gui():
    try:
        import tkinter as tk
        from tkinter import messagebox, ttk
    except ImportError:
        print("这个 Python 没带 tkinter，改用终端模式。\n")
        return run_cli()

    cfg = jolt_ai.load_config()

    root = tk.Tk()
    root.title("Jolt 模型配置")
    root.resizable(False, False)
    root.configure(padx=18, pady=14)

    tk.Label(root, text="预设", anchor="w").grid(row=0, column=0, sticky="w")
    preset = tk.StringVar(value=PRESETS[0][0])
    combo = ttk.Combobox(root, textvariable=preset, state="readonly",
                         values=[p[0] for p in PRESETS], width=38)
    combo.grid(row=0, column=1, columnspan=2, sticky="we", pady=(0, 8))

    vars_ = {}
    for i, (key, label, secret) in enumerate(
            (("api_key", "API Key", True),
             ("base_url", "Base URL", False),
             ("model", "模型名", False)), start=1):
        tk.Label(root, text=label, anchor="w").grid(row=i, column=0, sticky="w")
        v = tk.StringVar(value=cfg.get(key, ""))
        ent = tk.Entry(root, textvariable=v, width=40,
                       show="*" if secret else "")
        ent.grid(row=i, column=1, columnspan=2, sticky="we", pady=2)
        vars_[key] = v

    status = tk.Label(root, text="", anchor="w", fg="#666")
    status.grid(row=4, column=0, columnspan=3, sticky="we", pady=(6, 0))

    def apply_preset(_evt=None):
        for name, url, model in PRESETS:
            if name == preset.get():
                vars_["base_url"].set(url)
                vars_["model"].set(model)
                break

    combo.bind("<<ComboboxSelected>>", apply_preset)

    def on_save():
        new = {k: v.get().strip() for k, v in vars_.items()}
        if not new.get("api_key"):
            messagebox.showwarning("缺少 API Key", "不填 Key 就只能跑离线 mock 模式。")
        path = save_config(new)
        status.config(text=f"已保存到 {path}")

    def on_test():
        p = jolt_ai.Provider()
        status.config(text="当前状态: " + p.describe())

    btns = tk.Frame(root)
    btns.grid(row=5, column=0, columnspan=3, sticky="e", pady=(12, 0))
    tk.Button(btns, text="测试当前配置", command=on_test).pack(side="left", padx=4)
    tk.Button(btns, text="保存", command=on_save, width=10).pack(side="left", padx=4)

    status.config(text="配置文件: " + jolt_ai.user_config_path())
    root.mainloop()


def main(argv):
    if "--cli" in argv or "-c" in argv:
        return run_cli()
    return run_gui()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
