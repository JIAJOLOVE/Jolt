#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt.exe 的入口：按参数决定干什么。

    Jolt                    → 打开工作室
    Jolt 脚本.jol           → 跑脚本
    Jolt studio [文件]      → 工作室
    Jolt setup              → 配置模型
    Jolt hud 脚本.jol       → 控制窗
"""
import os
import sys


def _base():
    """打包后资源在 sys._MEIPASS，开发时在脚本目录"""
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def main(argv):
    # 让 .jol 里的相对路径能按预期工作
    base = _base()
    if base not in sys.path:
        sys.path.insert(0, base)

    args = list(argv)
    # GUI 入口不要那个黑窗口：先把控制台藏了（从终端启动时它不会动，见 hide_own_console）
    if not args or args[0] in ("studio", "setup"):
        import jolt
        jolt.hide_own_console()

    if args:
        cmd = args[0]
        if cmd == "studio":
            import jolt_studio
            return jolt_studio.main(args[1:]) or 0
        if cmd == "setup":
            import jolt_setup
            return jolt_setup.main(args[1:]) or 0
        if cmd == "hud":
            import jolt_hud
            return jolt_hud.main(args[1:]) or 0
        if cmd.endswith(".jol"):
            import jolt
            return jolt.main(["jolt"] + args)

    if not args:
        # 双击：直接开工作室
        import jolt_studio
        return jolt_studio.main([]) or 0

    import jolt
    return jolt.main(["jolt"] + args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except Exception as ex:
        print(f"Jolt 启动失败: {ex}", file=sys.stderr)
        sys.exit(1)
