# Jolt v0.0.3

从「能跑」到「能天天用」的一版。

命令行、桌面应用、编辑器扩展三条路都通了。

---

## 实测数据

### 一、同一任务，对话式 vs Jolt（真实 API usage）

三个任务各调一次 DeepSeek，读服务端返回的 `prompt_tokens` / `completion_tokens`：

| 任务 | 方式 | 输入 | 输出 | 合计 |
|---|---|---:|---:|---:|
| 翻译一句 | Jolt | 26 | 7 | 33 |
| 翻译一句 | 对话式 | 28 | 6 | 34 |
| 提取关键词 | Jolt | 39 | 11 | 50 |
| 提取关键词 | 对话式 | 42 | 7 | 49 |
| 判断情感 | Jolt | 41 | **1** | 42 |
| 判断情感 | 对话式 | 42 | **32** | 74 |
| **合计** | **Jolt** | **106** | **19** | **125** |
| **合计** | **对话式** | **112** | **45** | **157** |

**输出少 58%**。判断情感那题最典型：Jolt 只要一个数字 `3`（1 token），对话式给了 32 token 的理由。

> 说明：这个对照对对话式**有利**——用的是同一套系统提示词，没算聊天软件自带的系统提示词，也没算后续对话的历史。

### 二、多步流程：历史记录 vs 程序状态

同一套五步任务（关键词 → 情感 → 摘要 → 标题 → 建议）：

| 步骤 | 对话式（每轮重发历史） | Jolt（每步只发自己的素材） |
|---|---:|---:|
| 1 | 47 | 47 |
| 2 | 107 | 43 |
| 3 | 139 | 43 |
| 4 | 194 | 43 |
| 5 | **241** | 43 |
| **输入合计** | **728** | **219** |
| **输出合计** | 78 | 68 |
| **总计** | **806** | **287** |

**2.8 倍**。而且对话式是 O(n²)、Jolt 是 O(n)——步数越多差距越大：

| 步数 | 对话式（估） | Jolt（估） | 倍数 |
|---|---:|---:|---:|
| 5 | 806 | 287 | 2.8× |
| 10 | ~2,900 | ~570 | 5× |
| 20 | ~11,000 | ~1,150 | **~10×** |

省的不是钱（125 token ≈ 0.0002 元），是**确定性**：每一步只看见它该看见的东西。

### 三、编译器性能（五次取最小）

| 题目 | 解释器 | 原生机器码 | 倍数 |
|---|---:|---:|---:|
| 位与子序列 n=1e5 | 11.581s | **0.319s** | **36×** |
| 能量宝石 N=5e5 | 1.997s | **0.332s** | 6× |
| 瓶子 n=Q=1e5 | 0.675s | **0.330s** | 2× |

编译器不解释——直接吐 x86-64 机器码写进可执行内存。

### 四、缓存

同一脚本第二次运行：**0 token**，耗时从 1.29s 降到 0.30s（剩下的是 Python 启动）。

---

## 本版新增

### 桌面应用：Jolt Studio

```powershell
jolt studio
```

零依赖图形界面，一个窗口写完跑完：

- **文件树**（懒加载，只列 `.jol` 和目录）
- **多标签**，未保存的标签带 ●
- **行号**、语法高亮、`Ctrl+N/O/S/W/Enter`
- **输出面板**：正常白色、**警告黄色**、**错误红色**
- **输入框**：给读 stdin 的脚本喂数据
- **状态栏**：当前模型 + 调用次数与 token

桌面上有快捷方式，双击即开，不闪黑框。

### 实时控制窗

```powershell
jolt hud 脚本.jol
```

实时显示：模型、调用次数、输入/输出 token、每次调用的描述符和耗时。命中缓存标「缓存 0」。

### 结果缓存

同素材 + 同描述符 + 同模型 = 直接复用。

### `sc` 能力

- **批量**：`sc - "..." each F[*][*] -> list[string] 结果`
- **自动重试**：输出不符合类型时带原因再问一次
- **裸值传输**：标量直接要结果，不要 JSON 包装
- **错误翻译**：401 → 「API Key 无效」、402 → 「余额不足」、429 → 「太频繁」

### 编译器

字符串库（`join` `split` `replace` `upper` `lower` `trim` `count` `startswith`）、浮点、`sc` 走宿主回调。覆盖从 21/37 提到 31/40。

### 头文件与宏

```ail
include "std/text"
print_block("section", items)
```

`macro` 是语句级展开，无返回值、无调用栈。

---

## 安装

需要 **Python 3.8+**，无第三方依赖。

```powershell
git clone https://github.com/JIAJOLOVE/Jolt.git
cd Jolt
$env:Path += ";$PWD"

jolt playground.jol      # 无需密钥，先看效果
```

### 编辑器扩展

```powershell
# 方式一：自己构建（不需要 npm）
python tools\build_vsix.py
code --install-extension dist\jolt-0.0.3.vsix

# 方式二：从本 Release 下载 jolt-0.0.3.vsix
code --install-extension jolt-0.0.3.vsix
```

---

## 配置模型

### 方式一：图形向导（推荐）

```powershell
jolt setup
```

选预设（OpenAI / DeepSeek / 通义 / Kimi / Ollama）→ 填 API Key → 保存。
写到 `~/.jolt/config.json`，**全局生效**。

也可以右键任意 `.jol` 文件 → **配置 Jolt 模型**。

没有图形环境用终端版：

```powershell
jolt setup --cli
```

### 方式二：VS Code 设置

`Ctrl+,` → 搜 `@ext:jiajolove.jolt`：

| 设置项 | 说明 |
|---|---|
| `Jolt: Api Key` | 密钥 |
| `Jolt: Base Url` | 例如 `https://api.deepseek.com/v1` |
| `Jolt: Model` | 例如 `deepseek-chat` |

只在扩展弹出的终端里生效。

### 方式三：环境变量（CI / 临时覆盖）

```powershell
$env:JOLT_API_KEY  = "sk-..."
$env:JOLT_BASE_URL = "https://api.deepseek.com/v1"
$env:JOLT_MODEL    = "deepseek-chat"
```

### 优先级

```
环境变量  >  项目级 .jol/config.json  >  用户级 ~/.jolt/config.json
```

> ⚠️ **环境变量会覆盖配置文件。** 如果「明明配了却不生效」，先跑 `jolt config`——它会告诉你 key 的来源。

### 检查当前配置

```powershell
jolt config
```

```
配置文件（找到的按顺序覆盖，环境变量最高）：
  [x] C:\Users\你\.jolt\config.json
  [ ] D:\项目\.jol\config.json

状态:     deepseek-chat @ https://api.deepseek.com/v1
API_KEY:  已设置
来源:     配置文件
```

### 没有密钥也能跑

不配 `JOLT_API_KEY` 时自动进入**离线 mock 模式**：按输出类型造确定值，脚本能端到端跑通、测试能断言。

强制离线：`$env:JOLT_MOCK = "1"`

---

## 使用

| 命令 | 用途 |
|---|---|
| `jolt 脚本.jol` | 用解释器跑 |
| `jolt studio` | 打开桌面应用 |
| `jolt hud 脚本.jol` | 带实时控制窗跑 |
| `jolt setup` | 配置模型 |
| `jolt config` | 查看配置与来源 |
| `jolt cache` | 看缓存；`clear` 清空 |
| `python joltcc.py 脚本.jol` | 编译成机器码跑 |
| `--no-cache` | 跳过缓存（任意命令后加） |

### 一个完整例子

```ail
string text = "这家店的汤太咸了，但老板人很好"

sc - "提取关键词" text -> list[string] keys
sc - "判断情感" text -> "positive"|"negative"|"neutral" mood

list[string] top3 = slice(keys, 1, 3)

put - join(top3, " ") to screen
put - mood to screen
put - len(top3) to screen
```

### 缓存

```powershell
jolt 脚本.jol              # 首次调用
jolt 脚本.jol              # 全命中，0 token
jolt 脚本.jol --no-cache   # 跳过缓存
jolt cache                 # 条目与大小
jolt cache clear           # 清空
```

缓存在脚本旁边的 `.jol-cache/`，键 = 素材内容 + 描述符 + 类型 + 模型名的哈希。
**改一个文件重跑，只有那一个文件会重新调模型。**

---

## 常见问题

| 现象 | 原因 | 解决 |
|---|---|---|
| `authentication_error` | Key 无效 | `jolt setup` 重填；`jolt config` 看来源 |
| 改了 key 不生效 | 环境变量覆盖 | `jolt config` 看「来源」那行 |
| `NoneType has no attribute read` | 没有 stdin（pythonw） | 用 `python` 启动，或工作室里点「输入」 |
| `E0304 索引越界` | 输入为空或格式不对 | 先喂输入再运行 |
| `E0903 输出不符合类型` | 模型不听话（已重试一次） | 换个描述符说法 |
| 编译器报「暂不支持」 | enum/list 输出、`each`、非空 map | 用解释器 `jolt` |

---

## 已知限制

- Windows 优先：`.cmd` 是主力启动器
- `look` / `shoot` 视觉、`act` 键鼠：仍是规划中
- 编译器不支持 `sc` 的 enum / list 输出、`each`、非空 `map` 字面量
- `len()` 对非 ASCII：编译器算字节，解释器算字符
- `joltcc` 没有 `float` 的数学函数（`sqrt` `floor` 等）

---

## 设计原则

1. **代码优先** —— 能用代码算出来的，禁止调模型
2. **类型即契约** —— 输出类型就是 schema，校验由语言负责
3. **取永远免费，看永远计费** —— `read` / `shoot` 不花 Token，`sc` / `look` 才花
4. **每一步写死在代码里** —— 不做多轮对话，不做自主智能体
