#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt 的模型接入层。

省钱三条：
  1. 标量出裸值——不要 JSON 包装，`1` 比 `{"value": true}` 少四个 token
  2. 枚举出编号——`2` 比 `"negative"` 少两个 token，还不会被引号搞坏
  3. 失败重试一次——模型不听话不该让脚本崩

配置全部走环境变量或 ~/.jolt/config.json，脚本本身不含任何密钥：

    JOLT_API_KEY    必填，没有就走离线 mock
    JOLT_BASE_URL   默认 https://api.openai.com/v1（任何 OpenAI 兼容服务都行）
    JOLT_MODEL      默认 gpt-4o-mini
    JOLT_MOCK=1     强制离线
"""
import json
import os
import re
import urllib.error
import urllib.request

SYSTEM = "只输出结果本身，不要解释。"

# 最近一次调用的用量，给控制窗读
LAST_USAGE = {}


def explain_http_error(code, body):
    """把服务商返回的 JSON 报错翻成人话"""
    msg, code_s = "", ""
    try:
        obj = json.loads(body)
        err = obj.get("error") if isinstance(obj.get("error"), dict) else obj
        msg = str(err.get("message") or "")
        code_s = str(err.get("code") or err.get("type") or "")
    except Exception:
        msg = body.strip()[:160]

    hints = {
        400: "请求格式有问题，检查模型名和参数",
        401: "API Key 无效或已过期——用 jolt setup 重新填",
        402: "账户余额不足，去服务商后台充值",
        403: "没有权限用这个模型，检查账号或模型名",
        404: "Base URL 或模型名不对",
        429: "请求太频繁或超出配额，稍等再试",
        500: "服务端错误，稍后重试",
        503: "服务暂时不可用，稍后重试",
    }
    head = f"HTTP {code}"
    if code_s:
        head += f" {code_s}"
    if msg and msg not in code_s:
        head += f"：{msg}"
    hint = hints.get(code, "")
    return head + (f"\n  → {hint}" if hint else "")


def config_paths():
    """从低到高：用户级 → 项目级"""
    return [
        os.path.join(os.path.expanduser("~"), ".jolt", "config.json"),
        os.path.join(os.getcwd(), ".jol", "config.json"),
    ]


def _merge_profiles(cfg):
    """把单个配置或旧的扁平格式统一成 profiles 结构"""
    if isinstance(cfg.get("profiles"), dict) and cfg["profiles"]:
        profiles = cfg["profiles"]
        active = cfg.get("active") or next(iter(profiles))
        return profiles, active
    # 旧格式：{api_key, base_url, model}
    flat = {k: cfg.get(k, "") for k in ("api_key", "base_url", "model")}
    if any(flat.values()):
        return {"默认": flat}, "默认"
    return {}, ""


def load_profiles():
    """读所有已配模型 + 当前选中的那个"""
    merged_profiles, active = {}, ""
    for p in config_paths():
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(cfg, dict):
            continue
        profs, act = _merge_profiles(cfg)
        if profs:
            merged_profiles.update(profs)
            active = act or active
    return merged_profiles, active


def save_profiles(profiles, active):
    path = config_paths()[0]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"active": active, "profiles": profiles}, f,
                  ensure_ascii=False, indent=2)
    return path


def load_config():
    """环境变量 > 项目级 > 用户级；返回当前选中模型的那一份"""
    profiles, active = load_profiles()
    cfg = dict(profiles.get(active, {})) if active else {}
    for env, key in (("JOLT_API_KEY", "api_key"),
                     ("JOLT_BASE_URL", "base_url"),
                     ("JOLT_MODEL", "model")):
        v = os.environ.get(env, "").strip()
        if v:
            cfg[key] = v
    return cfg


class Provider:
    def __init__(self, profile=None):
        self.force_mock = os.environ.get("JOLT_MOCK") == "1"
        if profile:
            profiles, _ = load_profiles()
            base_cfg = dict(profiles.get(profile, {}))
            if not base_cfg:
                if self.force_mock:
                    # 离线模式不会真的调模型，别名指向的配置存不存在无关紧要。
                    # 这样测试和 --dry-run 不受本机配置影响（CI 上没有配置文件）。
                    base_cfg = {}
                else:
                    raise RuntimeError(
                        f'没有名为 {profile} 的模型配置，用 jolt setup 添加')
            cfg = base_cfg
        else:
            cfg = load_config()
        self.profile = profile or ""
        self.base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        self.key = (cfg.get("api_key") or "").strip()
        self.model = cfg.get("model") or "gpt-4o-mini"
        self.offline = self.force_mock or not self.key

    def describe(self):
        if self.offline:
            return "offline-mock"
        return f"{self.model} @ {self.base}"

    def complete(self, user_prompt, temperature=0):
        """返回模型输出的原始文本；离线时返回 None"""
        if self.offline:
            return None
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": 1024,
        }
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            self.base + "/chat/completions",
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.key,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as ex:
            body = ex.read().decode("utf-8", "replace")
            raise RuntimeError(explain_http_error(ex.code, body)) from None
        except urllib.error.URLError as ex:
            raise RuntimeError(f"连不上 {self.base}: {ex.reason}") from None
        LAST_USAGE.clear()
        LAST_USAGE.update(payload.get("usage") or {})
        text = payload["choices"][0]["message"]["content"] or ""
        if not text.strip():
            # 思考模型（qwen3 之类）会把整个预算花在推理上，答案一个字都没开始就被截断。
            # 实测过一次：79 秒、1024 token 全用于思考、正文空串。
            # 静默返回空串会让上层判「输出不合法」然后重试，再烧一次 token——所以这里说话。
            used = (payload.get("usage") or {}).get("completion_tokens") or 0
            raise RuntimeError(
                f"模型返回空正文（思考用掉 {used} token，顶到 max_tokens={body['max_tokens']}）——"
                "这是思考模型的常见情况。换非思考模型，或在提示词末尾加 /no_think。")
        return text


    def complete_vision(self, user_prompt, image_b64, mime="image/png"):
        """看图：图片按 data URL 塞进多模态消息"""
        if self.offline:
            return None
        content = [
            {"type": "text", "text": user_prompt},
            {"type": "image_url",
             "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
        ]
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": content},
            ],
            "temperature": 0,
            "max_tokens": 1024,
        }
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            self.base + "/chat/completions", data=data,
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self.key}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as ex:
            body_txt = ex.read().decode("utf-8", "replace")
            raise RuntimeError(explain_http_error(ex.code, body_txt)) from None
        except urllib.error.URLError as ex:
            raise RuntimeError(f"连不上 {self.base}: {ex.reason}") from None
        LAST_USAGE.clear()
        LAST_USAGE.update(payload.get("usage") or {})
        return payload["choices"][0]["message"]["content"]


def mock_value(typ, desc):
    """离线模式按类型造一个确定值"""
    if isinstance(typ, tuple) and typ[0] == "enum":
        return typ[1][0]
    if isinstance(typ, tuple) and typ[0] == "list":
        return []
    if isinstance(typ, tuple) and typ[0] == "object":
        return {n: mock_value(ft, desc) for n, ft in typ[1]}
    if typ == "int":
        return 0
    if typ == "float":
        return 0.0
    if typ == "bool":
        return False
    return "[mock]"


def _hint_name(typ):
    if isinstance(typ, tuple):
        if typ[0] == "object":
            if [n for n, _ in typ[1]] == ["x", "y"]:
                return '{"x": 整数, "y": 整数}'
            inner = ", ".join(f'"{n}": {_hint_name(ft)}' for n, ft in typ[1])
            return "{" + inner + "}"
        if typ[0] == "list":
            return f"[{_hint_name(typ[1])}, ...]"
        if typ[0] == "enum":
            return " | ".join(json.dumps(v) for v in typ[1])
    return {"string": "字符串", "int": "整数", "float": "数字",
            "bool": "true 或 false"}.get(typ, "值")


def type_hint(typ):
    if isinstance(typ, tuple) and typ[0] == "enum":
        picks = " ".join(f"{i}={v}" for i, v in enumerate(typ[1], 1))
        return picks
    if isinstance(typ, tuple) and typ[0] == "list":
        return f"JSON 数组，元素 {_hint_name(typ[1])}"
    if isinstance(typ, tuple) and typ[0] == "object":
        inner = ", ".join(f'"{n}": {_hint_name(ft)}' for n, ft in typ[1])
        return "只输出 JSON 对象 {" + inner + "}"
    return {
        "string": "文本",
        "int": "整数",
        "float": "数字",
        "bool": "0 或 1",
    }.get(typ, "结果")


# 提示词模板版本：改了 build_prompt / build_batch_prompt 的结构就 +1，
# 否则旧缓存会把新模板的效果盖住（缓存键只含素材+描述符+模型）。
PROMPT_VERSION = 2

def build_prompt(desc, materials, typ):
    parts = [desc or "处理素材"]
    for kind, text in materials:
        parts.append(f"\n{text}")
    parts.append("\n→ " + type_hint(typ))
    return "\n".join(parts)


def build_batch_prompt(desc, items, elem_type):
    """批量：一次请求处理 N 份素材，返回等长数组"""
    n = len(items)
    parts = [f"任务：{desc or '处理下面的素材'}",
             f"共 {n} 份素材，逐份处理，按顺序输出长度为 {n} 的 JSON 数组。"]
    for i, (kind, text) in enumerate(items, 1):
        label = f"{i}" + (f"（{kind}）" if kind else "")
        parts.append(f"【{label}】\n{text}")
    parts.append(f"【输出】只输出一个 JSON 数组，恰好 {n} 个元素，"
                 f"元素类型 {elem_type}，不要包在对象里")
    return "\n".join(parts)


def _strip_fence(text):
    text = text.strip()
    if text.startswith("```"):
        parts = text.split("```")
        if len(parts) >= 2:
            body = parts[1]
            if "\n" in body:
                body = body.split("\n", 1)[1]
            text = body.strip()
    return text


_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

_TRUE_PREFIX = ("是", "对", "真", "有", "可以", "能", "需要", "true", "yes", "1")
_FALSE_PREFIX = ("否", "不", "错", "假", "无", "没", "false", "no", "0")


def parse_reply(raw, typ):
    """从模型回复里取出值并校验；尽量宽容，但绝不放行错类型"""
    text = _strip_fence(raw)

    if isinstance(typ, tuple) and typ[0] == "enum":
        vals = typ[1]
        # "2" / "第二个" / "二" / "第 3 个" 都算
        m = re.search(r"第?\s*(\d+)", text) or re.search(r"第\s*([一二两三四五六七八九十])", text)
        if m:
            g = m.group(1)
            i = int(g) if g.isdigit() else _CN_NUM.get(g, 0)
            if 1 <= i <= len(vals):
                return vals[i - 1]
        m = re.search(r"([一二两三四五六七八九十])", text)
        if m:
            i = _CN_NUM[m.group(1)]
            if 1 <= i <= len(vals):
                return vals[i - 1]
        for v in vals:
            if v in text:
                return v
        raise ValueError(f"期望编号 1..{len(vals)}，得到 {text[:60]!r}")

    if isinstance(typ, tuple) and typ[0] == "object":
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            a, b = text.find("{"), text.rfind("}")
            if a < 0 or b <= a:
                raise ValueError(f"期望 JSON 对象，得到 {text[:60]!r}") from None
            obj = json.loads(text[a:b + 1])
        if not isinstance(obj, dict):
            raise ValueError(f"期望对象，得到 {type(obj).__name__}")
        return coerce(obj, typ)

    if isinstance(typ, tuple) and typ[0] == "list":
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            a, b = text.find("["), text.rfind("]")
            if a < 0 or b <= a:
                raise ValueError(f"期望 JSON 数组，得到 {text[:60]!r}") from None
            obj = json.loads(text[a:b + 1])
        if not isinstance(obj, list):
            raise ValueError(f"期望数组，得到 {type(obj).__name__}")
        return [coerce(v, typ[1]) for v in obj]

    if typ == "bool":
        # 中文模型常答「是的。」「不是」「可以」「有帮助」，只认 0/1 会白白多调一次
        t = text.strip().strip("。.!！？?…~ ").lower()
        if t in ("1", "true", "yes", "是", "对"):
            return True
        if t in ("0", "false", "no", "否", "错"):
            return False
        for p in _TRUE_PREFIX:
            if t.startswith(p):
                return True
        for p in _FALSE_PREFIX:
            if t.startswith(p):
                return False
        m = re.match(r"^([01])", t)
        if m:
            return m.group(1) == "1"
        raise ValueError(f"期望 0 或 1，得到 {text[:40]!r}")

    if typ == "int":
        m = re.search(r"-?\d+", text)
        if not m:
            raise ValueError(f"期望整数，得到 {text[:40]!r}")
        return int(m.group())

    if typ == "float":
        m = re.search(r"-?\d+(?:\.\d+)?", text)
        if not m:
            raise ValueError(f"期望数字，得到 {text[:40]!r}")
        return float(m.group())

    return text


def coerce(value, typ):
    """结构化类型内部的元素校验"""
    if isinstance(typ, tuple) and typ[0] == "enum":
        if isinstance(value, int) and 1 <= value <= len(typ[1]):
            return typ[1][value - 1]
        if not isinstance(value, str) or value not in typ[1]:
            raise ValueError(f"取值 {value!r} 不在允许集合 {typ[1]} 内")
        return value
    if isinstance(typ, tuple) and typ[0] == "object":
        if not isinstance(value, dict):
            raise ValueError(f"期望对象，模型给了 {type(value).__name__}")
        out = {}
        for name, ft in typ[1]:
            if name not in value:
                raise ValueError(f"缺少字段 {name}")
            out[name] = coerce(value[name], ft)
        return out
    if isinstance(typ, tuple) and typ[0] == "list":
        if not isinstance(value, list):
            raise ValueError(f"期望数组，模型给了 {type(value).__name__}")
        return [coerce(v, typ[1]) for v in value]
    if typ == "string":
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)
    if typ == "int":
        if isinstance(value, bool):
            raise ValueError("期望整数，模型给了布尔")
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            try:
                return int(value.strip())
            except ValueError:
                pass
        raise ValueError(f"期望整数，模型给了 {value!r}")
    if typ == "float":
        if isinstance(value, bool):
            raise ValueError("期望数字，模型给了布尔")
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                pass
        raise ValueError(f"期望数字，模型给了 {value!r}")
    if typ == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        raise ValueError(f"期望布尔，模型给了 {value!r}")
    return value
