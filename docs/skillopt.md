# 用 SkillOpt 优化「AI 帮写」的技能文档

> 2026-12-06。结论先说：**评分这一半我们自己做完了**；SkillOpt 那半可以接，但要 `git clone` 装
> editable（pip 装的那个 wheel 里加 env 得改 site-packages）。

---

## 一、为什么搞这个

「AI 帮写」交上来的 `trajectories.jol`，**整份是 JavaScript**：

```
let points = []            ← Jolt 的 let 是作用域块，不是声明
points.push({x: 120})      ← 没有 push，追加是 +=
for (let i = 1; ...)       ← 没有 i++，只有 for i in 1..n
sc(points)                 ← sc 是语句，不是函数调用
```

不是模型笨，是**技能文档（提示词）没管住它**。那之后提示词被手改过一次（补 `//` 注释要求、
`--` 减法、45 个内建清单），但那是凭感觉改的。

[SkillOpt](https://github.com/microsoft/SkillOpt)（微软，MIT，1.96 万星）做的正是这件事：
把技能文档当参数，用「rollout → 反思 → 有界修改 → 留出验证集闸门」去训练它。
**它的前提是有一个可信的评分函数**——这就是我们缺的那一半。

## 二、评分器：`tools/skill_eval.py`

评分不掺人味，两条硬指标：

1. `syntax_ok()` —— Jolt 内建，只解析不执行；写成 JS 立刻 0 分
2. 真跑一遍，输出和任务期望**逐字符**比

任务集在 `tools/skillopt/tasks.jsonl`，8 道纯计算题（不碰模型 API，`JOLT_MOCK=1` 下 0 token）。

```powershell
python tools\skill_eval.py --selftest        # 用自带 ref 程序验证题目本身是对的
python tools\skill_eval.py --candidate 某个.jol   # 给现成代码打分（不调模型）
python tools\skill_eval.py --live --limit 3       # 真调模型（花 token）
```

实测：

| 输入 | 结果 |
|---|---|
| 任务集自带 ref | **8/8**（题目没问题） |
| 大小姐那份 JS 稿 | **0/8**，全部「语法不过」 |
| 正确写出 sort3 的 Jolt 稿 | **1/8**（只有它对应的那题过） |

## 三、成本（按当前提示词估算）

```
单题提示词   594 字符 ≈ 217 token
8 题一轮（含回复）≈ 2,376 token
5 轮（一次训练量级）≈ 11,880 token
```

也就是说**一万多 token 就能跑一轮像样的优化**，不是天价。真正贵的是优化器要多轮反思，
实际按 3–5 倍算。

## 四、接 SkillOpt 的现状（2026-12-06 实测）

| 事项 | 结果 |
|---|---|
| `pip install skillopt` | ✅ 0.2.0 装上了（MIT，Python 3.10+） |
| CLI | ✅ `skillopt-train` / `skillopt-eval` / `skillopt-sleep` 都能 `--help` |
| 后端 | 自带 `qwen_chat`、`claude_chat`、`minimax_chat`、`openai_compatible`——DeepSeek 走 `openai_compatible` |
| 加自己的 benchmark | ⚠️ **卡点**：名字→adapter 的映射是 `scripts/train.py` 里写死的 `_ENV_REGISTRY`，wheel 里没有插件入口 |
| 绕过办法 | `git clone` 后 `pip install -e .`，把 `skillopt/envs/jolt_write/` 放进源码树并注册（契约见 `docs/guide/new-benchmark.md`，约 200 行：dataloader + rollout + adapter + YAML） |

**建议路径**：先用 `tools/skill_eval.py --live` 量出「当前提示词的基线分」，
再决定要不要花那笔钱去接 SkillOpt 做自动优化。
基线都量不出来就训练，等于闭着眼睛调参。

## 五、边界

- 技能文档只改**文字**，不碰解释器/编译器语义（`jolt_skills.BODY`）
- 评分器只认「能解析 + 输出对」，不认「代码漂亮」
- 别用它调编译器：机器码的正确性归 `check_jit.py` 和 `check_encoding.py` 管
