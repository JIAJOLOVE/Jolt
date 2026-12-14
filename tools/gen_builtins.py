#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 jolt.py 的 apply_builtin 导出内建函数表，重新生成 docs/reference.md 的第 4 节。

只有一条规矩：**函数名和参数个数只来自源码**（ast 解析 `apply_builtin`），不手抄。
说明文字维护在下面的 CATALOG 里，两边必须一一对上：
    - 源码里有、CATALOG 里没有 -> 报错（加了内建忘了写说明）
    - CATALOG 里有、源码里没有 -> 报错（删了内建忘了删文档）
  所以这份词典不会再「落后于代码」——落后就直接构建失败。

用法：
    python tools/gen_builtins.py            # 写回 docs/reference.md
    python tools/gen_builtins.py --check    # 只检查是否最新，过时就退出 1
"""

import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOLT = os.path.join(ROOT, "jolt.py")
DOC = os.path.join(ROOT, "docs", "reference.md")
ZH_DOC = os.path.join(ROOT, "词典", "中文词典.md")
ZH_BEGIN = "## 四、内建函数"
STUDIO = os.path.join(ROOT, "jolt_studio.py")
TMLANG = os.path.join(ROOT, "editors", "vscode", "syntaxes", "jolt.tmLanguage.json")

BEGIN = "<!-- BEGIN BUILTINS"
END = "<!-- END BUILTINS -->"

# 参数个数无法从 need() 推出来的几个，显式写死。
ARITY = {
    "min": "1 或 2",
    "max": "1 或 2",
    "paint": "1 或 2",
    "repaint": "1 或 2",
    "vec": "1 到 3",
    "vectorize": "1 到 3",
    "edit": "2 或 3",
    "imageedit": "2 或 3",
    "gen": "1 到 3",
    "imagegen": "1 到 3",
    "chars": "1",
    "setptr": "2",
    "refs": "1",
    "deref": "2",
    "regex_replace": "3",
    "json": "1",
    "shell": "1",
    "args": "0",
    "can_gen": "0",
    "basename": "1",
    "dirname": "1",
    "can_ai": "0",
    "nl": "0",
    "tab": "0",
}

CATEGORY_ORDER = ["字符串", "数值", "列表", "映射", "输入与文件", "文本与 HTML",
                  "命令行参数", "开发", "图片"]

# name -> (category, description)
CATALOG = {
    # 字符串
    "len": ("字符串", "长度：字符串按字符、列表与 map 按元素个数"),
    "count": ("字符串", "子串出现次数"),
    "startswith": ("字符串", "是否以 p 开头 → bool"),
    "endswith": ("字符串", "是否以 p 结尾 → bool"),
    "split": ("字符串", "按分隔符切开 → list[string]"),
    "split_ws": ("字符串", "按空白切开 → list[string]"),
    "join": ("字符串", "列表用分隔符拼成一个字符串"),
    "upper": ("字符串", "转大写"),
    "lower": ("字符串", "转小写"),
    "trim": ("字符串", "去掉首尾空白"),
    "replace": ("字符串", "把 a 全部换成 b"),
    "chars": ("字符串", "把字符串拆成单字列表"),
    "regex_replace": ("字符串", "正则替换：regex_replace(文本, 模式, 替换)"),
    "pad": ("字符串", "右补空格到宽度 n；够长就原样返回，不截断"),
    "num": ("字符串", "字符串转数字：能转 int 就 int，否则 float；不像数字按 0 并告警"),
    "str": ("字符串", "任意值转字符串（列表按行连接）"),
    # 数值
    "abs": ("数值", "绝对值（浮点走清符号位，不取补码）"),
    "round": ("数值", "四舍五入、远离零 → int"),
    "floor": ("数值", "向下取整 → int"),
    "ceil": ("数值", "向上取整 → int"),
    "sqrt": ("数值", "平方根 → float；负数报 E0310"),
    "min": ("数值", "列表最小值；或 min(a, b)。空列表报 E0301"),
    "max": ("数值", "列表最大值；或 max(a, b)。空列表报 E0301"),
    "sum": ("数值", "列表求和"),
    "avg": ("数值", "列表平均 → float；空列表给 0.0"),
    # 列表
    "sort": ("列表", "升序，返回新列表，原列表不动"),
    "reverse": ("列表", "反转，返回新列表"),
    "index": ("列表", "第一个匹配元素的下标（1 基），找不到给 0"),
    "slice": ("列表", "取第 a..b 个元素（1 基、含两端）"),
    # 映射
    "has": ("映射", "键是否存在 → bool（键只能是 string 或 int）"),
    "keys": ("映射", "键的列表"),
    "values": ("映射", "值的列表"),
    # 输入与文件
    "input": ("输入与文件", "标准输入读一行"),
    "input_all": ("输入与文件", "标准输入读全部"),
    "read": ("输入与文件", "读文本文件 → string（相对脚本目录）"),
    "exists": ("输入与文件", "路径是否存在 → bool（碰文件系统，编译器不支持）"),
    # 文本与 HTML
    "esc": ("文本与 HTML", "HTML 转义 & < > \""),
    "tag": ("文本与 HTML", "拼出 <标签>内容</标签>"),
    "tagc": ("文本与 HTML", "拼出带 class 的标签"),
    "nl": ("文本与 HTML", "换行符——字符串不转义，换行只能用它"),
    "tab": ("文本与 HTML", "制表符"),
    "strip_fence": ("文本与 HTML", "去掉模型回复外面的 ``` 围栏"),
    # 命令行参数
    "args": ("命令行参数", "全部命令行参数 → list[string]"),
    "opt": ("命令行参数", "取 --flag 后面的值，没有就给缺省"),
    "has_arg": ("命令行参数", "有没有这个参数 → bool"),
    # 开发 / 图片
    "syntax_ok": ("开发", "这段文本能不能解析（只看语法）→ bool"),
    "basename": ("字符串", "取路径里的文件名"),
    "dirname": ("字符串", "取路径里的目录部分"),
    "can_gen": ("开发", "本地出图服务（ComfyUI）是否在线 → bool"),
    "json": ("开发", "把 JSON 文本解析成映射或列表"),
    "setptr": ("开发", "通过指针写值：setptr(p, 值)"),
    "deref": ("开发", "安全解引用：deref(p, 默认值)，指针失效时返回默认值"),
    "refs": ("列表", "把列表或映射的元素变成指针列表，配合 for 遍历"),
    "shell": ("开发", "执行外部命令，返回标准输出；失败会报错"),
    "can_ai": ("开发", "是否配了可用的模型 API Key → bool"),
    "paint": ("图片", "一笔一笔重绘图片；第二个参数是层数，默认 5"),
    "gen": ("图片", "本地出图（ComfyUI）；参数：提示词 [宽 高]，结果存到脚本旁的 图片/"),
    "edit": ("图片", "图生图：保留轮廓按提示词重画；参数：路径 提示词 [改动强度 0.3-0.9]"),
    "vec": ("图片", "位图转 SVG；参数：路径 [颜色数 3-16] [coarse|medium|fine]"),
    "vectorize": ("图片", "同 vec（旧名）"),
    "edit": ("图片", "图生图：保留轮廓按提示词重画；参数：路径 提示词 [改动强度 0.3-0.9]"),
    "imageedit": ("图片", "同 edit（旧名）"),
    "gen": ("图片", "本地出图（ComfyUI）；参数：提示词 [宽 高]"),
    "imagegen": ("图片", "同 gen（旧名）"),
    "repaint": ("图片", "同 paint（旧名）"),
}


class DocError(Exception):
    pass


def load_entries():
    """解析 apply_builtin，返回 [(名字, 参数个数)]，按源码顺序。"""
    with open(JOLT, "r", encoding="utf-8-sig") as fh:
        tree = ast.parse(fh.read(), JOLT)

    fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "apply_builtin":
            fn = node
            break
    if fn is None:
        raise DocError("jolt.py 里找不到 apply_builtin，解析方式和源码对不上了")

    found = []
    for node in fn.body:
        if not isinstance(node, ast.If):
            continue
        names = test_names(node.test)
        if not names:
            continue
        arity = branch_arity(node.body)
        for n in names:
            found.append((n, arity))
    return found


def test_names(test):
    """认出 `name == "x"` 和 `name in ("x", "y")`，返回名字列表。"""
    if not isinstance(test, ast.Compare):
        return []
    if not (isinstance(test.left, ast.Name) and test.left.id == "name"):
        return []
    if len(test.ops) != 1:
        return []
    op, right = test.ops[0], test.comparators[0]
    if isinstance(op, ast.Eq) and isinstance(right, ast.Constant) and isinstance(right.value, str):
        return [right.value]
    if isinstance(op, ast.In) and isinstance(right, ast.Tuple):
        out = []
        for elt in right.elts:
            if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                return []
            out.append(elt.value)
        return out
    return []


def branch_arity(body):
    """分支里第一个 need(N) 就是参数个数；没有就交给 ARITY 表。"""
    for stmt in body:
        for node in ast.walk(stmt):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "need"
                    and len(node.args) == 1
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, int)):
                return str(node.args[0].value)
    return None


def build_locked():
    """名字、参数、说明三者对齐后再落成 markdown。"""
    entries = load_entries()
    arities = {}
    for n, a in entries:
        if n in arities:
            raise DocError(f"apply_builtin 里 {n} 出现了两次，先修源码")
        if a is None:
            if n not in ARITY:
                raise DocError(f"{n} 推不出参数个数（分支里没有 need(N)），"
                               f"请在 gen_builtins.py 的 ARITY 表里补上")
            a = ARITY[n]
        arities[n] = a

    for n in arities:
        if n not in CATALOG:
            raise DocError(f"源码里有内建 {n}，但 gen_builtins.py 的 CATALOG 里没有说明")
    for n in CATALOG:
        if n not in arities:
            raise DocError(f"CATALOG 里有 {n}，但 apply_builtin 里已经没有这个内建了")

    bad = [c for c, _ in CATALOG.values() if c not in CATEGORY_ORDER]
    if bad:
        raise DocError(f"未知分类: {sorted(set(bad))}")

    lines = [
        BEGIN + "（由 python tools/gen_builtins.py 生成，别手改） -->",
        f"## 4. 内建函数（{len(arities)} 个）",
        "",
        "> 函数名与参数个数由 `jolt.py` 的 `apply_builtin` 导出。加完新内建跑一遍"
        " `python tools/gen_builtins.py`；`--check` 会在文档落后时退出 1。",
    ]
    grouped = {c: [] for c in CATEGORY_ORDER}
    for name, (cat, desc) in CATALOG.items():
        grouped[cat].append((name, arities[name], desc))

    for cat in CATEGORY_ORDER:
        rows = grouped[cat]
        if not rows:
            continue
        lines += ["", f"### {cat}", "", "| 函数 | 参数个数 | 说明 |", "|---|---|---|"]
        for name, ar, desc in sorted(rows, key=lambda r: r[0]):
            lines.append(f"| `{name}` | {ar} | {desc} |")
    lines += ["", END]
    return "\n".join(lines) + "\n"


def splice(text, block):
    """把标记区整体换掉。

    正则一次性吃掉 BEGIN 到 END，并把块末尾的换行去掉、把结尾多余空行收成一个空行，
    这样重复跑结果完全一样（幂等）；否则每跑一次就多一行，--check 永远说落后。
    """
    pattern = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)
    if not pattern.search(text):
        raise DocError(f"docs/reference.md 里没有 {BEGIN} … --> 标记，"
                       f"先在要生成的那一节前后加上标记")
    new = pattern.sub(lambda _m: block.rstrip("\n"), text, count=1)
    return re.sub(re.escape(END) + r"\n{3,}", END + "\n\n", new)


def check_zh_dict(names):
    """中文词典是手写的（要中文名、要能跑的例子），生成不了，只能核对有没有漏。

    两件事都查：每个内建在这一节里出现过；每个「### 分组（N）」的 N 和表里的行数对得上。
    """
    with open(ZH_DOC, "r", encoding="utf-8-sig") as fh:
        text = fh.read()
    at = text.find(ZH_BEGIN)
    if at < 0:
        raise DocError("词典/中文词典.md 里找不到「## 四、内建函数」这一节")
    end = text.find("\n---", at)
    sec = text[at:end if end > 0 else len(text)]

    problems = []
    missing = [n for n in names
               if not re.search(r"`" + re.escape(n) + r"[(`]", sec)]
    if missing:
        problems.append("中文词典缺这些内建：" + "、".join(missing))

    head = re.search(r"## 四、内建函数（(\d+) 个）", sec)
    if not head:
        problems.append("中文词典的「## 四、内建函数（N 个）」标题格式变了，读不到 N")
    elif int(head.group(1)) != len(names):
        problems.append(f"中文词典写着 {head.group(1)} 个内建，源码里是 {len(names)} 个")

    for gm in re.finditer(r"^### (.+?)（(\d+)）$", sec, re.M):
        title, claimed = gm.group(1), int(gm.group(2))
        nxt = sec.find("\n### ", gm.end())
        body = sec[gm.end():nxt if nxt > 0 else len(sec)]
        rows = [ln for ln in body.splitlines() if ln.startswith("| `")]
        if len(rows) != claimed:
            problems.append(f"中文词典 {title}：标了 {claimed} 个，表里实际 {len(rows)} 个")
    return problems


def check_editor_lists(names):
    """编辑器里的内建名单也得跟源码对齐，不然新内建在 Studio / VSCode 里不上色。

    Studio 用的是 BUILTINS = {...} 集合，VSCode 用的是 tmLanguage 里的正则。
    两边都要求「不多不少」：少了不上色，多了会把普通变量名误染成内建。
    """
    problems = []
    want = set(names)

    with open(STUDIO, "r", encoding="utf-8-sig") as fh:
        studio = fh.read()
    at = studio.find("BUILTINS = {")
    if at < 0:
        problems.append("jolt_studio.py 里找不到 BUILTINS = {...}，没法核对高亮名单")
    else:
        depth = 0
        block = ""
        for i in range(at + len("BUILTINS = "), len(studio)):
            if studio[i] == "{":
                depth += 1
            elif studio[i] == "}":
                depth -= 1
                if depth == 0:
                    block = studio[at:i + 1]
                    break
        have = set(re.findall(r'"([a-z_]+)"', block))
        if have != want:
            if want - have:
                problems.append("Studio 高亮缺内建：" + "、".join(sorted(want - have)))
            if have - want:
                problems.append("Studio 高亮里有不存在的内建："
                                + "、".join(sorted(have - want)))

    try:
        with open(TMLANG, "r", encoding="utf-8-sig") as fh:
            lang = json.load(fh)
        pat = lang["repository"]["builtins"]["match"]
        inner = re.search(r"\\b\((.*?)\)\\b", pat).group(1)
        have = set(inner.split("|"))
    except Exception:
        problems.append("读不出 jolt.tmLanguage.json 的 builtins.match，格式可能变了")
    else:
        if have != want:
            if want - have:
                problems.append("VSCode 高亮缺内建：" + "、".join(sorted(want - have)))
            if have - want:
                problems.append("VSCode 高亮里有不存在的内建："
                                + "、".join(sorted(have - want)))
    return problems



# 动词：解析器分派的那几个，三处名单必须一致
VERBS = ["sc", "look", "shoot", "read", "put", "draw", "open", "act",
         "mount", "vec", "gen", "edit", "paint"]


def check_verbs(root=None):
    """动词名单三处对齐：Studio 高亮、扩展语法、中文词典。"""
    import os
    import re as _re
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    problems = []
    want = set(VERBS)

    studio = open(os.path.join(root, "jolt_studio.py"), encoding="utf-8-sig").read()
    at = studio.find("VERBS = {")
    end = studio.find("}", at)
    have = set(_re.findall(r'"(\w+)"', studio[at:end]))
    miss = want - have
    if miss:
        problems.append("Studio VERBS 缺动词：" + "、".join(sorted(miss)))

    tm_path = os.path.join(root, "editors", "vscode", "syntaxes", "jolt.tmLanguage.json")
    tm = open(tm_path, encoding="utf-8").read()
    m = _re.search(r"sc\|[a-z_|]+", tm)
    if not m:
        problems.append("扩展语法里找不到动词正则")
    else:
        have = set(m.group(0).split("|"))
        miss = want - have
        if miss:
            problems.append("扩展语法缺动词：" + "、".join(sorted(miss)))

    dic = open(os.path.join(root, "词典", "中文词典.md"), encoding="utf-8").read()
    a = dic.find("## 二、动词")
    b = dic.find("\n## ", a + 5)
    body = dic[a:b if b > 0 else len(dic)]
    have = set(_re.findall(r"\| `(\w+)`", body))
    miss = want - have
    if miss:
        problems.append("中文词典动词表缺：" + "、".join(sorted(miss)))
    return problems


def main(argv):
    vp = check_verbs()
    for p in vp:
        print("gen_builtins:", p)
    if vp:
        return 1

    for p in check_verbs():
        print("gen_builtins:", p)
    if check_verbs():
        return 1
    check = "--check" in argv
    try:
        block = build_locked()
        names = [n for n, _ in load_entries()]
    except DocError as ex:
        print(f"gen_builtins: {ex}", file=sys.stderr)
        return 2

    with open(DOC, "r", encoding="utf-8") as fh:
        text = fh.read()
    try:
        new = splice(text, block)
    except DocError as ex:
        print(f"gen_builtins: {ex}", file=sys.stderr)
        return 2

    stale = new != text
    if check:
        if stale:
            print("docs/reference.md 的内建函数表和源码对不上，"
                  "跑 python tools/gen_builtins.py 重新生成", file=sys.stderr)
    elif stale:
        with open(DOC, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(new)
        print("已更新 docs/reference.md 的内建函数表")
    else:
        print("docs/reference.md 的内建函数表已是最新")

    try:
        problems = check_zh_dict(names) + check_editor_lists(names)
    except DocError as ex:
        print(f"gen_builtins: {ex}", file=sys.stderr)
        return 2
    for p in problems:
        print(f"gen_builtins: {p}", file=sys.stderr)
    if problems:
        return 1
    return 1 if (check and stale) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))