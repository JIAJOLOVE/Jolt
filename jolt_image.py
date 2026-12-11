#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地图像生成：调 ComfyUI 的 HTTP API。

设计原则和 sc 一致：
- **缓存**：同一提示词 + 同一参数 = 同一个文件，第二次直接复用，不占显卡
- **明确的错**：ComfyUI 没启动时说清楚怎么启动，不抛一堆栈
- **不猜模型**：checkpoint 名从 ComfyUI 的 /object_info 里读，读不到才用默认
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

COMFY = os.environ.get("JOLT_COMFY_URL", "http://127.0.0.1:8188")
START_HINT = (
    "ComfyUI 没在跑。启动它：\n"
    r"  D:\AI\comfyui\.venv\Scripts\python.exe D:\AI\comfyui\ComfyUI-master\main.py"
)

DEFAULT_NEGATIVE = "blurry, low quality, watermark, text"


class ComfyDown(RuntimeError):
    pass


def _get(path, timeout=10):
    with urllib.request.urlopen(COMFY + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(path, payload, timeout=30):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(COMFY + path, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def alive():
    try:
        _get("/system_stats", timeout=3)
        return True
    except Exception:
        return False


def _checkpoint():
    """从 ComfyUI 读可用的 checkpoint 名，读不到退回 model.safetensors"""
    try:
        info = _get("/object_info/CheckpointLoaderSimple", timeout=10)
        names = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        if names:
            return names[0]
    except Exception:
        pass
    return "model.safetensors"


def workflow(prompt, ckpt, width=1024, height=1024, seed=42, steps=4, cfg=1.0,
             negative=DEFAULT_NEGATIVE, prefix="jolt"):
    return {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": seed, "steps": steps, "cfg": cfg,
            "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": 1,
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
            "latent_image": ["5", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "5": {"class_type": "EmptyLatentImage",
              "inputs": {"width": width, "height": height, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode",
              "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode",
              "inputs": {"text": negative, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage",
              "inputs": {"filename_prefix": prefix, "images": ["8", 0]}},
    }


def _wait_image(prompt_id, timeout=300):
    """轮询 history，拿到输出图片的文件名"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            h = _get(f"/history/{prompt_id}", timeout=10)
        except Exception:
            h = {}
        item = h.get(prompt_id)
        if item:
            status = item.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError("ComfyUI 执行失败：" + str(status.get("messages"))[:200])
            for node in item.get("outputs", {}).values():
                for img in node.get("images", []):
                    return img["filename"], img.get("subfolder", "")
        time.sleep(0.4)
    raise RuntimeError("ComfyUI 出图超时（%d 秒）" % timeout)


def generate(prompt, out_dir, width=1024, height=1024, seed=42, steps=4,
             negative=DEFAULT_NEGATIVE):
    """出图并返回路径。同提示词 + 同参数命中缓存则不生成。"""
    if not alive():
        raise ComfyDown(START_HINT)

    key = hashlib.sha256(json.dumps(
        [prompt, width, height, seed, steps, negative], ensure_ascii=False,
        sort_keys=True).encode("utf-8")).hexdigest()[:16]

    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, key + ".png")
    if os.path.isfile(target) and os.path.getsize(target) > 0:
        return target

    ckpt = _checkpoint()
    pid = uuid.uuid4().hex
    _post("/prompt", {"prompt": workflow(prompt, ckpt, width, height, seed, steps, negative),
                      "client_id": pid})
    filename, sub = _wait_image(pid)

    q = f"/view?filename={urllib.parse.quote(filename)}&subfolder={urllib.parse.quote(sub)}&type=output"
    with urllib.request.urlopen(COMFY + q, timeout=60) as r:
        blob = r.read()
    tmp = target + ".part"
    with open(tmp, "wb") as f:
        f.write(blob)
    os.replace(tmp, target)
    return target
