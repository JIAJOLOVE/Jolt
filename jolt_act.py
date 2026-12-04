#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""act 的宿主实现：键鼠动作 + 让 AI 规划一串动作。

机器码只负责把 (操作码, 数字, 数字, 字符串) 递过来，
真正按下去的是这里——和 sc / look 走同一条边界。
"""
import ctypes
import time
from ctypes import wintypes

user32 = ctypes.windll.user32

# INPUT 结构（x64 下 40 字节）
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _send(*inputs):
    n = len(inputs)
    arr = (INPUT * n)(*inputs)
    sent = user32.SendInput(n, arr, ctypes.sizeof(INPUT))
    return sent == n


def _mouse(dx, dy, flags):
    mi = MOUSEINPUT(dx, dy, 0, flags, 0, None)
    return INPUT(type=INPUT_MOUSE, u=_U(mi=mi))


def click(x, y):
    """绝对坐标点击"""
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)
    ax = int(x * 65535 / max(sw - 1, 1))
    ay = int(y * 65535 / max(sh - 1, 1))
    _send(_mouse(ax, ay, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE))
    time.sleep(0.02)
    _send(_mouse(ax, ay, MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE),
          _mouse(ax, ay, MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE))


def type_text(s):
    """逐字符输入（支持中文，用 UNICODE 扫描码）"""
    for ch in s:
        code = ord(ch)
        _send(INPUT(type=INPUT_KEYBOARD, u=_U(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, None))),
              INPUT(type=INPUT_KEYBOARD,
                    u=_U(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, None))))
        time.sleep(0.005)


VK = {
    "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "up": 0x26, "down": 0x28,
    "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23,
    "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
}


def press(combo):
    """支持 "enter"、"ctrl+s" 这种组合键"""
    keys = [k.strip().lower() for k in combo.split("+") if k.strip()]
    vks = []
    for k in keys:
        if k in VK:
            vks.append(VK[k])
        elif len(k) == 1:
            vks.append(ord(k.upper()))
        else:
            return False
    for vk in vks:
        _send(INPUT(type=INPUT_KEYBOARD, u=_U(ki=KEYBDINPUT(vk, 0, 0, 0, None))))
        time.sleep(0.01)
    for vk in reversed(vks):
        _send(INPUT(type=INPUT_KEYBOARD,
                    u=_U(ki=KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, None))))
        time.sleep(0.01)
    return True


# ---------- 给 AI 规划用 ----------

ALLOWED = {"click", "type", "key", "wait"}


def plan(instruction):
    """让模型把一句话拆成一串确定动作，返回 [(op, args), ...]"""
    import json
    import jolt_ai

    p = jolt_ai.Provider()
    if p.offline:
        return []
    ask = (
        "把下面这句话拆成键盘鼠标动作，只输出 JSON 数组，不要解释。\n"
        "每个元素形如：\n"
        '  {"op":"click","x":整数,"y":整数}\n'
        '  {"op":"type","text":"要输入的文字"}\n'
        '  {"op":"key","key":"enter"}   // 支持 ctrl+s 这种组合\n'
        '  {"op":"wait","ms":整数}\n'
        f"最多 20 个动作。指令：{instruction}"
    )
    raw = p.complete(ask)
    if not raw:
        return []
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if "```" in text[3:] else text
    a, b = text.find("["), text.rfind("]")
    if a < 0 or b <= a:
        return []
    try:
        items = json.loads(text[a:b + 1])
    except Exception:
        return []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        op = str(it.get("op", "")).lower()
        if op not in ALLOWED:
            continue
        out.append((op, it))
    return out


def execute(op, a=0, b=0, s=""):
    """统一入口：机器码传 (操作码, 数字, 数字, 字符串) 到这里"""
    if op == 1:
        click(a, b)
    elif op == 2:
        type_text(s)
    elif op == 3:
        press(s)
    elif op == 4:
        time.sleep(max(a, 0) / 1000.0)
    elif op == 5:
        for name, it in plan(s):
            if name == "click":
                click(int(it.get("x", 0)), int(it.get("y", 0)))
            elif name == "type":
                type_text(str(it.get("text", "")))
            elif name == "key":
                press(str(it.get("key", "")))
            elif name == "wait":
                time.sleep(max(int(it.get("ms", 100)), 0) / 1000.0)
    return 0
