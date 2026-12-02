# Jolt

**唤醒 Deep Sleep** —— 用结构化代码替代冗长提示词的语言。

AI 在这里只是一个原语，不是运行方式。能用代码算出来的，一律不调模型。

```
.jol 文件  =  一个程序
```

---

## 快速开始

```bash
python jolt.py examples/report.jol
```

输出：

```
报告已生成，命中 2 个文件
```

并生成 `examples/report.txt`：

```
a.c : 2 处
c.py : 1 处
```

零次 API 调用，毫秒级，结果确定可复算。

不想敲命令也行，三种零输入的方式：

- **右键任意 `.jol` → 用 Jolt 运行**（Win11 需先点「显示更多选项」）
- **VS Code 里点 ▶** 或 `Ctrl+Alt+R`
- **把 `.jol` 拖到 `jolt-run.cmd` 上**

---

## 在 VS Code 里直接跑

三条路任选，都不需要编译器、不需要构建步骤：

| 方式 | 操作 | 前置 |
|---|---|---|
| **编辑器 ▶ 按钮 / `Ctrl+Alt+R`** | 一键运行当前 `.jol` | 已装 Jolt 扩展 |
| **Code Runner**（`Ctrl+Alt+N`） | 右键 Run Code | 已装 Code Runner |
| **`Ctrl+Shift+B`** | 运行当前文件（默认构建任务） | 零安装 |

装了 Jolt 扩展后还会有：

- `.jol` 语法高亮（关键字、类型、内建函数、字符串插值、`@角色`、文件字段）
- 代码片段：`for` `forw` `forz` `forn` `if` `ife` `mount` `puts` `putf` `sc`
- `//` 行注释、括号自动闭合、`{}` 缩进

`.github/copilot-instructions.md` 里写了完整的 Jolt 语法约定，Copilot Chat 会读它。
`put` / `sc` 后面的 `-` 是必写的，漏了会报 `E0102` 并直接告诉你正确写法。

扩展是零构建的纯 JSON + JS，源码在 `editors/vscode/`。安装方式（项目自带的 `jolt.cmd` 已自动处理）：

```powershell
Copy-Item editors\vscode "$env:USERPROFILE\.vscode\extensions\jiajolove.jolt-0.1.0" -Recurse -Force
```

装完 **Reload Window** 生效。卸载就是删掉那个目录。

---

## Hello World

```ail
let
{
    put - "Hello World" to screen
}
```

---

## v0.1.0 支持范围

| 能力 | 状态 |
|---|---|
| 声明 `string` `int` `float` `bool` `file` `list[T]` `map` | ✅ |
| 下标赋值 `a[i] = v` | ✅ |
| 表达式 `+ -- * / %`、比较、`and or not`、`& \| ^ << >>`、括号、索引、字段 | ✅ |
| 内建函数 23 个 | ✅ |
| `if` / `else` | ✅ |
| `for ... in`、`where`、并行、`1..n`、`break`、`continue` | ✅ |
| `mount_dir`（` - ` 分隔、`recursive`、`order`） | ✅ |
| `put ... to screen` / `put ... path:` / `commit` | ✅ |
| 字符串插值 `{var}` | ✅ |
| `sc`（AI 调用）、`scw` | ❌ v0.2 |
| `object` / 枚举 | ❌ v0.2 |

---

## 语法速览

```ail
// 声明
int total = 0
string name = "Jolt"
list[string] lines = []

// 挂载：参数用 - 分隔
mount_dir - fixture - *.c - recursive - order -> array F

// 遍历
for f in F[*][*] where endswith(f.name, ".c") {
    int n = count(f.text, "TODO")
    if not n { continue }        // 布尔位置：0 为假，非 0 为真
    total += n
}

// 并行遍历
for f, t in F[*][*], tags { ... }

// 计数循环（闭区间）
for i in 1..10 { ... }

// 输出
put - "Hello World" to screen
put - lines path: "report.txt"
```

### 内建函数

`len` `count` `startswith` `endswith` `split` `join` `upper` `lower` `trim` `replace`
`read` `exists` `num` `str` `abs` `round` `floor` `ceil` `sqrt` `min` `max` `pad`
`sort` `reverse` `slice` `sum` `avg` `index` `input` `input_all` `split_ws`
`has` `keys` `values`

`count` 兼作存在判断 —— 布尔位置非 0 为真，所以不用写 `> 0`。

### 列表

```ail
list[int] nums = [5, 2, 9, 1]
join(sort(nums), ", ")        // 1, 2, 5, 9
join(reverse(nums), ", ")     // 1, 9, 2, 5
join(slice(nums, 2, 3), ", ") // 2, 9
str(sum(nums))                // 17
str(avg(nums))                // 4.25
str(index(nums, 9))           // 3
str(min(nums)) + " " + str(max(nums))   // 1 9
```

### 数值

```ail
int n = 7
float x = 2.0

put - str(n / 2) to screen      // 3    两个整数 = 整除，向零截断
put - str(n / x) to screen      // 3.5  有 float = 真除法
put - str(sqrt(9.0)) to screen  // 3.0
```

---

## 测试

```bash
python tests/run_tests.py
```

```
PASS t01_hello.jol
PASS t02_basics.jol
PASS t03_scan.jol
PASS t04_filter.jol
PASS t05_loops.jol
PASS t06_interp.jol

6/6 passed
```

---

## 目录

```
jolt.py              解释器（单文件，零依赖）
spec/                语言规范与测试设计
  ail-v0.06.md       规范 v1.0（文件名沿革，内容为 v1.0）
  ail-tests-v1.md    测试设计 T01–T12
tests/
  *.jol              可运行测试
  fixture/           测试夹具（a.c / b.c / c.py）
  run_tests.py       自动比对
examples/
  report.jol         端到端示例：扫描 + 统计 + 写报告
  99.jol             九九乘法表
  bubble.jol         冒泡排序（手写）
  algo\              fizzbuzz / 素数筛 / 斐波那契 / 二分查找 / 瓶子问题
```

---

## 设计约束

| # | 约束 | 表现 |
|---|---|---|
| C1 | 自造构造越少越好 | 控制流只用 `for in where if else break continue` |
| C2 | 成本静态可见 | 折叠行显示调用数 × 预估 token |
| C3 | 没有 `while` | 迭代数未知 ⇒ 成本不可估 |
| C4 | 写错编译期死 | 类型、保留字、嵌套、覆盖写 |
| C5 | 原语最小化 | 不做 `pick` / `join` / `map` / `filter` |
| C6 | 类型即契约 | `sc` 输出进 Schema 并校验 |

---

## 路线图

- **v0.1.0** ✅ 纯本地代码内核（当前）
- **v0.2.0** `sc` + `scw`：描述符、素材种类、结构化输出、批量调用
- **v0.3.0** 缓存 `.jol-cache/`、预算中止、`--plan` / `--dry`
- **v0.4.0** 编辑器支持：折叠行、diff 预览

---

## 不做什么

函数 / 宏 / 类、`while`、null / 泛型、网络 / 时间 / 随机 / 正则、并行执行、模块 / import、块注释。

刻意排除，不是遗漏。

---

## 许可

MIT
