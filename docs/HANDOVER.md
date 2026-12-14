# 交接单

给接手的人（或下一个对话）。看完这一页，就能接着干。

> **最后更新：2026-12-05 22:30。当前状态：**
> **0.0.6 已发布**：https://github.com/JIAJOLOVE/Jolt/releases/tag/v0.0.6
> （tag 指 `9dd1a3f`；CI 两条 run 全绿）。0.0.5 的 exe 里还带着那个 Traceback，0.0.6 补上了。
>
> **`origin` 已改成 SSH**（`git@github.com:JIAJOLOVE/Jolt.git`）：本机 `github.com:443` 时通时断
> （`Recv failure: Connection was reset` / 超时），而 `~/.ssh/config` 里已把 `github.com` 指到
> `ssh.github.com:443`，走 SSH 稳定。别随手改回 https，改回去大概率推不动。
> `api.github.com` 一直通，所以发版的 API 上传不受影响。
>
> `python tests\run_tests.py` → **31/31 + 文档检查**，`check_jit` → **23/23**，`check_studio` → 通过。
> **0.0.7 的决策记录在 `docs/0.0.7-decisions.md`**：13 条已定（能力口径 / 列表改成 16 字节内联标签 /
> 完整接 SkillOpt / 30 题 × 3 次度量 …）、2 条未定（sc 题怎么计分）。下次动 0.0.7 先读它，
> 未定的两条用 `/grill-me` 续问，别替用户拍板。
> **下一个是阶段 4：让一个人真的用它**（功能够了，缺真实反馈）。
>
> 几处**故意保留**的差异，别当 bug 去修：
> - `min(3, 2.5)` 这种 int/float 混用，编译器直接拒绝（理由见第七节批次 2）
> - 编译器支持 `list[float]` 的 min/max/avg，但 `sum(list[float])` 仍按整数加——既有洞，没碰
> - `pad` 的宽度按**字节**算（字符串就是 `char*`），`pad("中", 4)` 解释器补 3 个空格、编译器补 1 个；
>   和 `len`/`count` 对中文的口径一致，属同一类既有边界
>
> 另外这台机器上还跑着一套本地 AI 工作台（Ollama + Open-WebUI + ComfyUI），
> 操作手册与坑在 **`D:\AI\HANDOVER.md`**；本文件只管 Jolt 仓库本身。
>
> **可以把一部分活交给本地模型（千问大小姐）**——她能读写文件、跑命令、跑测试，
> 适合：读代码定位、写文档/注释、写 `.jol` 测试用例、按明确规格做局部替换。
> 不适合：编译器机器码实现（一次做错就是崩溃或静默错值）、多步重构。
> 派活与验收的固定姿势见 `D:\AI\HANDOVER.md` 第八节：**只认日志 / 文件 / `git diff`，不认她的口头汇报**。

---

## 一、这是什么

**Jolt** —— 一门给 AI 流水线用的脚本语言，后缀 `.jol`。

核心主张一句话：**能用代码算出来的，禁止调模型。**

`sc`（调模型）只用在「生成」和「语义判断」上；其余全是代码。实测比对话式省 58% 输出 token，多步流程省 2.8 倍。

仓库：`https://github.com/JIAJOLOVE/Jolt` ｜ 当前版本 **0.0.5**（发版清单见 `.github/release-v0.0.5.md`）

---

## 二、仓库结构

```
jolt.py          解释器（约 3000 行，主力）
joltcc.py        编译器（x86-64 原生，算法子集）
jolt_ai.py       模型接入层（配置、提示词、解析、缓存键）
jolt_studio.py   桌面 IDE（tkinter）
jolt_setup.py    模型配置窗口（多模型）
jolt_hud.py      实时 token 监控窗
jolt_img.py      图片操作（draw / repaint / 截图）
jolt_act.py      键鼠操作（act）
jolt_launcher.py exe 入口
lib/std/         工具头文件（0 token）
lib/agent/       动作头文件（花 token、动键鼠）
examples/apps/   真实应用：摘要器、周报、重绘、学
词典/中文词典.md  按「想干什么」查
docs/            两个后端、速查、发布说明
tests/           31 个用例 + run_tests.py
tools/           体检、对拍、内建表导出、组装安装包
packaging/       安装脚本**源文件**（install.ps1 / uninstall.ps1 / 安装.cmd / 示例.jol）
安装包/           安装说明（进仓库）+ 下载/（产物，不进仓库，由 tools\make_installer.py 生成）
```

---

## 三、现在能做什么

| 能力 | 状态 |
|---|---|
| 类型、循环、判断、列表、映射、多维数组、类型推断 | ✅ |
| `sc` 调模型（单条 / `each` 批量 / enum / list / object 输出 / 失败重试） | ✅ |
| 内容寻址缓存（同输入 0 token）、`--dry-run` 预演账单 | ✅ |
| `sc fresh`（要每次不同）、`let @别名 = "配置"`（一次脚本用多个模型） | ✅ |
| `look`/`shoot` 视觉（结构化 `object{...}`、`point` 糖） | ✅ |
| `draw`（写字/缩放/裁剪/打码/画框）、`repaint`（一笔一笔重绘） | ✅ |
| `act`（点击/输入/按键/等待/AI 规划） | ✅ |
| `open`（打开文件或网址）、`args/opt/has_arg` 命令行参数 | ✅ |
| 生成 HTML 报表（`esc/tag/tagc`） | ✅ |
| Studio：文件树、多标签、帮写（出 `//` 注释）、提醒台、图片预览、另存为 | ✅ |
| Studio 编辑手感：Ctrl+/ 注释、Tab/Shift+Tab 缩进、Enter 自动缩进、Ctrl+D 复制行、Ctrl+Shift+K 删行、Ctrl+G 跳行、Ctrl+F 查找、Ctrl+± 字号 | ✅ 工具 →「快捷键一览」有全表 |
| GUI 启动不弹控制台（双击 exe / 桌面快捷方式） | ✅ 见坑 23；从终端启动不受影响 |
| 单文件 exe + 安装脚本 | ✅ |
| 编译器：数字、循环、列表、字符串、排序（30 倍） | ✅ |
| 编译器：`abs` `sqrt` `round` `floor` `ceil`（原生机器码） | ✅ |
| 编译器：`min` `max` `avg`（int/float 列表 + 同类型两参数） | ✅ 原生机器码，`t40_math2.jol` 覆盖 |
| 编译器：`pad`（宽度按字节算，非 ASCII 与解释器不同） | ✅ `t42_pad.jol` 覆盖 |
| 编译器：`sc` 复杂输出、`each`、map、多维数组、新内建 | ❌ **有意为之** |

---

## 四、必须知道的坑（一直在加，编号不要重排）

这些都是踩过的，别再踩。

### 语言层

1. **减法必须写 `--`**，单横线是参数分隔符。`a - b` 是语法错误。
2. **索引从 1 开始**。`xs[0]` 越界。
3. **区间 `1..n` 是闭区间**，跑 n 次不是 n-1 次。
4. **没有 `while`**，只有 `for` 和 `if`。
5. **字符串不转义**。`"a\nb"` 就是字面反斜杠 + n。换行用 `nl()`，制表用 `tab()`。`\"` 是唯一的例外（会变成引号）。
6. **`put path:` 是延迟写入**——内容攒着，程序结束才落盘。要立刻用，先 `open`（它会 commit）或者程序跑到结尾。
7. **路径相对脚本目录**，不是当前目录。`F[*][*]` 只在 `for` 里展平，赋值时仍是嵌套。
8. **`sc` 的描述符必须是字符串字面量**，不能是变量。素材可以是表达式。

### 工具层

9. **PowerShell 的 here-string 会吃掉 `\n`、`$`、引号**。写补丁脚本时**先把 Python 脚本写到 `.py` 文件再执行**，不要用 `@'...'@ | python -`。
10. **`.ps1` 必须 UTF-8 带 BOM**；`package.json` **不能有 BOM**（Node 会拒绝）。同一个项目里规矩相反。
    而且**改文件时 BOM 很容易被吃掉**（编辑器、脚本、甚至这里的编辑工具都会）——改完核一下头三个字节
    是不是 `EF BB BF`，不是就补回去，否则 PowerShell 5.1 会按 GBK 读中文。
11. **环境变量 `JOLT_API_KEY` 优先级最高**，会覆盖配置文件。用户说「配了不生效」先跑 `jolt config` 看来源。
12. **缓存键包含模型名**。漏了会导致两个模型互相复用答案。
13. **缓存键还带 `PROMPT_VERSION`**（在 `jolt_ai.py`）。改了 `build_prompt` 的结构就必须 +1，
    否则旧缓存会把新模板的效果盖住——实测就踩过：加了语言约束后仍返回中英混杂的旧答案。
14. **中英文的 token 不能共用一个系数**。`chars // 2` 对中文低估约 30%、对英文高估一倍多；
    实测 qwen3:8b：203 汉字 = 145 token（0.71/字），312 英文字符 = 67 token（1/4.8）。
    估算统一走 `jolt.est_tokens()`。
15. **中文模型答 bool/enum 不会照 0/1 来**：`是的。`「不是」「对的」「可以」「有帮助」
    以前全被判非法，触发重试就是双倍 token。`parse_reply` 现在按前缀认（是/对/真/有/能…
    否/不/错/假/无/没…），enum 同时认「2」「第二个」「二」。
    **原则：能少调一次就少调一次，别用提示词去凑，解析端放宽更省。**
16. **提示词自相矛盾，会直接压过工具清单**。给本地模型挂了工具，却在人格里写「你没有工具、不能创建文件」，
    它就真的只回「请少侠执行」。8B 注意力有限：**一条否定句能压过整张工具表**。挂工具就要同时改人格。
17. **更新模型预设会覆盖 meta**。`setup_models.py` 重建 meta 时会把 `toolIds` 冲掉，工具从模型上消失
    （症状：她说「当前工具库无写文件接口」）。改完预设要重新挂工具。
18. **这台机器没有 `pwsh`**，只有 `powershell.exe`。子进程里写死 `pwsh` 会报「系统找不到指定的文件」，
    要用 `shutil.which` 探测再退回 `powershell`。
19. **Windows PowerShell 5.1 的输出是 GBK**，按 UTF-8 解码会乱码（`2026��12��5��`）；解码要 utf-8 → gbk 兜底。
20. **本地 8B 会把「打算做」写成「做完了」**，还会编出像模像样的数字（实测编过 `17/21 passed`）。
    别信文字，只信三样：`D:\AI\agent_log\command.log`、目标文件是否真的存在、`git status` / `git diff`。
21. **`health.py` 会改仓库里的文件**：跑完 `examples/公益短文.txt` 被写成 `[mock]`，
    还会留下一个乱码名的产物文件（`examples/鎷╄蒋…txt`）。跑完必须
    `git checkout -- examples/` 再 `git clean -f -- examples/`，否则 `git status` 一直是脏的，
    而且**它会污染下一次 health 的基线**（先跑一次再 stash 对比，数字就不可比了）。
22. **`cmp` 的 opcode 有两个方向**：`39` 是 `CMP r/m, r` → 算的是 `[mem] - reg` 或 `reg2 - reg1`
    （看 ModRM 谁是 r/m）；`3B` 是 `CMP r, r/m` → 算的是 `reg - [mem]`。
    批次 2 在这里翻过车：写成 `0x39` 后编译出来的循环一次都不进，
    症状是 `min([3,1,2])` 返回 `3`（第一个元素）、`avg([1,2,3])` 返回 `0.333`，
    **不崩、不报错，只给错值**。写新比较前先确认方向，或者直接用现成的 `cmp_rax_rbx` 之类。
23. **exe 是 console 子系统，双击必然先开一个黑窗**（`build/Jolt.spec` 里 `console=True`）。
    **别为了美观改成 `--windowed`**：那样从 cmd 跑 `Jolt 脚本.jol` 输出就没地方去了。
    现在是三道防线：
    - **快捷方式**指向 `wscript.exe` + `jolt-gui.vbs`：VBS 用窗口样式 0 拉起 exe，
      控制台**生下来就是隐藏的，连闪都没有**。实测过：直接双击 exe 会闪约 1 秒
      （那是 PyInstaller 解包的时间，程序自己来不及藏），走 VBS 则全程零可见窗口。
      `.vbs` 必须是 **ASCII**（WScript 按 ANSI 读，写中文会读坏）。
    - **程序自己兜底**：`jolt.hide_own_console()` 管「直接双击 exe」这种没走快捷方式的情况。
      判据是控制台里**全是自己这个 exe**——onefile 是父子两进程共享同一个控制台，
      所以「进程数 == 1 才藏」是错的，必须比 exe 文件名。从终端启动时不动用户的窗口。
    - 开发用的 `jolt-studio.cmd` / `jolt-setup.cmd` 优先调 `pythonw`。
    **改了这几处要重打包才生效**——装好的 exe 不会自己变。
24. **`安装包/下载/` 不进版本库**（`.gitignore` 里排除了）。手改那里的 `install.ps1` 等于没改，
    下次组装就被覆盖，别人 clone 也看不到。**安装脚本的源文件在 `packaging/`**，
    改完跑 `python tools\make_installer.py` 重新生成 `下载/` 和 zip。
    顺带：`install.ps1` 原来没带 BOM（里面全是中文），PowerShell 5.1 会按 GBK 读成乱码，已经补上。
25. **PyInstaller 会复用 `build/pyi` 缓存，可能根本没重编**：源码改完之后它 0.6 秒就打印
    `Build complete!`，产物还是旧的（更糟的是源码当时有语法错，那个"成功"的包其实是坏的，
    我差点就这么装到机器上）。规矩：**看耗时**（正常 15 秒左右、0.6 秒就是没编）+
    打包前先 `python -X utf8 -c "import py_compile; py_compile.compile('jolt_studio.py', doraise=True)"`，
    打完必须 `dist\Jolt.exe tests\t01_hello.jol` 冒烟一次。
    方法不对时删 `build\pyi` 和 `dist\Jolt.exe` 强制重编。
    另外 `tools\make_installer.py` 会拦「exe 比源码旧」，这次就是它先叫的。
26. **本机配置会把 CI 问题藏住**：CI 是空环境（没有 `~/.jolt/config.json`），本机有配置。
    v0.0.5 就是这么一个 bug 挂的：`sc @别名` 指向不存在的配置时抛 `RuntimeError`，
    本机碰巧配了那两个模型所以一直绿，CI 一上去就 Traceback。
    规矩：**改了 `sc` / 模型配置 / 测试用例，先模拟空环境跑一遍 CI 的五步**：

    ```powershell
    $env:USERPROFILE = "$env:TEMP\emptyhome"; mkdir $env:USERPROFILE -Force
    Remove-Item Env:\JOLT_API_KEY,Env:\JOLT_MOCK -ErrorAction SilentlyContinue
    python tests\run_tests.py; python tools\check_jit.py
    python tools\check_ai_parse.py; python jolt.py playground.jol
    ```

    现在 `JOLT_MOCK=1` 时不再要求别名指向的配置存在（离线本来不调模型），
    非 mock 时缺配置给的是可读的 `E0902`，不是 Traceback。

---

## 五、改编译器的正确方法（重要）

**这个会话里在编译器上连续失败三次**，原因都是「盲改」。以后必须按这个流程：

1. 先打印目标函数的**行号范围**：`def expr(` 到下一个 `def ` 之间
2. 在范围内搜锚点，**断言锚点在范围内**再替换
3. 加 `--dump`，先看生成的机器码字节，手工核对编码
4. 改完跑 `python tools\check_encoding.py`：capstone 把字节反汇编回来，直接断言
   `cmp rax, [rbp-x]` 的方向对不对（写反了 `0x39` 会变成 `cmp [rbp-x], rax`，
   不报错、只给错值——这批内建里就翻过这个车）。这批检查已进 CI
5. **一次只加一个函数**，跑通一个再加下一个
6. 每次改完必跑：`python tests\run_tests.py` 和 `python tools\check_jit.py`

**机器码出错不报错，只会崩溃（`0xC0000409`）或算错。** 所以一次只改一点。

**宿主回调**适合「不是每个循环都在调」的函数：用 `call_code(ref)` 指向 Python 回调，调试成本比汇编低一个数量级。但别默认它「代价可忽略」——热循环里一点都不便宜，见下面补记。

> 2026-12 补记：`round/floor/ceil/abs` 最后是**原生 SSE2** 做的，没走宿主回调。
> 理由是实测：20 万次循环里夹 60 万次取整，原生 124 ms，解释器 2897 ms（23 倍）；
> 宿主回调每次要过一遍 ctypes，60 万次会多花约 0.3 s，把编译器的优势吃掉大半。
> 纯数值函数走机器码，**判据还是那条：需不需要碰外部世界。**

**浮点值是位模式**：取负是翻符号位（`xor rax, 0x8000…`），绝对值是清符号位（`and rax, 0x7FFF…`）。
别用整数 `neg`——它会按补码取负，把 `-2.5` 变成一个毫无意义的数（这个 bug 在 `neg` 和 `abs` 里都躺了很久，`t39_math.jol` 才把它照出来）。

**`0F BA` 那组位指令（bt/bts/btr）别凭记忆用**：实机验证过 `btr rax,63` 清不掉符号位，
`shl rax,1` + `shr rax,1` 和 `and rax,rcx` 才是可靠的。改完机器码先写个十行 ctypes 小程序单测字节，再进编译器。

---

## 六、两个后端的边界（已定，别动摇）

| | `jolt` 解释器 | `joltcc` 编译器 |
|---|---|---|
| 定位 | 应用运行时 | 算法引擎 |
| 做什么 | AI、文件、图片、网页、键鼠 | 数字、循环、列表、排序 |

**判断标准：这件事需不需要碰外部世界？** 需要 → 解释器；不需要 → 编译器。

编译器遇到应用侧功能会主动提示「请用 jolt 运行」——见 `docs/two-backends.md`。

---

## 七、下一步（按优先级）

### 阶段 2：编译器补算法侧内建（进行中）

| 批次 | 内容 | 状态 |
|---|---|---|
| 1 | `round` `floor` `ceil` | ✅ 原生 SSE2，`t39_math.jol` 覆盖 |
| 1b | `abs` 浮点路径、`-2.7` 这种负浮点字面量 | ✅ 顺手修掉的既有 bug |
| 2 | `min` `max` `avg` | ✅ 完成：int/float 列表各一套运行时助手，两参数就地比较；`t40_math2.jol` 两边逐值一致 |
| 3 | `pad` | ✅ 完成：`strlen` + `malloc` + `memcpy` + `memset`，够长原样返回；`t42_pad.jol` 覆盖 |
| 4 | ~~`exists`~~ | ❌ **不做了**：它要碰文件系统，违反编译器边界；编译器遇到它继续提示「请用 jolt 运行」 |

做过的、可复用的经验：

- 取整用「截断 + 比一次双精度再修正」：`cvttsd2si` → `cvtsi2sd` → `comisd` → 多退少补。
  比的是 double，所以负数天然正确（`-2.7` 截成 `-2`，比原值大，减成 `-3`）。
- `round` 照抄解释器的算式（正数 `floor(x+0.5)`，负数 `-(floor(-x+0.5))`），
  连 `0.49999999999999994` 被加进位的边角行为都和解释器一致。
- 验证手段比手写对拍可靠：生成 202 个值 × 4 个函数 ≈ 800 行脚本，两边输出逐字节 diff，
  覆盖 ±0.0、±0.5、±1e18、`.4999…` 边界。生成脚本一次性的，不入库；要复现照这三条写一遍。
- `|x| >= 2^63` 时 `cvttsd2si` 溢出成 `0x8000000000000000`，解释器会给大整数——**已知差异**，没处理。
- 标量变量指针（`&x` / `*p` / `setptr`）已进编译器：三条新指令 `lea rax,[rbp+disp32]`
  (48 8D 85 dd)、`mov rax,[rax]` (48 8B 00)、`mov [rbx],rax` (48 89 03) 先用 ctypes
  单测字节再进编译器；`tests/t45_ptr.jol` 两边逐字节一致。容器元素指针 `&xs[i]` 和
  `refs` / `deref` 编译器明确拒绝并提示用解释器。
- 顺手修了编译器既有 bug：`str(字符串)` 之前走了整数格式化分支，会把 char* 当整数印出来。
- 信标属于应用侧（落盘文件、检查点），编译器遇到 `信标` / `智能信标` 会提示改用解释器。
- 编译器字符串全是 `char*`，`pad` 的宽度、`len`/`count` 中文时都按字节算；解释器按字符算。
  `pad("中", 4)`：解释器 `中` + 3 空格，编译器 `中` + 1 空格。写对拍用例别放非 ASCII。

批次 2（`min`/`max`/`avg`）学到的：

- **静态类型表达不了的语义，编译期拒绝，别「提升成 float」糊过去**。解释器的 `min(a,b)` 返回
  「胜出的那个元素本身」：`max(3, 2.5)` → `3`（int），`min(3, 2.5)` → `2.5`（float）。
  编译器只能有一个静态返回类型，硬提升会把 `3` 印成 `3.0`，属静默改值。
  现在混类型直接报错并提示用 `jolt` 跑。`tests/t07_float.jol` 那两行就是这种写法，
  它本来也编译不过，只是提示从「还没实现 min」变成了「请改成同一类型」。
- **列表不打类型标签**，所以 `min([3, 2.5])` 这种混类型字面量必须在编译期挡住：
  否则机器码会把 `3` 当成 double 的位模式去比，得到 `1.48e-323` 这种错值，不报错。
- **元素类型决定走哪套比较**：int 用 `cmp`，float 把位模式搬进 xmm 用 `comisd`。
  一个运行时助手做不到两种比较，所以照 `join` 的做法按类型各出一份
  （`min_ref` / `min_float_ref`、`max_ref` / `max_float_ref`、`avg_int_ref` / `avg_float_ref`）。
- **avg 照解释器的算法**：int 列表先按整数累加，最后一次 `cvtsi2sd` 再除，
  和「整数和 / n」逐值一致，也不会先转 double 丢精度。
  空列表两者相反：`avg([])` 返回 `0.0`（位模式就是 0），`min([])` 必须报错退出——解释器就是这么定的。
- 对拍用随机生成：4 个种子 × 270 行（int 列表、float 列表、同类型两参数），约 1080 个值逐字节一致。
  生成器一次性，不入库。

### 阶段 3：文档自动生成（✅ 完成）

`tools/gen_builtins.py` 解析 `jolt.py` 的 `apply_builtin`，拿到**函数名和参数个数**，
重写 `docs/reference.md` 第 4 节（标记区，幂等）。说明文字维护在工具的 `CATALOG` 里，
两边对不上就报错——**加内建忘了写文档 = 构建失败**，这才是「防落后」的地方。

- `python tools\gen_builtins.py` 重新生成；`--check` 只检查（已接进 `run_tests.py`，落后即 FAIL）
- `词典/中文词典.md` 是手写的（要中文名和例子），生成不了，只做**覆盖率核对**：
  每个内建都要在这一节出现，每个分组的「（N）」要和表里行数一致
- 现状：**45 个内建**，两处都齐。这次补了 `max`、`esc/tag/tagc/nl/tab/strip_fence`、
  `args/opt/has_arg`、`syntax_ok/repaint` 共 12 条
- 变异测试验过两条拦截：注入一个没有 `need(N)` 的内建 → 报「推不出参数个数」；
  注入一个带 `need(1)` 的假内建 → 报「CATALOG 里没有说明」
- 还不在词典里的**不是函数**，得手写：`open`（先落盘再打开文件/网址）、`sc … fresh`、
  `let @别名 = "配置"`、`object` 类型、多维数组 `F[i][j]`。工具管不了这类

### 阶段 4：让一个人真的用它

功能已经够多，**缺的是真实使用反馈**。

---

## 八、常用命令

```powershell
python tests\run_tests.py          # 31 个用例 + 文档是否落后
python tools\check_jit.py          # 23 个解释器/编译器对拍
python tools\health.py             # 全量体检
python tools\gen_builtins.py       # 重新生成词典里的内建函数表
python tools\gen_builtins.py --check  # 只查文档有没有落后（run_tests 已内置）
python tools\check_studio.py       # Studio 编辑逻辑（缩进/注释/自动缩进 + 方法名核对）
python tools\check_encoding.py     # 反汇编自检（要 capstone；没装会跳过）
python tools\skill_eval.py --selftest   # 帮写技能的任务集自检（不调模型）
python tools\make_installer.py     # 组装安装包（先 PyInstaller 出 dist\Jolt.exe）
jolt 脚本.jol --dry-run             # 先看花多少 token
jolt config                        # 看模型和来源
python tools\upload_release.py      # 发版（改顶部常量）
```

打包 exe：用 `build\Jolt.spec`（`python -m PyInstaller --noconfirm --distpath dist --workpath build\pyi build\Jolt.spec`）。
**注意用装了 PyInstaller 的那个 Python**（本机在 `C:\Users\尊宝\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`），
默认的 `python` 没装。打完必须跑一次 `dist\Jolt.exe tests\t01_hello.jol` 冒烟（见坑 25）。

发版五步（前四步本机做完就能验，最后一步才联网）：

1. 改版本：`jolt.py` 的 `VERSION`、`editors/vscode/package.json`、README 里的版本字样、
   `tools/upload_release.py` 的 `TAG`/`NAME`/`NOTES`/`ASSETS`，再写 `.github/release-vX.md`
2. 打产物：PyInstaller（见上）→ `python tools\build_vsix.py` → `python tools\make_installer.py`
3. 检查：`run_tests` / `check_jit` / `check_studio` / `gen_builtins --check`，再 `Jolt --version`
4. 装机自测：`dist\Jolt.exe` 装到 `%LOCALAPPDATA%\Jolt`，双击确认无黑窗、图标正常
5. 推送：`git push` → 打 tag → `python tools\upload_release.py`
   **推送走 SSH**（本机 https 到 github.com 不稳）；上传 Release 走 `api.github.com`（一直通）。

---

## 九、工作方式约定

- **省 token 优先**：能一次做的别分三次；改文档留到发版时统一做
- **加内建 = 改五处**：`apply_builtin`（源码）、`tools/gen_builtins.py` 的 `CATALOG`（说明）、
  `词典/中文词典.md`（中文名 + 例子）、`jolt_studio.py` 的 `BUILTINS`（Studio 高亮）、
  `editors/vscode/syntaxes/jolt.tmLanguage.json`（VSCode 高亮）。
  后四处都有自动核对：`tools/gen_builtins.py --check`（`run_tests.py` 已内置）会逐个点名缺哪个
- **网络断了直接停**，不要反复重试
- **推送前先看 `git status`**，exe 和 `安装包/下载/` 不进仓库
- 提交信息用英文短句，正文说清「为什么」
- 用户偏好：标识符只用 ASCII（`[a-z][a-z0-9_]*`），关键字不能和格式后缀撞（`wenben` 不用 `text`，`office` 不用 `doc`）
- **标识符风格（2026-12-07 定，已做成检查）**：**测试用例只用 ASCII 标识符；示例可以保留中文**。
  理由：示例是给人读的（`文章`、`提示词` 比 `article`、`prompts` 好懂），测试是机器跑的（ASCII 省得跨编辑器/跨工具链出岔子）。
  `python tests\run_tests.py` 末尾会扫 `tests/*.jol`，发现中文标识符就报 `FAIL 标识符`。示例不受限。
  历史：这条以前只是偏好、没人执行，结果 `t23`/`t32`/`t37`/`t38` 四个用例混着中文名，2026-12-07 已改成 ASCII
- 用户偏好：**中英文标点可以混用**（全角、半角、`→` 之类都行）。写文档时就近顺手用，
  **不要为了「统一规范」去改已有的标点**——那是白改，还会把 diff 弄脏
- **改 AI 帮写的提示词**：只改 `jolt_skills.py` 的 `BODY`，别写回界面代码。
  改完跑 `python tools\skill_eval.py --selftest`（验证任务集没坏）和
  `--candidate 某个.jol`（看评分器对已知好/坏代码的判断还对不对）。详见 `docs/skillopt.md`
- **改 Studio 的编辑逻辑**（缩进、注释、自动缩进这类）先抽成模块级纯函数，再跑
  `python tools\check_studio.py`：那个脚本不开窗口就能验，还会静态核对每个 `self.方法()`
  调用都真实存在（手滑打错方法名，在界面上要按到那个键才炸）

---

## 十、还没做的、想过的

| 想法 | 状态 |
|---|---|
| `penplan` + 笔画动画 + 录屏 | 只做了结果版 `repaint`，过程版砍掉（成本高、收益低） |
| GUI 控件 | 决定不做。用 HTML + `open`，或用阻塞式对话框 |
| 网络请求 | 只有模型 API |
| `act` 的安全确认 | 未做。建议加 `--dry-run` 只打印不点 |
| 宏返回值 | 决定不做（破坏「一个符号一个含义」） |
| 代码签名 | 未做，装 exe 会被 SmartScreen 拦 |
