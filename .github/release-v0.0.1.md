# Jolt v0.0.1

首个可用版本。

**Jolt —— 唤醒 Deep Sleep 的 AI 流水线脚本语言。**

一行代码 = 一次 AI 调用 + 一个带类型的值。

```ail
sc - "翻译:zh>en" "今天天气很好" -> string english
```

## 本版包含

- **`sc` 调用**：任意 OpenAI 兼容服务，输出按类型校验与强制转换
- **离线 mock**：不配密钥也能端到端跑通，clone 下来五秒看到效果
- **文件能力**：`read` / `put` 读写，`mount_dir` 挂载目录
- **数据结构**：`list` / `map` / `sort` / `count` / `startswith`
- **头文件机制**：`include` + `macro`，能力从库长出来
- **原生编译器**：`joltcc.py` 直接生成 x86-64 机器码（算法子集）
- **VS Code 扩展**：语法高亮、21 个代码片段、右键运行

## 附件说明

| 文件 | 用法 |
|---|---|
| `jolt-0.0.1.vsix` | 直接 `code --install-extension jolt-0.0.1.vsix` |
| `jolt-0.0.1.vsix.zip` | 同一份文件的 zip 备份，解压后再装 |

两者内容完全一致，取其一即可。

## 快速开始

```powershell
git clone https://github.com/JIAJOLOVE/Jolt.git
cd Jolt
$env:Path += ";$PWD"

jolt playground.jol      # 无需密钥，先看效果
jolt setup               # 弹窗配置模型
jolt examples\hello.jol  # 真实调用
```

## 性能

编译器不做解释，直接吐机器码。三道算法真题实测（五次取最小）：

| 题目 | 解释器 | 原生 | 倍数 |
|---|---|---|---|
| 位与子序列 n=1e5 | 11.581s | **0.319s** | 36× |
| 能量宝石 N=5e5 | 1.997s | **0.332s** | 6× |
| 瓶子 n=Q=1e5 | 0.675s | **0.330s** | 2× |

## 已知限制

- Windows 优先：`.cmd` 是主力启动器；其他平台用 `python jolt.py x.jol`
- `look` / `shoot` 视觉、`act` 键鼠：规划中，尚未实现
- `joltcc` 只覆盖算法子集，日常请用解释器
- `len()` 对非 ASCII 字符：编译器算字节，解释器算字符

## 设计原则

1. **代码优先** —— 能用代码算出来的，禁止调模型
2. **类型即契约** —— 输出类型就是 schema，校验由语言负责
3. **取永远免费，看永远计费** —— `read` / `shoot` 不花 Token，`sc` / `look` 才花
4. **每一步写死在代码里** —— 不做多轮对话，不做自主智能体
