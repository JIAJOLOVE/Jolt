#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给「AI 帮写」的技能文档打分：同样的提示词，能不能让模型写出**能跑的 Jolt**。

这是任何文本优化循环（微软 SkillOpt、或我们自己的）都缺的那一半：一个**可信的奖励信号**。
评分不掺人味：`syntax_ok` 过不去就是 0，跑出来的输出和任务期望不一致就是 0。

三种用法：

    python tools/skill_eval.py --selftest
        # 用任务集自带的 ref 程序跑一遍：验证**题目本身**是对的（不调模型、0 token）

    python tools/skill_eval.py --candidate tools/skillopt/fixtures/js_draft.jol
        # 给一份现成代码打分（不调模型）：大小姐那份 JS 应该是 0 分

    python tools/skill_eval.py --live --limit 3
        # 真调模型：按当前技能文档让模型写，再逐题评分（花 token）

    python tools/skill_eval.py --live --model 某配置名
        # 用某个模型配置（同 sc 的 let @别名 那套）
"""

import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import jolt          # noqa: E402
import jolt_skills   # noqa: E402

TASKS = os.path.join(ROOT, "tools", "skillopt", "tasks.jsonl")
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", JOLT_MOCK="1")


def load_tasks():
    with open(TASKS, encoding="utf-8-sig") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def run_code(src, stdin_text=""):
    """跑一段 Jolt 代码，返回 (退出码, stdout, stderr)"""
    fd, path = tempfile.mkstemp(suffix=".jol")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(src)
        p = subprocess.run([sys.executable, "-X", "utf8", "jolt.py", path],
                           capture_output=True, cwd=ROOT, env=ENV,
                           input=stdin_text.encode("utf-8"), timeout=60)
        return (p.returncode,
                p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
                p.stderr.decode("utf-8", "replace"))
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def syntax_ok(src):
    try:
        jolt.Parser(src, "candidate.jol").program()
        return True
    except Exception:
        return False


def strip_fence(code):
    """模型爱把代码包在 ``` 里，先撕掉"""
    t = code.strip()
    if t.startswith("```"):
        lines = t.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines)
    return t.strip()


def score_one(task, src):
    """返回 (是否通过, 原因)"""
    if not syntax_ok(src):
        return False, "语法不过（多半又写成 JS 了）"
    rc, out, err = run_code(src, task.get("stdin", ""))
    if rc != 0:
        first = (err.strip().splitlines() or [""])[0]
        return False, f"跑挂了：{first[:60]}"
    got = out.strip()
    want = task["expected"].strip()
    if got != want:
        return False, f"输出不对：要 {want!r}，给 {got!r}"
    return True, "ok"


def selftest(tasks):
    print("=== 自检：任务集自带的 ref 程序应该全过 ===")
    bad = 0
    for t in tasks:
        ok, why = score_one(t, t["ref"])
        print(f"{'ok  ' if ok else 'FAIL'} {t['id']:<10} {why if not ok else ''}")
        bad += 0 if ok else 1
    print(f"\n{len(tasks) - bad}/{len(tasks)} 通过")
    return 0 if bad == 0 else 1


def run_candidate(tasks, path):
    with open(path, encoding="utf-8-sig") as fh:
        src = fh.read()
    print(f"=== 给 {os.path.basename(path)} 打分 ===")
    passed = 0
    for t in tasks:
        ok, why = score_one(t, src)
        passed += 1 if ok else 0
        print(f"{'ok  ' if ok else 'fail'} {t['id']:<10} {'' if ok else why}")
    print(f"\n{passed}/{len(tasks)} 通过")
    return 0


def run_live(tasks, limit, model):
    import jolt_ai
    from jolt_studio import BUILTINS

    provider = jolt_ai.Provider(model) if model else jolt_ai.Provider()
    picked = tasks[:limit]
    print(f"=== 真调模型（{len(picked)} 题，模型 {provider.model} / {provider.describe()}） ===")
    passed, tokens = 0, 0
    for t in picked:
        prompt = jolt_skills.write_prompt(t["ask"], BUILTINS)
        tokens += jolt.est_tokens(prompt) + 60
        raw = provider.complete(prompt) or ""
        src = strip_fence(raw)
        ok, why = score_one(t, src)
        passed += 1 if ok else 0
        print(f"{'ok  ' if ok else 'fail'} {t['id']:<10} {why if not ok else ''}")
    n = len(picked)
    print(f"\n{passed}/{n} 通过，约 {tokens} token")
    print(f"照这个比例，{len(tasks)} 题一轮约 {int(tokens / max(1, n) * len(tasks))} token")
    return 0


def main(argv):
    tasks = load_tasks()
    if "--selftest" in argv:
        return selftest(tasks)
    if "--candidate" in argv:
        return run_candidate(tasks, argv[argv.index("--candidate") + 1])
    if "--live" in argv:
        limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else len(tasks)
        model = argv[argv.index("--model") + 1] if "--model" in argv else None
        return run_live(tasks, limit, model)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
