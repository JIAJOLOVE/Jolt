# 项目结构：每个文件是干什么的

按「你会碰到的顺序」排列。不确定某个文件该不该动，先查这里。

---

## 根目录

| 文件 | 作用 | 你要动它吗 |
|---|---|---|
| `jolt.py` | **解释器**，语言的主入口。词法、语法、求值全在这一个文件里 | 改语言行为时改 |
| `joltcc.py` | **原生编译器**。把 `.jol` 直接编成 x86-64 机器码，写进可执行内存后调用 | 改编译器时改 |
| `jolt_ai.py` | **模型接入层**。组请求、发 HTTP、解析 JSON、按类型校验、离线 mock | 接新服务商时改 |
| `jolt_setup.py` | **配置向导**。GUI（tkinter）和 `--cli` 两种形态 | 加预设时改 |
| `jolt_hud.py` | **实时控制窗**。显示当前模型、调用次数、token、耗时 | 想加新指标时改 |
| `jolt_studio.py` | **桌面应用**。编辑器 + 运行 + 输出 + token 统计 | 想改界面时改 |
| `jolt_plugin.py` | **插件系统**。头文件插件（补文件显示能力）与拓展插件（独立功能/命令） | 加插件类型时改 |
| `jolt_skills.py` | **AI 帮写的技能文档**（提示词正文）。它是可被优化的对象，单独成文 | 调提示词时改 |
| `jolt_launcher.py` | **exe 入口**。按参数分流到工作室 / 跑脚本 / 配置；GUI 分支会藏掉控制台 | 很少动 |
| `jolt.cmd` | **Windows 启动器**。找 Python、转发参数。`jolt x.jol` 就是它 | 很少动 |
| `jolt-run.cmd` | 右键菜单「Run Jolt」调用的包装，跑完 `pause` | 很少动 |
| `jolt-setup.cmd` | 右键菜单「配置 Jolt 模型」调用的包装 | 很少动 |
| `playground.jol` | **47 行可运行示例**。新人第一个文件，覆盖语法主要特性 | 加新特性示例时改 |
| `README.md` | 门面：一句话定位、痛点、演示、安装 | 对外文案 |
| `LICENSE` | MIT | 不动 |
| `.gitignore` | 忽略缓存、构建产物、测试生成物 | 加新产物时改 |
| `.gitattributes` | 换行符策略 | 不动 |

---

## 四个命令

| 命令 | 背后是谁 | 干什么 |
|---|---|---|
| `jolt x.jol` | `jolt.cmd` → `jolt.py` | 用解释器跑脚本 |
| `jolt hud x.jol` | `jolt.py` → `jolt_hud.py` | 带实时控制窗跑脚本 |
| `jolt studio` | `jolt.py` → `jolt_studio.py` | 打开桌面应用（编辑器 + 运行 + token） |
| `jolt cache` | `jolt.py` | 看缓存条目与大小；`jolt cache clear` 清空 |
| `jolt setup` | `jolt.py` → `jolt_setup.py` | 弹窗配置模型 |
| `jolt config` | `jolt.py` | 打印当前配置和配置文件位置 |
| `python joltcc.py x.jol` | `joltcc.py` | 编译成机器码跑（算法子集） |
| `python tools\build_vsix.py` | 打包脚本 | 生成 VS Code 扩展 |
| `jolt plugin list` | `jolt.py` → `jolt_plugin.py` | 看 / 装 / 停用插件（头文件、拓展） |
| `jolt blocks` | 拓展插件 `plugins/blocks/` | 打开编程拼图（装好插件才有） |

---

## examples/ —— 给人看的例子

| 文件 | 演示什么 |
|---|---|
| `hello.jol` | 最小 AI 调用：一行翻译 |
| `report.jol` | 完整场景：挂载目录 → AI 分析 → 写报告 |
| `bubble.jol` | 冒泡排序，演示列表和循环 |
| `multiplication_table.jol` | 九九乘法表，演示嵌套循环和 `join` |
| `trajectory.jol` | 茶筅击拂轨迹：`list[map]` + 拼字符串，顺带写出一个能播放的 SVG 动画 |
| `algo/` | 五道算法题（见下） |

`algo/` 里的五道题同时是性能基准：

| 文件 | 题目 |
|---|---|
| `fizzbuzz.jol` | FizzBuzz |
| `primes.jol` | 素数筛 |
| `fib.jol` | 斐波那契 |
| `binary_search.jol` | 二分查找 |
| `bottles.jol` | 瓶子题（用 `map`） |
| `gems.jol` | 能量宝石（用 `sort`） |
| `subseq.jol` | 位与子序列（用位运算） |

---

## plugins/ —— 插件

| 目录 | 类型 | 是什么 |
|---|---|---|
| `plugins/ai-preview/` | 头文件插件 | 让 `.ai` / `.pdf` 能在 Studio 输出框里显示第一页 |
| `plugins/blocks/` | 拓展插件 | 编程拼图（积木编辑器），`jolt blocks` 打开 |

详见 `docs/plugins.md`。

---

## lib/std/ —— 标准头文件

| 文件 | 提供什么 |
|---|---|
| `text.jolh` | `print_label` `print_lines` `print_block` |

头文件是纯文本，用 `include "std/text"` 引入。里面的 `macro` 是**语句级展开**，没有返回值也没有调用栈。

---

## spec/ —— 语言规范

| 文件 | 内容 |
|---|---|
| `ail-v0.06.md` | **当前规范**（内容其实是 v1.6，文件名是历史遗留） |
| `ail-v0.02` ~ `v0.05` | 历史版本，留着看设计怎么演化的 |
| `ail-tests-v1.md` | 测试用例设计 |

想改语言语义，先改这里，再改 `jolt.py`。

---

## docs/ —— 查阅

| 文件 | 内容 |
|---|---|
| `reference.md` | 一页纸速查：类型、语句、动词、39 个函数、错误码 |

它由 `tests/t22_ref.jol` 锁住——每个函数签名都真跑一遍，改了行为忘了改文档，测试会红。

---

## tests/ —— 测试

| 文件 | 作用 |
|---|---|
| `run_tests.py` | 跑全部解释器用例，逐条比对期望输出 |
| `t01` ~ `t22` | 22 个用例，覆盖语法、类型、列表、映射、文件、宏、`sc`、内建函数 |
| `fixture/` | 测试用的三个小文件（`a.c` `b.c` `c.py`） |
| `err.jol` `err_type.jol` | 负向用例，手动跑，应该报错 |

跑法：

```powershell
python tests\run_tests.py
```

---

## tools/ —— 开发工具

| 文件 | 作用 | 什么时候跑 |
|---|---|---|
| `check_jit.py` | **编译器 vs 解释器逐字节对拍**，23 个用例 | 改编译器后必跑 |
| `bench_algo.py` | 三道算法题性能对比，五次取最小 | 改代码生成后 |
| `build_vsix.py` | 把 `editors/vscode/` 打成 VSIX（纯 zip，不需要 npm） | 改扩展后 |
| `gen_builtins.py` | 从 `jolt.py` 导出内建函数表，重写 `docs/reference.md`；`--check` 还核对中文词典和两处高亮名单 | 加内建后 |
| `check_studio.py` | Studio 编辑逻辑回归（缩进/注释/自动缩进）+ 方法名静态核对 | 改 Studio 编辑逻辑后 |
| `check_encoding.py` | 用 capstone 反汇编 joltcc 的字节，断言 `cmp` 方向、`comisd`、`cvtsi2sd` 等（没装 capstone 就跳过） | 改机器码后必跑 |
| `skill_eval.py` | 给「AI 帮写」的技能文档打分：`syntax_ok` + 真跑比输出；`--selftest` 不调模型 | 改提示词后 |
| `make_installer.py` | 把 `packaging/` + `dist/Jolt.exe` 组装成 `安装包/下载/` 和 zip | 发版时 |
| `make_icon.py` | 画图标（O 里一道闪电），每个尺寸单独调笔画，出 ico/png 和对比图 | 改图标时 |
| `check_bottles.py` | 瓶子题对拍（随机小数据） | 改 `map` 后 |
| `check_algo2.py` | 宝石 / 子序列对拍 | 改 `sort`/位运算后 |

```powershell
python tools\check_jit.py     # 23/23 matched
python tools\bench_algo.py    # 出性能表
python tools\make_installer.py  # 组装安装包
```

---

## packaging/ + 安装包/ —— 装机器

| 路径 | 作用 | 进版本库吗 |
|---|---|---|
| `packaging/install.ps1` | **安装脚本源文件**：复制程序、建快捷方式、注册 `.jol`、加 PATH | ✅（`.ps1` 必须 UTF-8 带 BOM，否则 PowerShell 5.1 读成 GBK） |
| `packaging/uninstall.ps1` | 卸载脚本 | ✅ |
| `packaging/安装.cmd` / `卸载.cmd` | 双击入口，转调对应的 `.ps1` | ✅ |
| `packaging/示例.jol` | 装完给的示例脚本 | ✅ |
| `安装包/安装说明.md` | 给人看的说明 | ✅ |
| `安装包/下载/` | **产物目录**，由 `tools/make_installer.py` 生成 | ❌ 被 .gitignore 排除 |

```powershell
python -m PyInstaller --noconfirm build/Jolt.spec   # 出 dist/Jolt.exe
python tools\make_installer.py                      # 组装 安装包/下载/ 和 zip
```

> 以前安装脚本直接躺在 `安装包/下载/` 里，那目录不进版本库，改动会悄悄丢掉。
> 现在**源文件在 `packaging/`**，`下载/` 随时可以重新生成。

---

## editors/vscode/ —— 编辑器扩展

| 文件 | 作用 |
|---|---|
| `package.json` | 扩展元信息、命令注册（**必须无 BOM**，否则 VS Code 报 `Invalid`） |
| `syntaxes/jolt.tmLanguage.json` | 语法高亮规则 |
| `snippets/jolt.json` | 21 个代码片段 |
| `src/extension.js` | 右键运行 / 配置命令的实现 |
| `language-configuration.json` | 括号匹配、注释符号、自动缩进 |

改完执行：

```powershell
python tools\build_vsix.py
code --install-extension dist\jolt-0.0.1.vsix
```

---

## .github/

| 文件 | 作用 |
|---|---|
| `copilot-instructions.md` | 教 GitHub Copilot 写 `.jol` 的规则（减法用 `--`、类型、内建函数…） |
| `release-v0.0.1.md` | v0.0.1 的发布说明，粘到 Releases 页面 |
| `workflows/ci.yml` | GitHub Actions：每次 push 跑测试 |

---

## 一份改动该动哪些文件

| 你想做 | 要改 |
|---|---|
| 加一个内建函数 | `jolt.py`（`apply_builtin`）+ `joltcc.py`（可选）+ `docs/reference.md` + `tests/` |
| 加一条语法 | `jolt.py`（Parser）+ `spec/` + 高亮 `tmLanguage.json` |
| 换模型服务商 | `jolt_setup.py` 的 `PRESETS`（或用户自己填） |
| 改错误信息 | `jolt.py` 里对应的 `raise JoltError` |
| 加示例 | `examples/` + README |
| 改编译器 | `joltcc.py` + 跑 `check_jit.py` 和 `bench_algo.py` |
