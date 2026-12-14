# Jolt

**唤醒 Deep Sleep 的 AI 流水线脚本语言。**

`v0.0.6` · 零依赖 · 克隆即跑

一行代码 = 一次 AI 调用 + 一个带类型的值。没有胶水代码，没有提示词工程，没有解析 JSON 的三十行。

---

## 为什么发明它

用 Python 调一次 AI，你得写这些：

```python
import os, json
from openai import OpenAI

client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

resp = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": "你是代码审查助手，只输出 JSON，字段 issues 是字符串数组。"},
        {"role": "user", "content": "分析这段 C 代码的安全问题：\n" + source},
    ],
    response_format={"type": "json_object"},
)

data = json.loads(resp.choices[0].message.content)
issues = data.get("issues", [])
if not isinstance(issues, list):
    raise RuntimeError("模型又不听话了")
```

**二十行胶水，只为了「让模型看一眼这段代码」。**

Jolt 里是这一行：

```ail
sc - "分析:安全" 源码 code in C -> list[string] 问题
```

### 两个核心痛点

**① 胶水代码淹没意图。** 上面那二十行里，真正表达「要做什么」的只有一句话，其余全是请求构造、格式约定、结果校验。

**② 提示词在烧 Token。** 每次调用都要把「你是代码审查助手」「只输出 JSON」「字段叫 issues」重述一遍；多轮对话更是把整段历史重放。这些字都要付费，而且每多一个字，模型跑偏的概率就多一分。

Jolt 的做法：**能用代码算出来的，绝不交给模型。** 类型即契约——`list[string]` 就是说「给我字符串数组」，怎么返回、怎么校验，由语言负责，不写进提示词。

---

## 三行演示

```ail
mount_dir - src - *.c - recursive -> array F

sc - "分析:安全,一句话" F[*][*] code in C -> list[string] 问题

put - 问题 path: "report.txt"
```

扫目录 → 让 AI 逐个文件看 → 写报告。

三行里没有一行是请求构造、没有一行是 JSON 解析、没有一行是重试逻辑。

---

## 安装

需要 **Python 3.8+**，无第三方依赖。

```powershell
git clone https://github.com/JIAJOLOVE/Jolt
cd Jolt
```

把仓库目录加进 `PATH`（Windows 上用仓库里的 `jolt.cmd`）：

```powershell
$env:Path += ";D:\你的路径\Jolt"
```

### 配置模型

**最简单：点一下。**

```powershell
jolt setup
```

弹出配置窗口，选预设（OpenAI / DeepSeek / 通义 / Kimi / Ollama）或手填三项：API Key、Base URL、模型名。保存到 `~/.jolt/config.json`。

也可以右键任意 `.jol` 文件 → **配置 Jolt 模型**。

没装图形界面时用终端问答：

```powershell
jolt setup --cli
```

看看现在配成什么样了：

```powershell
jolt config
```

```
配置文件（找到的按顺序覆盖，环境变量最高）：
  [x] C:\Users\你\.jolt\config.json
  [ ] D:\项目\.jol\config.json

状态:     deepseek-chat @ https://api.deepseek.com/v1
MODEL:    deepseek-chat
API_KEY:  已设置
```

### 配置的优先级

```
环境变量  >  项目级 .jol/config.json  >  用户级 ~/.jolt/config.json
```

项目级配置适合团队共享（不放密钥，只放模型名和 Base URL）；密钥放用户级或环境变量，**脚本里永远不含密钥**。

也可以用环境变量临时覆盖：

```powershell
$env:JOLT_API_KEY  = "sk-..."                      # 必填
$env:JOLT_BASE_URL = "https://api.openai.com/v1"   # 任何 OpenAI 兼容服务
$env:JOLT_MODEL    = "gpt-4o-mini"
```

### 跑第一个脚本

```powershell
jolt examples\hello.jol
```

`hello.jol` 的全部内容：

```ail
sc - "翻译:zh>en" "今天天气很好" -> string english

put - english to screen
```

### 没有密钥也能跑

不配 `JOLT_API_KEY` 时自动进入**离线 mock 模式**：按输出类型造一个确定的值，脚本能端到端跑通、测试能断言。

```
> jolt examples\hello.jol
[mock]
```

想强制离线：`$env:JOLT_MOCK = "1"`。

## 实时控制窗

```powershell
jolt hud examples\report.jol
```

窗口实时显示：**当前用的是哪个模型**、调用了多少次、输入/输出 token、每次调用的描述符和耗时。

脚本在后台线程里跑，界面在主线程——不挡住程序，也不打断输出。

## 桌面应用：Jolt Studio

不想装编辑器也行，一个窗口写完跑完：

```powershell
jolt studio
jolt studio examples\hello.jol
```

![Jolt Studio](docs/studio.png)

| 区域 | 内容 |
|---|---|
| 工具栏 | 打开 / 保存 / **运行 (Ctrl+Enter)** / 配置模型 / 清缓存 |
| 编辑器 | 语法高亮：关键字、动词、类型、字符串、注释、数字 |
| 输出 | 运行结果实时打印，退出码和耗时显示在右上 |
| 状态栏 | 当前模型 + 本次运行的调用次数与 token |

零依赖——全部用 tkinter，和命令行用的是同一个 `jolt.py`。

## 插件

插件放在 `plugins/<名字>/plugin.json`，分两类：

| 类型 | 作用 | 例子 |
|---|---|---|
| **头文件插件** | 像头文件一样，给语言和输出框补一种文件的显示能力 | `ai-preview`：让 `.ai` / `.pdf` 能在 Studio 输出框里直接看第一页 |
| **拓展插件** | 独立的功能 / 界面，用命令调起 | `blocks`：编程拼图，`jolt blocks` 打开 |

```cmd
jolt plugin list
jolt plugin install D:\我的插件\xxx
jolt plugin disable blocks
```

详见 [docs/plugins.md](docs/plugins.md)。

---

## 缓存：第二次跑 0 token

同样的素材 + 同样的描述符 + 同一个模型，直接复用结果。

![缓存命中](docs/hud-cache.png)

```powershell
jolt script.jol              # 首次：正常调用
jolt script.jol              # 再跑：全部命中，0 token
jolt script.jol --no-cache   # 强制重新调用
jolt cache                   # 看缓存大小
jolt cache clear             # 清空
```

缓存放在脚本旁边的 `.jol-cache/`，键是**素材内容 + 描述符 + 类型 + 模型名**的哈希。

所以改一个文件重跑，**只有那一个文件会重新调模型**——其余全部命中。

缓存读回来会重新过一遍类型校验，文件被手改坏也不会把垃圾喂给程序。

---

## 语言长什么样

**声明带类型，值不会跑偏：**

```ail
string 名字 = "jolt"
int 数量 = 42
list[int] 数值 = [3, 1, 2]
map 表 = {}
```

**AI 调用是一等语句，不是函数调用：**

```ail
sc - "判断情感" 评论文本 -> "positive"|"negative"|"neutral" 情感

if 情感 == "negative" {
    put - "需要人工复核" to screen
}
```

**能算的绝不调模型：**

```ail
list[int] 排序后 = sort(数值)
int 总数 = 0
for x in 排序后 { 总数 += x }
```

---

## 现在能跑什么

| 能力 | 状态 |
|---|---|
| `sc` 调用（任意 OpenAI 兼容服务） | ✅ |
| 类型校验与强制转换 | ✅ |
| `read` / `put` 文件读写 | ✅ |
| `mount_dir` 目录挂载 | ✅ |
| `list` / `map` / `sort` | ✅ |
| `include` + `macro` 头文件 | ✅ |
| 原生机器码编译器（`joltcc.py`） | ✅ 算法子集 + `sc`（标量输出） |
| `look` / `shoot` 视觉 | 规划中 |
| `act` 键鼠操作 | 规划中 |

---

## 两个执行后端

| | 命令 | 说明 |
|---|---|---|
| 解释器 | `jolt script.jol` | 全部语言特性 |
| 编译器 | `python joltcc.py script.jol` | 直接生成 x86-64 机器码 |

编译器不做解释——它把脚本编译成机器码，写入可执行内存后直接调用。三道算法真题实测：

| 题目 | 解释器 | 原生 | 倍数 |
|---|---|---|---|
| 位与子序列 n=1e5 | 11.581s | **0.319s** | 36× |
| 能量宝石 N=5e5 | 1.997s | **0.332s** | 6× |
| 瓶子 n=Q=1e5 | 0.675s | **0.330s** | 2× |

编译器也支持 `sc`：机器码把素材指针递给宿主的一个函数指针，宿主调模型、解析、校验，再把文本传回来。**算的归机器码，联网的归宿主。**（编译速度对 `sc` 没意义——模型调用几秒，机器码几微秒。）

---

## 编辑器支持

VS Code 扩展提供 **语法高亮 + 40 多个代码片段 + 右键运行/配置**。

### 安装

**方式一：自己构建**（不需要 npm，纯 Python 打 zip）

```powershell
python tools\build_vsix.py
code --install-extension dist\jolt-0.0.6.vsix
```

**方式二：从 Releases 下载** `jolt-0.0.6.vsix`，直接安装

```powershell
code --install-extension jolt-0.0.6.vsix
```

> 附件里还有一份 `jolt-0.0.6.vsix.zip`，内容相同，适合浏览器把 `.vsix` 当成不可下载类型的情况——解压后再装。

### 有什么

| 功能 | 说明 |
|---|---|
| 语法高亮 | 类型、关键字、六个动词、39 个内建函数、素材种类、`@角色` |
| 代码片段 | `sc` `sce` `scl` `macro` `inc` `mount` `for` `read` `look` `shoot` … |
| 右键运行 | `.jol` 文件右键 → **Run Jolt** |
| 右键配置 | `.jol` 文件右键 → **配置 Jolt 模型** |

扩展源码在 `editors/vscode/`，改完重新 `build_vsix.py` 即可。

---

## 测试

```powershell
python tests\run_tests.py    # 19 个解释器用例
python tools\check_jit.py    # 编译器 vs 解释器逐字节对拍
```

## 文档

| 文档 | 内容 |
|---|---|
| [中文词典](词典/中文词典.md) | 按「想干什么」查：关键字、动词、33 个函数、错误码、术语对照 |
| [速查词典](docs/reference.md) | 一页纸查完类型、语句、动词、错误码 |
| [项目结构](docs/project-layout.md) | 每个文件是干什么的、改什么该动哪个文件 |
| [语言规范](spec/ail-v0.06.md) | 完整设计与语义 |
| [playground.jol](playground.jol) | 47 行可运行示例 |
| [发布说明](.github/release-v0.0.6.md) | v0.0.6 内容与已知限制 |

---

## 路线图

- **M1** 整数子集与原生编译链路 ✅
- **M2** 字符串、列表、哈希表、输入解析 ✅
- **M3** 文件 I/O、目录挂载、宏与头文件 ✅
- **M4** `sc` 接入层 ✅
- **M5** `look` / `shoot` 视觉，`act` 键鼠
- **M6** 标准头文件库（`std/gui`、`std/text`、`std/file`）

---

## 设计原则

1. **代码优先** —— 能用代码算出来的，禁止调模型
2. **类型即契约** —— 输出类型就是 schema，校验由语言负责，不写进提示词
3. **取永远免费，看永远计费** —— `read` / `shoot` 不花 Token，`sc` / `look` 才花
4. **每一步写死在代码里** —— 不做多轮对话，不做自主智能体

---

## 许可

MIT
