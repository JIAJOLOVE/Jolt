# Jolt (.jol) 代码生成约定

本仓库是一门语言 **Jolt** 的实现，源文件后缀 `.jol`。
你写的任何 `.jol` 代码都必须遵守下列规则，否则无法编译。

## 最容易漏的一条：`-` 是必写的

`put` 和 `sc` 后面**必须**跟一个 `-`，它是语法的一部分，不是可选装饰。

```ail
put - "Hello" to screen          // 正确
put "Hello" to screen            // 错误 E0102

sc - "分析:安全" src -> string r // 正确
sc "分析:安全" src -> string r   // 错误 E0102
```

`mount_dir` 的每个参数之间也用 ` - ` 隔开：

```ail
mount_dir - tests/fixture - *.c - order -> array F
```

## 变量声明：类型前置

没有 `let x = 1`，只有类型前置声明：

```ail
string name = "Jolt"
int n = 0
float x = 3.14
bool ok = true
list[string] items = ["a", "b"]
list[int] nums = [5, 2, 9, 1]
list[float] values = []
list[file] files = []
map spot = {}
map conf = {"a": 1}
file f = F[1][1]
```

列表用字面量直接初始化，不要一条条 `+=`。

声明后不可重新赋值，只能用 `+=` 追加；要改列表里某一项，用**下标赋值**：

```ail
n += 1
items += "abc"

items[1] = "首项"        // 索引从 1 开始，越界报 E0304
```

## 控制流

```ail
if n > 0 {
    put - "有" to screen
} else {
    put - "没有" to screen
}

for i in 1..10 { }                       // 闭区间
for f in F[*][*] { }                     // 二维数组遍历
for f in F[*][*] where endswith(f.name, ".c") { }
for f, x in F[*][*], items { }           // 并行，长度必须相等

break
continue
```

**没有 `while`。**

## 减法用 `--`，不是 `-`

`-` 是参数分隔符（`put - x`），减法必须写两个横线：

```ail
int d = n -- 1          // 正确
int d = n - 1           // 错误 E0103

put - a -- b to screen  // 分隔符 - 和减法 -- 一眼分得清
```

单横线的负号仍然可以：`-5`、`put - -5 to screen`。

## 位运算

`&` `|` `^` `<<` `>>`，优先级在比较之内，所以 `x & 1 == 1` 就是 `(x & 1) == 1`。

```ail
if x & 1 == 1 { put - "奇数" to screen }
int hi = x >> 8 & 255
```

## 数值与除法

`7 / 2` = `3`（两个整数 ⇒ 整除，向零截断）；`7.0 / 2` = `3.5`（有 `float` ⇒ 真除法）。
`str(3.0)` 输出 `3.0`，整数值的 float 也保留 `.0`，不会和 `int` 混淆。

## 布尔位置的真值

`if` / `where` / `and` / `or` / `not` / `bool` 变量初始化，接受整数与字符串：
`0` 和 `""` 为假，其余为真。

```ail
if count(f.text, "TODO") { }        // 有就进
if not count(f.text, "TODO") { }    // 没有才进
```

不要写 `count(...) > 0`，直接写 `count(...)`。

## 内建函数

```
len(x)                 count(s, sub)        startswith(s, p)   endswith(s, p)
split(s, sep)          join(list, sep)      upper(s)           lower(s)
trim(s)                replace(s, a, b)     read(path)         exists(path)
num(s)                 str(x)               pad(s, n)          sort(list)
reverse(list)          slice(list, a, b)    sum(list)          avg(list)
index(list, v)         input()              input_all()        split_ws(s)
has(map, k)            keys(map)            values(map)

abs(x)                 round(x)             floor(x)           ceil(x)
sqrt(x)                min(a, b)            max(a, b)
```

`count` 返回出现次数，在布尔位置就是存在判断（没有 `contains`）。

## 输出

```ail
put - "Hello" to screen                  // 立即输出
put - lines path: "out.txt"              // 暂存，末尾自动提交
put - lines path: "out.txt" append
put - lines path: "out.txt" new
```

写入 `list[string]` 时，每个元素占一行。

## 文件句柄字段

`f.path` `f.name` `f.ext` `f.size` `f.dir` `f.text` `f.idx`

`.ext` 含点，如 `.c`。

## 没有的东西

- 没有 `while`
- 没有 `null` / `undefined`（空值用 `""` / `0` / `[]`）
- 没有 `let` 变量声明
- 没有函数、类、import
- 没有块注释 `/* */`，只有 `//`
- 字符串里 `\` 不转义，`"D:\test.c"` 就是字面路径

## 完整示例

```ail
mount_dir - tests/fixture - * - order -> array F

let
{
    int total = 0
    for f in F[*][*] {
        int n = count(f.text, "TODO")
        if not n { continue }
        total += n
        put - f.name + "    " + str(n) + " 处" to screen
    }
    put - "合计 " + str(total) + " 处" to screen
}
```
