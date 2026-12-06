"""写给模型看的技能文档：让它产出 **Jolt**，而不是 JS。

为什么单独成文：这段文字是**可以被优化的对象**（SkillOpt 那种文本空间优化，
以及我们自己的评分循环）。改它不该动界面代码，也不该藏在 `ai_write` 里。

历史上它已经错过一次：第一版提示词里有句语病（"if/for/while 都不要 while"），
也没提注释必须用 `//`，结果模型交上来的是一整份 JavaScript
（`let points = []`、`.push()`、`for (let i = ...)`）。这才有了 `tools/skill_eval.py`。
"""

# 技能正文。改这里就等于改模型的「行为权重」。
BODY = """用 Jolt 语言写代码实现下面的需求，只输出代码本身，不要解释、不要代码围栏。
每段关键逻辑前面写一行注释，注释必须用 // 开头——Jolt 只有 // 这一种注释，没有 #，也没有 /* */。
语法：声明 int/string/bool/list[T] 名 = 值；减法必须写 --（单横线是参数分隔符）；没有 while，循环只有 for（for i in 1..n 是闭区间）和 if；索引从 1 开始。
列表用 += 追加，没有 push；列表元素只能是同一类型。
内建函数（只能从这里挑）：{builtins}。
AI 调用 sc - "描述" 素材 -> 类型 变量；输出 put - 值 to screen。
需求：{need}"""


def write_prompt(need, names):
    """拼出完整提示词。

    names 是可用内建名（由调用方传，避免这里再维护一份会走散的清单）。
    """
    return BODY.format(builtins=" ".join(sorted(names)), need=need)


# 示例臂：小模型对「一个完整例子」的敏感度往往大于对十行规则。
# tools/skill_eval.py --live --example 用的就是这份。
EXAMPLE = """
示例（照着这个风格写）：
需求：把列表 [3,1,2] 排序后用逗号连接输出
代码：
// 排序后连接输出
list[int] xs = [3, 1, 2]
put - join(sort(xs), ",") to screen"""


def write_prompt_example(need, names):
    """在规则后面附一个可运行的例子（few-shot 臂）"""
    return BODY.format(builtins=" ".join(sorted(names)), need=need) + "\n" + EXAMPLE


# 第三臂：例子 + 常用内建的参数个数。实测里 pad/count 的失败都是「参数个数用错」，
# 不是语法错，所以光给名字不够，得给签名。
SIGNATURES = """
常用签名（参数个数别弄错）：pad(s, n)、count(s, sub)、join(xs, sep)、split(s, sep)、split_ws(s)、replace(s, a, b)、slice(xs, a, b)、index(xs, v)、has(m, k)、min(xs) 或 min(a, b)"""


def write_prompt_signatures(need, names):
    """例子 + 常用内建签名（第三臂）"""
    return (BODY.format(builtins=" ".join(sorted(names)), need=need)
            + "\n" + EXAMPLE + "\n" + SIGNATURES)
