"""对照：同一套 5 步流程，聊天历史 vs 程序状态，各消耗多少 token。

聊天：每轮把之前所有消息重发一遍（input 线性增长）
Jolt：每一步只发这一步需要的素材（input 基本恒定）
"""
import json
import sys
import urllib.request

sys.path.insert(0, r"D:\JIAJOLOVEYUYAN")
import jolt_ai

p = jolt_ai.Provider()
if p.offline:
    print("需要 key")
    sys.exit(1)

CFG = jolt_ai.load_config()
BASE = CFG.get("base_url", "https://api.deepseek.com/v1").rstrip("/")
KEY = CFG.get("api_key", "")
MODEL = CFG.get("model", "deepseek-chat")


def chat(messages):
    body = {"model": MODEL, "messages": messages, "temperature": 0}
    req = urllib.request.Request(
        BASE + "/chat/completions", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + KEY}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        payload = json.loads(r.read().decode())
    u = payload.get("usage") or {}
    return (payload["choices"][0]["message"]["content"],
            int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))


REVIEW = "这家店的汤太咸了，但老板人很好，环境也不错，就是有点贵，下次可能还会来"

# 五个步骤：关键词 → 情感 → 摘要 → 标题 → 改进建议
STEPS = [
    "从下面这段评论里提取关键词，逗号分隔：\n" + REVIEW,
    "判断下面这段话的情感倾向（只回 positive/negative/neutral）：\n" + REVIEW,
    "用一句话总结：\n" + REVIEW,
    "给这篇评论起个标题：\n" + REVIEW,
    "针对评论提一条改进建议：\n" + REVIEW,
]

print("=== 聊天：每轮重发全部历史 ===")
sys_prompt = {"role": "system", "content": "你是一个乐于助人的助手。"}
history = [sys_prompt]
chat_tot = [0, 0]
for i, step in enumerate(STEPS, 1):
    history.append({"role": "user", "content": step})
    reply, pi, po = chat(history)
    history.append({"role": "assistant", "content": reply})
    chat_tot[0] += pi
    chat_tot[1] += po
    print(f"  第{i}步  输入 {pi:>5}  输出 {po:>4}   累计输入 {chat_tot[0]}")

print("\n=== Jolt：每步只发自己的素材 ===")
jolt_tot = [0, 0]
prev = REVIEW
for i, desc in enumerate(["提取关键词,逗号分隔", "判断情感", "一句话总结",
                          "起标题", "改进建议"], 1):
    prompt = jolt_ai.build_prompt(desc, [("wenben", prev)], "string")
    keep = prev
    reply = p.complete(prompt)
    u = dict(jolt_ai.LAST_USAGE)
    pi = int(u.get("prompt_tokens") or 0)
    po = int(u.get("completion_tokens") or 0)
    jolt_tot[0] += pi
    jolt_tot[1] += po
    print(f"  第{i}步  输入 {pi:>5}  输出 {po:>4}   累计输入 {jolt_tot[0]}")
    prev = keep

print(f"\n{'':<8}{'输入':>8}{'输出':>7}{'合计':>8}")
print(f"{'聊天':<8}{chat_tot[0]:>8}{chat_tot[1]:>7}{sum(chat_tot):>8}")
print(f"{'Jolt':<8}{jolt_tot[0]:>8}{jolt_tot[1]:>7}{sum(jolt_tot):>8}")
ratio = sum(chat_tot) / max(sum(jolt_tot), 1)
print(f"\n聊天 / Jolt = {ratio:.1f} 倍")
