#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jolt 的模型接入层。

配置全部走环境变量，脚本本身不含任何密钥：

    JOLT_API_KEY    必填，没有就走离线 mock
    JOLT_BASE_URL   默认 https://api.openai.com/v1（任何 OpenAI 兼容服务都行）
    JOLT_MODEL      默认 gpt-4o-mini
    JOLT_MOCK=1     强制离线，即使有 key

离线模式不是「什么都不做」——它按输出类型造一个确定的值，
让脚本能端到端跑通、测试能断言。
"""
import json
import os
import urllib.error
import urllib.request

SYSTEM = (
    "你是一个被脚本调用的函数，不是聊天助手。\n"
    "只输出一个 JSON 对象，形如 {\"value\": ...}，不要任何解释、不要代码围栏。\n"
    "value 必须严格符合调用方给出的类型要求。"
)


def config_paths():
    """从低到高：用户级 → 项目级"""
    return [
        os.path.join(os.path.expanduser("~"), ".jolt", "config.json"),
        os.path.join(os.getcwd(), ".jol", "config.json"),
    ]


def user_config_path():
    return config_paths()[0]


def load_config():
    """环境变量 > 项目级 .jol/config.json > 用户级 ~/.jolt/config.json"""
    cfg = {}
    for p in config_paths():
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update({k: v for k, v in data.items() if v})
        except (OSError, ValueError):
            pass
    for env, key in (("JOLT_API_KEY", "api_key"),
                     ("JOLT_BASE_URL", "base_url"),
                     ("JOLT_MODEL", "model")):
        v = os.environ.get(env, "").strip()
        if v:
            cfg[key] = v
    return cfg


class Provider:
    def __init__(self):
        cfg = load_config()
        self.base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        self.key = (cfg.get("api_key") or "").strip()
        self.model = cfg.get("model") or "gpt-4o-mini"
        self.force_mock = os.environ.get("JOLT_MOCK") == "1"
        self.offline = self.force_mock or not self.key

    def describe(self):
        if self.offline:
            return "offline-mock"
        return f"{self.model} @ {self.base}"

    def complete(self, user_prompt, schema_hint):
        """返回模型输出的原始文本；离线时返回 None"""
        if self.offline:
            return None
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0,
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
            detail = ex.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"接口返回 {ex.code}: {detail}") from None
        except urllib.error.URLError as ex:
            raise RuntimeError(f"连不上 {self.base}: {ex.reason}") from None
        return payload["choices"][0]["message"]["content"]


def mock_value(typ, desc):
    """离线模式按类型造一个确定值"""
    if isinstance(typ, tuple) and typ[0] == "enum":
        return typ[1][0]
    if isinstance(typ, tuple) and typ[0] == "list":
        return []
    if typ == "int":
        return 0
    if typ == "float":
        return 0.0
    if typ == "bool":
        return False
    return "[mock]"


def type_hint(typ):
    if isinstance(typ, tuple) and typ[0] == "enum":
        return "必须是以下之一：" + " | ".join(json.dumps(v) for v in typ[1])
    if isinstance(typ, tuple) and typ[0] == "list":
        return f"字符串数组，形如 [\"...\", \"...\"]，元素类型 {typ[1]}"
    return {
        "string": "字符串",
        "int": "整数",
        "float": "数字",
        "bool": "true 或 false",
    }.get(typ, "字符串")


def build_prompt(desc, materials, typ):
    parts = []
    if desc:
        parts.append("任务：" + desc)
    else:
        parts.append("任务：处理下面的素材")
    for i, (kind, text) in enumerate(materials, 1):
        label = f"素材{i}"
        if kind:
            label += f"（{kind}）"
        parts.append(f"\n【{label}】\n{text}")
    parts.append(f"\n【输出要求】{type_hint(typ)}")
    return "\n".join(parts)


def parse_reply(raw, typ):
    """从模型回复里取出 value 并校验类型"""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError(f"模型没有返回 JSON: {text[:120]!r}") from None
        obj = json.loads(text[start:end + 1])
    if not isinstance(obj, dict) or "value" not in obj:
        raise ValueError("模型返回的 JSON 缺少 value 字段")
    return coerce(obj["value"], typ)


def coerce(value, typ):
    if isinstance(typ, tuple) and typ[0] == "enum":
        if not isinstance(value, str) or value not in typ[1]:
            raise ValueError(f"取值 {value!r} 不在允许集合 {typ[1]} 内")
        return value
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
