# 《.ail》测试包 v3

> 对应规范 v1.0。` - ` 只用于 `mount_dir`；`sc` 与 `put` 保持原形；`count` 兼作存在判断。

---

## 测试夹具

```
D:\t\a.c     132 字节   含 2 处 TODO
D:\t\b.c      64 字节   含 0 处 TODO
D:\t\c.py     48 字节   含 1 处 TODO
```

`F[1][1]=a.c`　`F[1][2]=b.c`　`F[1][3]=c.py`（字母序）

---

## T01 最小程序

**题**：不调模型，输出一行。

```ail
let
{
    put -- "Hello World" to screen
}
```
```
Hello World
```

---

## T02 类型、表达式、内建函数

```ail
let
{
    int a = 17
    int b = 5
    put -- str(a / b) + " " + str(a % b) to screen

    string s = "  Hello TODO TODO  "
    string t = trim(s)

    put -- t + " | " + str(len(t)) to screen
    put -- str(count(t, "TODO")) to screen
    put -- replace(t, "TODO", "DONE") to screen
    put -- upper("abc") + lower("DEF") to screen

    list[string] parts = split("a,b,c", ",")
    put -- str(len(parts)) + " -> " + join(parts, "|") to screen

    bool ok = count(t, "TODO") and not endswith(t, "X")
    put -- str(ok) to screen

    put -- str(num("42") + num("8")) to screen
    put -- str(exists("D:\t\a.c")) to screen
}
```
```
3 2
Hello TODO TODO | 15
2
Hello DONE DONE
ABCdef
3 -> a|b|c
true
50
true
```

`bool ok = count(...)` 直接成立——布尔位置收整数，非零为真。

---

## T03 遍历、统计、continue

```ail
mount_dir -- D:\t\ -- * -- recursive -- order -> array F

let
{
    int total = 0
    for f in F[*][*] {
        int n = count(f.text, "TODO")
        if not n { continue }
        total += n
        put -- f.name + "    " + str(n) + " 处" to screen
    }
    put -- "合计 " + str(total) + " 处" to screen
}
```
```
a.c    2 处
c.py    1 处
合计 3 处
```
`if not n` —— 不写 `== 0`。**0 次调用**。

---

## T04 过滤与并行遍历

```ail
mount_dir -- D:\t\ -- * -- order -> array F
list[string] tags = split("甲,乙,丙", ",")

let
{
    for f in F[*][*] where startswith(f.name, "a") {
        put -- "过滤：" + f.name to screen
    }

    for f, t in F[*][*], tags {
        put -- t + " → " + f.name + "  (" + f.ext + ")" to screen
    }
}
```
```
过滤：a.c
甲 → a.c  (.c)
乙 → b.c  (.c)
丙 → c.py  (.py)
```

---

## T05 计数循环、break、else

```ail
let
{
    for i in 1..10 {
        if i % 2 == 0 { continue }
        if i > 7 { break }
        put -- str(i) to screen
    }

    for i in 1..3 {
        if i == 2 {
            put -- "二" to screen
        } else {
            put -- "第 " + str(i) + " 个" to screen
        }
    }
}
```
```
1
3
5
7
第 1 个
二
第 3 个
```

---

## T06 单次 AI 调用 + 裸写 scw

```ail
let
{
    string src = read("D:\t\a.c")

    sc -- "分析:安全" src code in C -> string report

    put -- scw to screen
}
```
```
第 2 行 malloc 未检查返回值，可能空指针解引用。
```
**1 次调用**。

---

## T07 批量调用 + scw 进 for 头

```ail
mount_dir -- D:\t\ -- *.c -- order -> array F

let
{
    sc -- "摘要:一句话" F[*][*] code in C @coder -> list[string] lines

    for f, l in F[*][*], scw {
        put -- f.name + "：" + l to screen
    }
}
```
```
a.c：简易字符串拷贝示例，缺少错误处理。
b.c：一组字符串工具函数，无全局状态。
```
两个文件 **1 次调用**。

---

## T08 混合全流程

```ail
budget 60k
mount_dir -- D:\t\ -- *.c -- recursive -- order -> array F

let
{
    list[file] big = []
    for f in F[*][*] {
        if f.size > 100 { big += f }
    }

    sc -- "分析:安全" big code in C @coder -> list[string] notes

    list[string] lines = []
    for f, n in big, notes {
        lines += f.name + "：" + n
    }
    put -- lines path: "D:\t\report.txt"
}
```

`big` 只有 `a.c`，`b.c` 被代码挡掉，**不花钱**。**1 次调用**。

`report.txt`：
```
a.c：第 2 行 malloc 未检查返回值，可能空指针解引用。
```

---

## T09 结构化输出：object + 枚举

```ail
mount_dir -- D:\t\ -- *.c -- order -> array F

let
{
    sc -- "评估:风险" F[*][*] code in C @coder ->
        list[object{ file: string, risk: "high"|"medium"|"low", why: string }] verdict

    for v in scw {
        put -- v.file + "  " + v.risk + "  " + v.why to screen
    }
}
```
```
a.c  high  未检查 malloc 返回值
b.c  low   无外部输入，无内存分配
```

---

## T10 scw 的作用域

```ail
let
{
    sc -- "分析" a code in C -> string r1
    sc -- "摘要" b wenben in TXT -> string r2

    put -- scw to screen
}
```
```
E0451  第 5 行：当前层有 2 个生成物，请写 scw(r1) 或 scw(r2)
```

嵌套则两边都好使：

```ail
let
{
    sc -- "分析" a code in C -> string r1

    if len(r1) > 0 {
        put -- scw to screen          // if 块 0 个 ⇒ 向外找到 r1
    }

    for f in F[*][*] {
        sc -- "改写" f -> string r2
        put -- scw to screen          // for 块 1 个 ⇒ 指 r2
        put -- scw(r1) to screen      // 指定外层
    }
}
```

---

## T11 边角开关

```ail
mount_dir -- D:\t\ -- * -- order -- max 64k -- encoding auto -> array F

let
{
    sc -- "分析:安全" F[*][*] code in C @coder seq retry 2 -> list[string] notes

    put -- notes path: "D:\t\out.txt" new
    put -- "--- 完 ---" path: "D:\t\out.txt" append
}
```

`max 64k` 截断、`encoding auto` 识别编码、`seq` 放弃批量（3 次调用）、`retry 2` 重试、`new` 已存在报 `E0710`、`append` 追加。

**3 次调用**。

---

## T12 错误用例

| 代码 | 报错 |
|---|---|
| `string code = "x"` | `E0520` 保留字 |
| `mount_dir - D:\t\ - * order -> array F` | `E0630` 缺分隔符 |
| `sc "分析" f wenben in TXT -> string r`（f 是 .c） | `E0623` 种类冲突 |
| `sc "分析" s code -> string r`（s 是字符串） | `E0625` 缺格式 |
| `for f in F[*][*] { put "x" path: "D:\out.txt" }` | `E0423` 覆盖写 |
| `for f, t in F[*][*], two`（3 vs 2） | `E0422` 长度不等 |
| `for i in 1..len(F)` | `E0425` 区间界是表达式 |
| 三层 `for` | `E0430` 嵌套超 2 层 |
| `sc "请你仔细分析这段代码的安全性" a -> string r` | `W0651` 像指令 |
| `sc "统计 TODO 数量" a -> string r` | `W0650` 像代码任务 |
| `sc "假装存在:xx" a -> string r` | `E0441` 标签未登记 |

---

## 覆盖对照

| 定义 | 覆盖 |
|---|---|
| `let {}`、`budget`、声明、`+=` | T01 T02 T03 T08 |
| string/int/bool/file/list/object/枚举 | T02 T03 T08 T09 |
| 表达式、优先级、括号 | T02 T05 |
| 布尔位置真值 | T02 T03 |
| `len count startswith endswith split join upper lower trim replace read exists num str` | T02 T04 T06 |
| mount_dir + recursive/order/max/encoding | T03 T04 T11 |
| 句柄 7 字段 | T03 T04 |
| for / where / 并行 / 1..n / break / continue / if / else | T03 T04 T05 |
| sc 单次 / 批量 / 描述符 / 种类 / 格式 / 角色 / seq / retry | T06 T07 T08 T09 T11 |
| scw 裸写 / for 头 / 指定名字 | T06 T07 T09 T10 |
| put 屏幕 / 文件 / append / new / commit | T01–T11 |
| 编译期错误 11 种 | T10 T12 |

**AI 调用 7 次，其余零 token。**
