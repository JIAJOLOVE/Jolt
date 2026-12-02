# 《.ail 语言规范 v1.4》——语法层闭合

> 唯一有效规范。v0.01 ~ v1.3 全部作废。
> **v1.4 修订**：减法运算符改为 `--`，单横线 `-` 只作参数分隔符（像 `=` 与 `==` 那样分工）。
> **v1.3 修订**：允许变量重新赋值；补齐列表函数 `sort` `reverse` `slice` `sum` `avg` `index`，`min` / `max` 支持列表。
> **v1.2 修订**：新增 `float` 类型；除法按操作数类型区分（int/int 整除，含 float 真除法）；新增 `abs` `round` `floor` `ceil` `sqrt` `min` `max` `pad`。
> （文件名沿革：本文件自 v0.06 起原地更新，现内容为 v1.4。）

---

## 0. 本版改动

| 项 | 改前 | 改后 |
|---|---|---|
| `mount_dir` 参数分隔 | 空格 | 一律 ` - ` |
| `sc` / `put` 参数分隔 | `sc - x` / `put - x` | 保持 ` - `，缺失即报错 |
| 存在判断 | `contains(s, x)` 或 `count(...) > 0` | `count(...)` 直接当布尔用，`contains` 删除 |
| 布尔位置 | 只收 bool | 收 int / string，`0` / `""` 为假 |
| `--plan` 精度 | — | 粗估，标注 ±30% |
| `sc` 绑定形式 | — | 维持 `-> 类型 变量`，不并入赋值式 |
| 种类标记 | — | 维持 6 个独立保留字，不改 `:code` |

---

## 1. 设计哲学

### 1.1 铁律零：代码优先

> **能用代码算出来的，禁止调模型。**

`sc` 只接受两类任务：**生成**（文章、文案、图片提示词）与**语义判断**（代码质量、文本分类）。

判断标准一句：**你能不能写出一条确定性规则？能，就用代码。**

### 1.2 三位置分工

| 位置 | 放什么 | 谁写 |
|---|---|---|
| **描述符** | 任务标签 + 参数（**怎么做**） | 用户，几个字 |
| **素材** | 被处理的内容（**做什么**）+ 种类 + 格式 | 代码，自动带入 |
| **模板** | 完整指令、角色、格式约束 | 引擎，用户不碰 |

### 1.3 约束

| # | 约束 |
|---|---|
| C1 | 自造构造越少越好，表达式用通用语法 |
| C2 | 成本静态可见 |
| C3 | 没有 `while` |
| C4 | 类型、角色、种类、嵌套、覆盖写，编译期报错 |
| C5 | **人类简便优先**：以好用、跑得快为准，不为极简牺牲体验。加函数优于加语法，但该加的类型（如 map）照加 |
| C6 | 类型即契约 |

---

## 2. 程序模型

一个 `.ail` 文件 = 一个程序，自上而下执行一次。没有函数、没有 import、没有类。

```ail
let
{
    put - "Hello World" to screen
}
```

`let { ... }` 是可选程序块，纯分组。

---

## 3. 类型

```
T := string | int | float | bool | file
   | list[T]
   | map
   | object{ field: T, ... }
   | "字面量一" | "字面量二" | ...     // 枚举
```

**数值有两种**：`int` 只有整数，`float` 带小数。混合运算自动升为 `float`，`float c = 3` 合法（自动转 `3.0`）。

**`map` 是键值表**：键只能是 `string` 或 `int`，值任意。字面量 `{}` / `{"a": 1}`，读写用 `m[k]`，查存在用 `has(m, k)`。这是唯一的 O(1) 查表手段——没有它，按值查找只能线性扫描。

没有 null、泛型、自定义类型。空值用 `""` / `0` / `[]` / `{}`。
`array F` 是 `list[file]` 的糖，二维、1 起始。

**枚举值是字符串的子类型**，可直接拼接、比较、`put`：

```ail
string s = "风险：" + v.risk
```

---

## 4. 声明与表达式

```ail
string src = read("D:\t\a.c")
int total = 0
list[file] picked = []
file f = F[1][1]

total += 1
picked += f
```

- 命名 `[a-z][a-z0-9_]*`，不可用保留字
- **可重新赋值**：`x = 值`，类型必须与声明一致（`float x` 接受 int，自动转浮点）
- `+=`：整数自增 / 字符串拼接 / 列表追加
- **下标赋值**：`a[1] = 值`，1 起始，越界报 `E0304`
- 禁止重名
- 作用域：顶层 = 全文件；`for` / `if` / `let{}` 体内 = 该块

表达式：`+ -- * / %`、`== != > < >= <=`、`and or not`、`& | ^ << >>`、括号、`xs[1]`、`f.name`、`"a" + b`。

**位运算的优先级在比较之内**：`x & y != 0` 读作 `(x & y) != 0`，不是 C 那种 `x & (y != 0)`。顺序（由松到紧）：`or` → `and` → `not` → 比较 → `|` → `^` → `&` → `<< >>` → `+ --` → `* / %`。

**减法用 `--`，不是 `-`**：`n -- 1`、`a[j + 1] -- 1`。单横线 `-` 是参数分隔符，出现在表达式里直接报 `E0103`。这样 `put - a -- b to screen` 里谁是谁一目了然——就像 `=` 和 `==`，单双各司其职。

**除法规则**：两个整数相除是整除，向零截断（`7 / 2` = `3`，`-7 / 2` = `-3`）；只要有一个是 `float`，就是真除法（`7.0 / 2` = `3.5`）。这一条不看结果是否整除，只看操作数类型。

### 4.1 布尔位置的真值规则

`if` / `where` / `break` / `and` / `or` / `not` / `bool` 变量初始化，这些**布尔位置**接受 int 与 string：

| 值 | 真假 |
|---|---|
| `0` | 假 |
| 非 0 整数 | 真 |
| `""` | 假 |
| 非空字符串 | 真 |
| `true` / `false` | 原值 |

所以存在性判断不用再套 `> 0`：

```ail
if count(f.text, "TODO") { ... }        // 有就进，没有就跳过
if not count(f.text, "TODO") { ... }    // 没有才进
```

> 注意：真值只存在于布尔位置。`int a = count(...)` 拿到的是整数，`a + 1` 照常是算术。

### 4.2 保留字

**语句**：`let` `sc` `look` `shoot` `act` `read` `put` `to` `screen` `if` `else` `for` `in` `where` `break` `continue` `mount_dir` `budget` `commit` `include` `macro`

**视觉源 / 动作**：`screen` `window` `point` `click` `type` `key` `wait` `image`

**子句**：`path` `append` `new` `seq` `retry` `recursive` `order` `max` `encoding` `auto`

**逻辑/字面**：`and` `or` `not` `true` `false`

**类型**：`string` `int` `bool` `file` `list` `object`

**素材种类**：`wenben` `code` `data` `image` `office` `bin`

**生成物**：`scw`

---

## 5. 内建函数

| 函数 | 返回 |
|---|---|
| `len(x)` | int |
| `count(s, sub)` | int（出现次数；为 0 即不存在） |
| `startswith(s, p)` / `endswith(s, p)` | bool |
| `split(s, sep)` | list[string] |
| `join(list, sep)` | string |
| `upper(s)` `lower(s)` `trim(s)` | string |
| `replace(s, a, b)` | string |
| `read(path)` | string |

| `exists(path)` | bool |
| `input()` | string，读一行标准输入，EOF 返回 `""` |
| `input_all()` | string，读完全部标准输入 |
| `split_ws(s)` | list[string]，按任意空白切分，丢弃空串 |
| `abs(x)` | int 或 float |
| `round(x)` | int（四舍五入，远离零） |
| `floor(x)` / `ceil(x)` | int |
| `sqrt(x)` | float（负数报 `E0310`） |
| `min(a, b)` / `max(a, b)` | 数字 |
| `pad(s, n)` | string，右侧补空格到 n 宽 |
| `num(s)` | int 或 float，有小数点则解析为 float，失败为 0 |
| `str(x)` | string |
| `sort(list)` | list，升序新列表，原列表不变 |
| `reverse(list)` | list，倒序新列表 |
| `slice(list, a, b)` | list，取第 a..b 项（闭区间，1 起始，自动夹紧边界） |
| `sum(list)` | int 或 float |
| `avg(list)` | float，空列表为 0.0 |
| `index(list, v)` | int，第一次出现的位置，没有返回 0 |
| `has(map, k)` | bool，键是否存在 |
| `keys(map)` | list，全部键（插入序） |
| `values(map)` | list，全部值（插入序） |
| `min(list)` / `max(list)` | 列表形式取极值，两参数形式比较 |

`contains` 已删除——`count` 在布尔位置就是存在判断，一个函数干两件事。

没有网络、时间、随机、正则。

---

## 6. 挂载

```
mount_dir - <路径> - <glob> - [recursive] - [order] - [max N] - [encoding X] -> array F
```

```ail
mount_dir - D:\t\ - * - recursive - order - max 64k - encoding auto -> array F
```

第一维 = 目录（名序），第二维 = 文件（名序），1 起始。
文件句柄字段：`.path` `.name` `.ext` `.dir` `.size` `.text` `.idx`（`.ext` 含点，如 `.c`）

**只有 `mount_dir` 用这套分隔符。** 它有路径、glob 加四个可选项，全部可选、全部靠空格排在一起，不加分隔符只能靠猜——`order max 64k encoding auto` 连写时，解析器分不清 `order` 是目录名还是旗标。

`sc` 和 `put` 不用，因为它们的边界本来清楚：`sc` 第一个参数是引号包住的描述符，`put` 的目的地自带 `path:` / `to screen` 标签。再加横线只是噪音。

默认不递归；编码自动识别 UTF-8 / GBK 并统一转 UTF-8；单文件超上限截断；二进制也挂载但 `f.text` 为空。

**参数可省略，省略就跳过，不留空位**：

```ail
mount_dir - D:\t\ - * -> array F
mount_dir - D:\t\ - *.c - order -> array F
```

---

## 7. 输出

```
put - <值> path: <目标> [append | new]
put - <值> to screen
```

```ail
put - "Hello World" to screen
put - docs path: "D:\out\a.txt"
put - docs path: f append
put - docs path: f new
commit
```

**两种目的地形状不同，是因为时机不同**：`to screen` 立即输出、不进事务；`path:` 暂存、等 `commit` 落盘。`put` 的字面含义是「放」，一个动词两个去处。

**写入 `list[string]` 时，每个元素占一行。** 这是多行文本的唯一写法——`\` 不转义，字符串里放不进换行符。

```ail
list[string] lines = []
lines += "第一行"
lines += "第二行"
put - lines path: "D:\t\report.txt"
```

文件末尾隐式 `commit`。

---

## 8. 控制流

```ail
for f in F[*][*] where startswith(f.name, "a") { ... }
for f, d in F[*][*], docs { ... }
for i in 1..3 { ... }
for i in 1..n { ... }

for f in F[*][*] {
    if not count(f.text, "TODO") { continue }
    if f.idx > 50 { break }
}
```

**控制结构不参与 ` - ` 分隔规则**：`for` 有 `in`、`where`，`if` 有 `{}`，它们本来就有明确的分界符。` - ` 用于 `put` / `sc` / `mount_dir`。

`..` 闭区间，界只能是字面量或整型变量，上界 ≤ 10000。嵌套上限 2 层。没有 `while`。

---

## 9. `sc`

### 9.0 五个动词，三种成本

| 动词 | 做什么 | 花多少 token | 谁执行 |
|---|---|---|---|
| `read` | 取文本文件 | **0** | 宿主读盘 |
| `shoot` | 取图像（屏幕 / 窗口 / 图片） | **0** | 宿主截图 |
| `sc` | 理解文本素材 | 文本 token | 模型 |
| `look` | 理解图像 | 图像 token | 视觉模型 |
| `put` | 写出（屏幕 / 文件） | **0** | 宿主 |

**取永远免费，看永远计费。** 这条边界决定了四个动词不能合并：

- `read("a.c")` 只是把字节读进内存，模型还没看见 → 0 token，成本记在后面那句 `sc`
- `shoot - screen -> image shot` 只是截一张图 → 0 token
- `look - shot -> ...` 才把图编码成视觉 token 发出去

硬边界，交叉即编译错误：`read("a.png")` ⇒ 图片请用 `shoot`；`look - "a.c"` ⇒ 文本请用 `read`。

### 9.0.1 `shoot` 与 `look`

```
shoot - <视觉源> -> image <变量>
look  - <视觉源或 image 变量> -> <类型> <变量>
```

视觉源是封闭集合：

| 写法 | 含义 |
|---|---|
| `screen` | 当前主屏 |
| `window "标题"` | 按标题找窗口 |
| `"图片路径"` | 本地图片文件 |

```ail
shoot - screen -> image before
shoot - screen -> image after
look - before + after -> string diff      // 两张图一次调用

look - window "Login" -> object{account: point, password: point, submit: point} ui
look - "scan.png" -> string ocr_text
look - "chart.png" -> object{values: list[float], unit: string} chart
```

`look` 遵守「类型即契约」：输出按 schema 校验，不符重试一次。
`point` 是 `object{x: int, y: int}` 的语法糖。

### 9.0.2 `act`：宿主执行，不是 AI

```ail
act - click 320, 180
act - click ui.submit
act - type "admin"
act - key "enter"
act - wait 500
```

`act` 和 `put` 同级：**确定性宿主原语，0 token，不调模型**。

行动链里 AI 只占两头：

| 段 | 谁做 |
|---|---|
| 感知：屏幕上有什么、在哪 | `look` |
| 决策：要不要点、点哪个 | 代码（`if` / `for`） |
| 执行：点下去、打字 | `act` |
| 校验：点完对不对 | `look` |

**AI 不操作电脑，AI 只看屏幕。**

### 9.0.3 头文件与宏：能力从库长出来

核心语言保持极小，高级能力用头文件提供——就像 STL，排序能手写，但没人手写。

```
include "std/gui"
```

`macro` 是**语句级展开**：无返回值、无调用栈、无递归。适合「一串动作压成一个名字」。

```ail
// std/gui.jolh
macro login(account: string, password: string) {
    look - window "Login" -> object{account: point, password: point, submit: point} ui
    act - click ui.account
    act - type account
    act - click ui.password
    act - type password
    act - click ui.submit
}
```

```ail
include "std/gui"

login("admin", "123456")
look - screen -> string result
put - result to screen
```

**为什么是 macro 不是 function**：`login()` 只按顺序做五件事，没有返回值。macro 不会引入作用域、参数推断、栈溢出这些 AI 容易写错的东西；需要「算出值」的用内建函数。

标准头文件随工具链发布，纯文本，用户可改可加：

| 头文件 | 提供 |
|---|---|
| `std/gui.jolh` | `login` `click_text` `fill_field` `wait_window` |
| `std/screen.jolh` | `find_button` `find_field` `read_table` |
| `std/text.jolh` | `print_label` `print_lines` `print_block` |
| `std/file.jolh` | `backup` `group_by_ext` |

**查找规则**（按顺序，找到即用）：脚本目录 → `lib/` → 工具目录。名字可省略 `.jolh` 后缀。

**展开语义**：宏调用在原地展开为一个块，参数先按声明类型绑定成该块内的变量，然后是宏体。所以参数不会泄漏到外层，也无法被宏体重新赋值成别的类型。

### 9.0.4 命名规则

**五条硬规则**：

1. **英文优先**，够短就用全称：`image` `window` `screen` `point` `chart`
2. **每行都出现的动词**用缩写：`sc` `put` `act` `look` `read` `shoot`
3. **拼音只在英文会撞车时用**：`wenben` 而不是 `text`——因为 `text` 和格式后缀 `TXT` 视觉上几乎一样，读代码时一眼分不清哪个是种类、哪个是格式
4. **种类标记与格式后缀必须明显不同**：`wenben` vs `TXT` ✓、`office` vs `DOCX` ✓、`image` vs `PNG` ✓；反例 `text` vs `TXT` ✗、`doc` vs `DOCX` ✗ 一律改掉
5. **变量名一律 `[a-z][a-z0-9_]*`**，不许中文——示例里也必须写 ASCII

### 9.1 语法

```
sc - <描述符> [素材] [种类] [in 格式] [@角色] [seq] [retry N] -> <类型> <变量>
```

**`sc` 用 ` - ` 分隔**：`sc - "描述符" 素材 种类 in 格式`。描述符由引号界定，后面的素材、种类、格式靠保留字（`in`、`@`、`seq`、`retry`）和位置识别。

```ail
sc - "分析:安全" src code in C -> string report
sc - "分析:安全" src code in C @coder -> string report
sc - "摘要:一句话" F[*][*] code in C @coder -> list[string] lines
sc - "写一篇新能源文章" -> string article
```

可选参数按顺序出现，省略就跳过，不留空位。

### 9.2 描述符

```
描述符 := 标签 [ ":" 参数 [ "," 参数 ]* ]
```

标签一个词（`分析` `翻译` `配图` `改写` `摘要`），参数逗号分隔短值，整串 ≤ 20 字符。

**不是句子**，不含「请」「帮我」「下面这段」。见这类词或超长报 `W0651`；见「查找」「统计」「替换」「排序」报 `W0650`。标签未登记报 `E0441`。

### 9.3 素材种类（6 种，封闭表）

| 标记 | 含义 | 自动识别扩展名 | 送入模型前 |
|---|---|---|---|
| `wenben` | 自然语言文本 | `.txt` `.md` `.rst` `.log` | 原样 |
| `code` | 源代码 | `.c` `.h` `.cpp` `.py` `.js` `.ts` `.java` `.go` `.rs` `.php` `.sh` `.sql` `.html` `.css` `.lua` | 加代码围栏 + 语言标注 |
| `data` | 结构化数据 | `.json` `.yaml` `.yml` `.toml` `.xml` `.ini` `.csv` `.tsv` | 压缩空白 |
| `image` | 图片 | `.png` `.jpg` `.jpeg` `.webp` `.gif` `.bmp` | 视觉输入 |
| `office` | 排版文档 | `.pdf` `.docx` `.pptx` `.xlsx` | 抽纯文本 |
| `bin` | 二进制 / 未知 | 其他 | 不可作素材，报错 |

### 9.4 格式后缀（全大写）

| 种类 | 可用格式 |
|---|---|
| `wenben` | `TXT` `MD` `RST` `HTML` `LOG` |
| `code` | `C` `CPP` `CS` `JAVA` `PY` `JS` `TS` `GO` `RS` `PHP` `SH` `SQL` `HTML` `CSS` `LUA` |
| `data` | `JSON` `YAML` `TOML` `XML` `CSV` `TSV` `INI` |
| `image` | `PNG` `JPG` `WEBP` `GIF` `BMP` |
| `office` | `PDF` `DOCX` `PPTX` `XLSX` |

格式全大写、变量名全小写，词法上永不相撞。

### 9.5 种类与格式的判定

| 情况 | 行为 |
|---|---|
| 文件句柄，种类省略 | 按扩展名判定 |
| 字符串变量，种类省略 | 默认 `wenben` |
| 种类与扩展名冲突 | `E0623` |
| 格式省略但可推出 | 自动补全 |
| 字符串素材 + `code` + 无格式 | `E0625` |
| 格式不在该种类表内 | `E0624` |
| 种类是 `bin` | `E0621` |

### 9.6 批量

素材是列表 + 目标是 `list[...]` ⇒ 单次调用；列表 + 标量 ⇒ `E0421`。
响应校验结构、长度、顺序（对象含 `path` 时逐项核对）。

### 9.7 `sc` 无状态

每次调用模型看不到上一次迭代。传状态必须显式写成变量再串进素材。

### 9.8 `scw`：生成物访问器

从当前块向外，找到**第一个含有生成物的层**，按该层数量决定写法：

| 该层生成物数 | 写法 |
|---|---|
| 0 | `E0450` |
| 1 | 裸写 `scw`；`scw(名字)` 也合法 |
| ≥2 | 必须 `scw(名字)`；裸写报 `E0451` |

子块不参与外层计数，但外层生成物在子块里可用 `scw(名字)` 访问。`scw(名字)` 里的名字必须是某条 `sc` 绑定的变量，否则 `E0452`。

`scw` 不只是省字：它是**溯源标记**，工具据此标出「这个值是模型产出的」，做成本归因与 diff 高亮。

```ail
let
{
    sc - "分析:安全" a code in C -> string r1

    if len(r1) > 0 {
        put - scw to screen          // if 块 0 个 ⇒ 向外找到 r1
    }

    for f in F[*][*] {
        sc - "改写" f -> string r2
        put - scw to screen          // for 块 1 个 ⇒ 内层优先，指 r2
        put - scw(r1) to screen      // 指定外层
    }
}
```

---

## 10. 字面量

| 形式 | 用途 | 规则 |
|---|---|---|
| `"..."` | 普通字符串、路径、描述符 | 单行；`{变量}` 插值；**`\` 不转义** |
| `"""..."""` | 长素材文本 | 跨行；原样透传 |

- 反斜杠不转义，`"D:\test.c"` 就是真路径
- 单行字符串因此不能含双引号
- 注释 `//` 到行尾
- 数字：`42` 是 `int`，`3.14` 是 `float`。小数点后必须跟数字，所以 `1..10` 仍然是区间，不会被误读成浮点
- 列表：`[1, 2, 3]`、`["a", "b"]`、`[]`。元素类型由声明决定
- 表：`{}`、`{"a": 1}`、`{1: "x"}`。键只能是 string 或 int

---

## 11. 执行与事务

| 语句 | 时序 |
|---|---|
| `mount_dir` / `read` / 计算 | 立即，0 token |
| `sc` | 立即，花钱，失败即中止 |
| `put ... to screen` | 立即输出 |
| `put ... path:` | 暂存 |
| `commit` | 落盘，全有或全无 |

| 命令 | 调 API | 写盘 | 产出 |
|---|---|---|---|
| `run --plan` | 否 | 否 | 调用数、预估 token（±30%） |
| `run --dry` | 是 | 否 | 真实返回 + diff |
| `run` | 是 | 是 | 全部执行 |

---

## 12. 缓存与预算

缓存键 = `hash(描述符 + 模板版本 + 素材 + 种类 + 格式 + 角色 + 参数 + 类型)`，存 `.ail-cache/`，命中 0 token。
`budget 80k` 写在顶部，超了在调用之前中止。

---

## 13. Token 账

描述符不缩短请求长度。它省的是四笔：用户输入、模板前缀缓存、类型即 Schema、代码优先与结果缓存。

---

## 14. 错误码

| 码 | 含义 |
|---|---|
| `E0103` | 表达式里用了单横线做减法（应写 `--`） |
| `E0130` | 字符串未闭合 |
| `E0412` | `@` 角色未登记 |
| `E0421` | 列表素材 + 标量目标 |
| `E0422` | 并行集合长度不等 |
| `E0423` | 循环内 `put` 路径不含迭代变量 |
| `E0425` | 区间界是表达式 |
| `E0426` | 区间上界超限 |
| `E0430` | 嵌套超 2 层 |
| `E0441` | 描述符标签未登记 |
| `E0450` | 当前没有生成物 |
| `E0451` | 当前层有多个生成物，必须 `scw(名字)` |
| `E0452` | `scw(名字)` 指向的不是生成物 |
| `E0510` | 变量重名 |
| `E0520` | 变量名是保留字 |
| `E0601` | 结构校验失败 |
| `E0610` | 返回长度与素材数不符 |
| `E0611` | 返回顺序与素材顺序不符 |
| `E0621` | `bin` 不可作素材 |
| `E0622` | 空列表当素材 |
| `E0623` | 种类与扩展名冲突 |
| `E0624` | 格式不在该种类表内 |
| `E0625` | 字符串素材缺格式 |
| `E0630` | `mount_dir` 参数缺分隔符 ` - ` |
| `E0710` | `new` 模式但文件已存在 |
| `E0720` | `put` 没有目的地 |
| `E0801` | 超出预算 |
| `W0650` | 描述符疑似代码任务 |
| `W0651` | 描述符疑似自然语言指令 |

---

## 15. 示例

### 15.1 Hello World

```ail
let
{
    put - "Hello World" to screen
}
```

### 15.2 纯代码：统计 TODO

```ail
mount_dir - D:\t\ - * - recursive - order -> array F

let
{
    int total = 0
    for f in F[*][*] {
        if not count(f.text, "TODO") { continue }
        total += count(f.text, "TODO")
        put - f.name + "    " + str(count(f.text, "TODO")) + " 处" to screen
    }
    put - "合计 " + str(total) + " 处" to screen
}
```

### 15.3 混合：代码筛选，AI 判断

```ail
mount_dir - D:\t\ - *.c - order -> array F

let
{
    list[file] picked = []
    for f in F[*][*] {
        if f.size > 100 { picked += f }
    }

    sc - "分析:安全" picked code in C @coder -> list[string] notes

    for f, n in picked, notes {
        put - f.name + "：" + n to screen
    }
}
```

### 15.4 生成：配图提示词

```ail
string theme = "新能源城市夜景"
sc - "配图:midjourney,冷色调" theme wenben in TXT -> string image_prompt
put - image_prompt path: "D:\out\prompt.txt"
```

---

## 16. 已定决议

| 议题 | 决定 | 理由 |
|---|---|---|
| `--plan` 预估精度 | **粗估**，标注 ±30% | 不调 API 就取不到真实 token 数，为精确性引入本地 tokenizer 不值得；调用次数才是决策依据 |
| `sc` 绑定形式 | **维持 `-> 类型 变量`** | 与 `string r = ...` 并列，但 `sc` 是语句不是表达式；大段提示词塞进表达式更难读 |
| 种类标记 | **维持 6 个独立保留字** | `:code` 永不撞名，但读起来别扭；`code`/`data` 换名成本很低 |

语法层到此闭合。

---

## 17. 明确不做

写规范最难的不是「加什么」，是「不加什么」。以下是**刻意排除**的，不是遗漏：

| 不做 | 理由 |
|---|---|
| 函数 / 宏 / 类 | 抽象成本对模型远高于对人；复用靠数据驱动。将来若加，形态只能是 macro 纯文本展开 |
| `while` | 迭代数未知 ⇒ 成本不可估，且模型不维护循环不变量 |
| null / 泛型 | 空值用 `""` / `0` / `[]` / `{}`；复杂结构由 `sc` 的 `object` 产出 |
| 网络 / 时间 / 随机 / 正则 | 不可复现，且每条都是新的失败面 |
| 并行执行 | 有 `sc` 批量调用就够了；真并行留给未来的 `par` 标记 |
| 模块 / import | 一个文件一个程序，程序天然在百行内 |
| 直接生成图片文件 | `sc` 产出提示词或文本，二进制产出不在本语言范围内 |
| 块注释 / 多行普通字符串 | 都是 AI 括号错配与格式歧义的高发区 |

---

## 18. 版本状态

| 层 | 状态 |
|---|---|
| 语法 | **闭合**（v1.0） |
| 语义 | 闭合（执行模型、事务、缓存、预算均已定） |
| 实现 | 未开始 |

下一步是把 T01–T05 这些纯代码测试跑通——先证明它是一门能独立运行的语言，再谈接模型。
