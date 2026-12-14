#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt 插件：头文件插件（header）与拓展插件（extension）。

插件都放在 jolt.py 同级的 plugins/<名字>/plugin.json 文件夹里。

  头文件插件 type="header"
    像头文件一样，把「认识某种文件」的能力挂进语言和输出框。
    例：ai-preview 让 .ai / .pdf 能在 Studio 输出框里直接显示第一页。
    入口脚本导出 preview(path, out_dir=None) -> 图片路径 或 None。

  拓展插件 type="extension"
    独立的功能 / 界面，用命令调起。
    例：blocks 编程拼图，安装后 `jolt blocks` 打开。
    入口脚本以子进程运行；commands 声明它注册的命令名。

plugin.json 字段：
    name        插件名（唯一）
    title       显示名
    type        "header" 或 "extension"
    version     版本
    entry       入口文件（相对插件目录）：头文件是导出 preview() 的 .py，
                拓展是运行的 .py
    exts        仅头文件：处理的扩展名，如 [".ai", ".pdf"]
    commands    仅拓展：注册的命令，如 ["blocks"]
    description 说明
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = os.environ.get("JOLT_PLUGIN_DIR") or os.path.join(HERE, "plugins")
_MODS = {}


def _roots():
    return [PLUGIN_DIR]


def discover():
    """扫描插件目录，返回所有清单（含停用的，用 _enabled 标记）。"""
    seen = set()
    out = []
    for root in _roots():
        if not os.path.isdir(root):
            continue
        for dname in sorted(os.listdir(root)):
            d = os.path.join(root, dname)
            mf = os.path.join(d, "plugin.json")
            if not os.path.isfile(mf):
                continue
            try:
                with open(mf, "r", encoding="utf-8-sig") as fh:
                    m = json.load(fh)
            except Exception:
                m = {"name": dname, "title": "（清单读不出来）"}
            name = str(m.get("name") or dname)
            if name in seen:
                continue
            seen.add(name)
            m["_name"] = name
            m["_dir"] = d
            m["_enabled"] = not os.path.isfile(os.path.join(d, ".disabled"))
            out.append(m)
    return out


def find(name):
    for p in discover():
        if p["_name"] == name or os.path.basename(p["_dir"]) == name:
            return p
    return None


def _exts(p):
    out = []
    for e in (p.get("exts") or []):
        e = str(e).lower()
        if not e.startswith("."):
            e = "." + e
        out.append(e)
    return out


def header_plugins():
    return [p for p in discover() if p.get("type") == "header" and p.get("_enabled")]


def header_exts():
    """所有已启用头文件插件声明的扩展名。"""
    out = []
    for p in header_plugins():
        for e in _exts(p):
            if e not in out:
                out.append(e)
    return out


def find_header(path):
    ext = os.path.splitext(path)[1].lower()
    for p in header_plugins():
        if ext in _exts(p):
            return p
    return None


def _entry_path(p):
    fp = os.path.join(p["_dir"], str(p.get("entry") or ""))
    return fp if p.get("entry") and os.path.isfile(fp) else None


def _load(p):
    fp = _entry_path(p)
    if not fp:
        return None
    try:
        key = (fp, os.path.getmtime(fp))
    except OSError:
        return None
    mod = _MODS.get(key)
    if mod is None:
        modname = "jolt_plugin_" + "".join(
            c if c.isalnum() or c == "_" else "_" for c in p["_name"])
        spec = importlib.util.spec_from_file_location(modname, fp)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception:
            return None
        _MODS[key] = mod
    return mod


def preview(path, out_dir=None):
    """按已安装的头文件插件把文件渲染成可显示图片；失败返回 None。"""
    if not path or not os.path.isfile(path):
        return None
    p = find_header(path)
    if not p:
        return None
    mod = _load(p)
    fn = getattr(mod, "preview", None) if mod is not None else None
    if not callable(fn):
        return None
    try:
        try:
            out = fn(path, out_dir)
        except TypeError:
            out = fn(path)
    except Exception:
        return None
    return out if out and os.path.isfile(out) else None


def command(name):
    """按命令名找已启用的拓展插件。"""
    for p in discover():
        if not p.get("_enabled"):
            continue
        if name in (p.get("commands") or []):
            return p
    return None


def run_extension(p, args):
    fp = _entry_path(p)
    if not fp:
        print("插件 %s 缺少入口文件 %s" % (p["_name"], p.get("entry")), file=sys.stderr)
        return 1
    env = dict(os.environ)
    pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = HERE + (os.pathsep + pp if pp else "")
    try:
        return subprocess.call([sys.executable, fp] + [str(a) for a in args], env=env)
    except Exception as ex:
        print("插件 %s 启动失败: %s" % (p["_name"], ex), file=sys.stderr)
        return 1


# ============================================================ 命令行

HELP = """jolt plugin —— 插件管理

  jolt plugin list              看装了哪些插件
  jolt plugin info <名字>       看单个插件
  jolt plugin install <目录>    装一个插件（复制到 plugins/）
  jolt plugin remove <名字>     卸载
  jolt plugin enable <名字>     启用
  jolt plugin disable <名字>    停用
  jolt plugin preview <文件>    用头文件插件把文件渲染成图片

插件放在 jolt.py 同级的 plugins/<名字>/plugin.json。
  头文件插件：给语言和输出框补一种文件（如 .ai / .pdf）的显示能力
  拓展插件：独立功能 / 界面，装好之后用命令调起（如 jolt blocks）
"""


def _cmd_list():
    ps = discover()
    if not ps:
        print("还没有插件。插件目录：" + PLUGIN_DIR)
        return 0
    print("插件目录：" + PLUGIN_DIR)
    for p in ps:
        kind = {"header": "头文件", "extension": "拓展"}.get(p.get("type"), "?")
        state = "启用" if p["_enabled"] else "停用"
        print("  [%s] %s  %s  %s  v%s" % (
            state, kind, p["_name"], p.get("title", ""), p.get("version", "")))
        if p.get("type") == "header":
            print("         扩展名：" + " ".join(_exts(p)))
        if p.get("type") == "extension":
            cmds = p.get("commands") or []
            print("         命令：" + " / ".join("jolt " + c for c in cmds))
    return 0


def _cmd_info(argv):
    if not argv:
        print("用法: jolt plugin info <名字>", file=sys.stderr)
        return 1
    p = find(argv[0])
    if not p:
        print("没有这个插件: " + argv[0], file=sys.stderr)
        return 1
    print("名字：    " + p["_name"])
    print("类型：    " + str(p.get("type")))
    print("标题：    " + str(p.get("title", "")))
    print("版本：    " + str(p.get("version", "")))
    print("状态：    " + ("启用" if p["_enabled"] else "停用"))
    print("目录：    " + p["_dir"])
    print("入口：    " + str(p.get("entry", "")))
    if p.get("type") == "header":
        print("扩展名：  " + " ".join(_exts(p)))
    if p.get("type") == "extension":
        print("命令：    " + " ".join(p.get("commands") or []))
    print("说明：    " + str(p.get("description", "")))
    return 0


def _cmd_install(argv):
    if not argv:
        print("用法: jolt plugin install <插件目录>", file=sys.stderr)
        return 1
    src = os.path.abspath(argv[0])
    mf = os.path.join(src, "plugin.json")
    if not os.path.isfile(mf):
        print("不是插件目录（缺 plugin.json）：" + src, file=sys.stderr)
        return 1
    try:
        with open(mf, "r", encoding="utf-8-sig") as fh:
            m = json.load(fh)
    except Exception as ex:
        print("清单读不出来：" + str(ex), file=sys.stderr)
        return 1
    name = str(m.get("name") or os.path.basename(src))
    dst = os.path.join(PLUGIN_DIR, name)
    if os.path.abspath(src) == os.path.abspath(dst):
        print("这个目录本身就是插件目录：" + dst)
        return 0
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    os.makedirs(PLUGIN_DIR, exist_ok=True)
    shutil.copytree(src, dst)
    print("已安装插件 %s → %s" % (name, dst))
    return 0


def _cmd_remove(argv):
    if not argv:
        print("用法: jolt plugin remove <名字>", file=sys.stderr)
        return 1
    p = find(argv[0])
    if not p:
        print("没有这个插件: " + argv[0], file=sys.stderr)
        return 1
    try:
        shutil.rmtree(p["_dir"])
    except OSError as ex:
        print("卸载失败: " + str(ex), file=sys.stderr)
        return 1
    print("已卸载插件 " + p["_name"])
    return 0


def _cmd_toggle(argv, enable):
    if not argv:
        print("用法: jolt plugin %s <名字>" % ("enable" if enable else "disable"), file=sys.stderr)
        return 1
    p = find(argv[0])
    if not p:
        print("没有这个插件: " + argv[0], file=sys.stderr)
        return 1
    flag = os.path.join(p["_dir"], ".disabled")
    try:
        if enable:
            if os.path.isfile(flag):
                os.remove(flag)
            print("已启用插件 " + p["_name"])
        else:
            with open(flag, "w", encoding="utf-8") as fh:
                fh.write("disabled\n")
            print("已停用插件 " + p["_name"])
    except OSError as ex:
        print("操作失败: " + str(ex), file=sys.stderr)
        return 1
    return 0


def _cmd_preview(argv):
    if not argv:
        print("用法: jolt plugin preview <文件>", file=sys.stderr)
        return 1
    path = argv[0]
    p = find_header(path)
    if not p:
        print("没有能处理这个扩展名的头文件插件：" + path, file=sys.stderr)
        return 1
    out = preview(path)
    if not out:
        print("插件 %s 没能渲染：%s" % (p["_name"], path), file=sys.stderr)
        return 1
    print(out)
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(HELP)
        return 0
    cmd = argv[0]
    rest = argv[1:]
    if cmd == "list":
        return _cmd_list()
    if cmd == "info":
        return _cmd_info(rest)
    if cmd == "install":
        return _cmd_install(rest)
    if cmd == "remove":
        return _cmd_remove(rest)
    if cmd == "enable":
        return _cmd_toggle(rest, True)
    if cmd == "disable":
        return _cmd_toggle(rest, False)
    if cmd == "preview":
        return _cmd_preview(rest)
    print("不认识的子命令: %s\n\n%s" % (cmd, HELP), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
