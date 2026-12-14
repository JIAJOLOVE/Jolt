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

DEFAULT_NEGATIVE = ("text, letters, words, chinese characters, calligraphy, "
                    "watermark, signature, logo, stamp, ui, screenshot, "
                    "blurry, low quality, jpeg artifacts")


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


_ALIVE = {"t": 0.0, "v": False}


def alive():
    """ComfyUI 是否在线。

    端口未监听时，本机防火墙会丢弃 SYN，要等满超时才报错（实测约 2 秒）。
    所以：超时压到 0.6 秒，并把结果缓存 2 秒，避免每次探测都等一次。
    """
    import time as _t
    now = _t.time()
    if now - _ALIVE["t"] < 2.0:
        return _ALIVE["v"]
    try:
        _get("/system_stats", timeout=0.6)
        v = True
    except Exception:
        v = False
    _ALIVE["t"] = now
    _ALIVE["v"] = v
    return v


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
    wf = workflow(prompt, ckpt, width=width, height=height, seed=seed,
                  steps=steps, negative=negative)
    resp = _post("/prompt", {"prompt": wf, "client_id": pid})
    # ComfyUI 自己分配 prompt_id，client_id 只是我们这边的标记
    real_id = resp.get("prompt_id") or pid
    filename, sub = _wait_image(real_id)

    q = f"/view?filename={urllib.parse.quote(filename)}&subfolder={urllib.parse.quote(sub)}&type=output"
    with urllib.request.urlopen(COMFY + q, timeout=60) as r:
        blob = r.read()
    tmp = target + ".part"
    with open(tmp, "wb") as f:
        f.write(blob)
    os.replace(tmp, target)
    return target

def _upload(path):
    """把本地图片送进 ComfyUI 的 input 目录，返回它用的文件名"""
    import mimetypes
    boundary = "----jolt" + uuid.uuid4().hex
    name = os.path.basename(path)
    with open(path, "rb") as f:
        blob = f.read()
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    body = b""
    body += ("--%s\r\n" % boundary).encode()
    body += ('Content-Disposition: form-data; name="image"; filename="%s"\r\n' % name).encode()
    body += ("Content-Type: %s\r\n\r\n" % ctype).encode()
    body += blob + b"\r\n"
    body += ("--%s\r\n" % boundary).encode()
    body += b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
    body += ("--%s--\r\n" % boundary).encode()
    req = urllib.request.Request(
        COMFY + "/upload/image", data=body, method="POST",
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    with urllib.request.urlopen(req, timeout=60) as r:
        info = json.loads(r.read().decode("utf-8"))
    return info.get("name") or name


def edit(src, prompt, out_dir, denoise=0.6, steps=4, seed=42,
         negative=DEFAULT_NEGATIVE):
    """图生图：保留轮廓，按提示词重画。denoise 越高改得越多（0.3–0.9）。"""
    if not alive():
        raise ComfyDown(START_HINT)

    key = hashlib.sha256(json.dumps(
        [os.path.basename(src), os.path.getsize(src), prompt, denoise, steps, seed],
        ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, key + ".png")
    if os.path.isfile(target) and os.path.getsize(target) > 0:
        return target

    name = _upload(src)
    ckpt = _checkpoint()
    wf = {
        "3": {"class_type": "KSampler", "inputs": {
            "seed": seed, "steps": steps, "cfg": 1.0,
            "sampler_name": "euler_ancestral", "scheduler": "normal",
            "denoise": denoise, "model": ["4", 0], "positive": ["6", 0],
            "negative": ["7", 0], "latent_image": ["11", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "10": {"class_type": "LoadImage", "inputs": {"image": name}},
        "11": {"class_type": "VAEEncode", "inputs": {"pixels": ["10", 0], "vae": ["4", 2]}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "jolt_edit", "images": ["8", 0]}},
    }
    pid = uuid.uuid4().hex
    resp = _post("/prompt", {"prompt": wf, "client_id": pid})
    # 和文生图一样：ComfyUI 自己分配 prompt_id，用返回值轮询，不能用 client_id
    real_id = resp.get("prompt_id") or pid
    filename, sub = _wait_image(real_id)
    q = f"/view?filename={urllib.parse.quote(filename)}&subfolder={urllib.parse.quote(sub)}&type=output"
    with urllib.request.urlopen(COMFY + q, timeout=60) as r:
        blob = r.read()
    tmp = target + ".part"
    with open(tmp, "wb") as f:
        f.write(blob)
    os.replace(tmp, target)
    return target
