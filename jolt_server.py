#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""jolt serve —— 把 Jolt 脚本包成可交互的本地应用。

只做三件事：
  1. 把目录里的静态文件送出去（界面.html / 皮肤 / 图片）
  2. POST /api/run  → 跑一个 .jol 脚本，把参数传进去，收 stdout
  3. POST /api/probe → 告诉前端「模型能用吗、能出图吗」

不引入任何框架，标准库 http.server。默认只绑 127.0.0.1。
"""
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
JOLT_PY = os.path.join(HERE, "jolt.py")

ROOT = os.getcwd()
PORT = 8766
LOCK = threading.Lock()

# 窗口心跳：页面每几秒 ping 一次，断流就认为窗口关了
HEART = {"last": 0.0, "seen": False, "enabled": False, "grace": 10.0}

CARD_PREFIXES = ("bg-", "icon-", "txt-")


def safe_join(root, rel):
    """把相对路径钉死在 root 里面，防目录穿越。"""
    p = os.path.normpath(os.path.join(root, rel.replace("\\", "/")))
    root_n = os.path.normpath(root)
    if p != root_n and not p.startswith(root_n + os.sep):
        return None
    return p


SKIP_DIRS = {".jol-cache", ".git", "__pycache__", "node_modules", "runtime"}


def snapshot(root):
    """整个根目录的 文件 -> 修改时间，用来算本次产出/改动了什么。"""
    seen = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            try:
                seen[fp] = os.path.getmtime(fp)
            except OSError:
                pass
    return seen


class Handler(BaseHTTPRequestHandler):
    server_version = "JoltServe/1.0"

    def log_message(self, fmt, *args):
        if os.environ.get("JOLT_SERVE_VERBOSE"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ---------- 工具 ----------
    def send_bytes(self, data, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_json(self, obj, code=200):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8", code)

    MAX_BODY = 32 * 1024 * 1024   # 32 MB，够放 base64 图片

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        if n > self.MAX_BODY:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    # ---------- GET ----------
    def do_GET(self):
        import urllib.parse as _up
        # 浏览器会把中文文件名百分号编码，必须先解码再找文件
        path = _up.unquote(self.path.split("?")[0])
        if path in ("/", "/index.html"):
            for name in ("界面.html", "index.html"):
                p = os.path.join(ROOT, name)
                if os.path.isfile(p):
                    with open(p, "rb") as f:
                        return self.send_bytes(f.read(), "text/html; charset=utf-8")
            return self.send_bytes("no 界面.html".encode("utf-8"), "text/plain; charset=utf-8", 404)

        if path == "/assets/skin.css":
            return self.send_bytes(self.skin_css().encode("utf-8"),
                                   "text/css; charset=utf-8")

        if path == "/api/probe":
            return self.send_json(self.probe())

        if path.startswith("/api/store"):
            qs = self.path.split("?", 1)[1] if "?" in self.path else ""
            ns = ""
            for part in qs.split("&"):
                if part.startswith("ns="):
                    import urllib.parse as _up
                    ns = _up.unquote(part[3:])
            return self.send_json(self.store_read(ns))

        if path == "/api/models":
            return self.send_json(self.list_models())

        if path == "/api/images":
            return self.send_json({"ok": True, "images": self.list_images()})

        if path == "/api/scripts":
            return self.send_json({"ok": True, "scripts": self.list_scripts()})

        if path.startswith("/outputs/"):
            name = path[len("/outputs/"):]
            for sub in ("成品", "图片", "outputs"):
                cand = safe_join(ROOT, sub + "/" + name)
                if cand and os.path.isfile(cand):
                    ctype = mimetypes.guess_type(cand)[0] or "application/octet-stream"
                    with open(cand, "rb") as f:
                        return self.send_bytes(f.read(), ctype)
            return self.send_bytes("not found".encode("utf-8"),
                                   "text/plain; charset=utf-8", 404)

        p = safe_join(ROOT, path.lstrip("/"))
        if p and os.path.isfile(p):
            ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
            with open(p, "rb") as f:
                return self.send_bytes(f.read(), ctype)
        return self.send_bytes("not found".encode("utf-8"), "text/plain; charset=utf-8", 404)

    # ---------- POST ----------
    def do_POST(self):
        path = self.path.split("?")[0]

        # 只接受本机页面发来的 JSON。防止其它网页借浏览器触发 /api/shutdown 之类。
        origin = (self.headers.get("Origin") or "").strip()
        if origin and not origin.startswith(("http://127.0.0.1", "http://localhost")):
            return self.send_json({"ok": False, "error": "来源不允许"}, 403)
        if path != "/api/ping":
            ctype = (self.headers.get("Content-Type") or "").lower()
            if "application/json" not in ctype:
                return self.send_json({"ok": False, "error": "需要 application/json"}, 415)
            if int(self.headers.get("Content-Length") or 0) > self.MAX_BODY:
                return self.send_json({"ok": False, "error": "请求体过大"}, 413)

        if path == "/api/ping":
            HEART["last"] = time.time()
            HEART["seen"] = True
            return self.send_json({"ok": True})
        if path == "/api/shutdown":
            self.send_json({"ok": True})
            threading.Timer(0.4, self.server.shutdown).start()
            return
        if path == "/api/store":
            return self.send_json(self.store_write(self.read_json()))

        if path == "/api/save":
            return self.send_json(self.save_upload(self.read_json()))
        if path == "/api/run":
            return self.send_json(self.run_script(self.read_json()))
        if path == "/api/probe":
            return self.send_json(self.probe())
        return self.send_json({"ok": False, "error": "未知接口"}, 404)

    # ---------- 动态皮肤 ----------
    def skin_css(self):
        """按 assets/skin/ 里实际存在的图片生成规则，再追加操作者手写的 skin.css。

        好处：放图即生效，不需要在 CSS 里取消注释 —— CSS 判断不了文件在不在，
        这里由服务端来判断。
        """
        skin = os.path.join(ROOT, "assets", "skin")
        out = ["/* 由 Jolt 服务自动生成：按 assets/skin/ 里的图片生成，请勿手改本段 */"]

        out.append("""
.hubcard{position:relative;overflow:hidden}
.hubcard::before{content:"";position:absolute;inset:0;background-size:cover;
  background-position:center;opacity:.30;pointer-events:none;
  border-radius:inherit;z-index:0}
.hubcard>*{position:relative;z-index:1}
""")

        def has(name):
            fp = os.path.join(skin, name)
            return os.path.isfile(fp) and os.path.getsize(fp) > 0

        # 模式名从 assets/skin/ 里的图片名自动推导（bg-<mode>.png 等），不写死业务名
        modes = []
        if os.path.isdir(skin):
            for fn in os.listdir(skin):
                low = fn.lower()
                for pre in CARD_PREFIXES:
                    if low.startswith(pre) and low.endswith(".png"):
                        m = fn[len(pre):-4]
                        if m and m not in modes:
                            modes.append(m)
        for mode in sorted(modes):
            if has("bg-%s.png" % mode):
                out.append('.hubcard[data-mode="%s"]::before'
                           '{background-image:url("skin/bg-%s.png")}' % (mode, mode))

            if has("icon-%s.png" % mode):
                out.append('.hubcard[data-mode="%s"] .hi svg{display:none}' % mode)
                out.append('.hubcard[data-mode="%s"] .hi'
                           '{background-image:url("skin/icon-%s.png");'
                           'background-size:contain;background-repeat:no-repeat;'
                           'background-position:center}' % (mode, mode))

            if has("txt-%s.png" % mode):
                # 整张卡交给图片：卡内元素全部隐藏，图片铺在卡上
                out.append('.hubcard[data-mode="%s"] > *{display:none}' % mode)
                out.append('.hubcard[data-mode="%s"]'
                           '{min-height:200px;background-image:url("skin/txt-%s.png");'
                           'background-size:contain;background-repeat:no-repeat;'
                           'background-position:center}' % (mode, mode))
                out.append('/* %s：整张卡已由 txt-%s.png 接管 */' % (label, mode))

        user = os.path.join(ROOT, "assets", "skin.css")
        if os.path.isfile(user):
            try:
                with open(user, encoding="utf-8") as f:
                    out.append("\n/* ===== 以下来自 assets\\skin.css（操作者手写） ===== */")
                    out.append(f.read())
            except Exception:
                pass
        return "\n".join(out)

    # ---------- 能力探测 ----------
    def probe(self):
        info = {"ok": True, "can_ai": False, "can_gen": False,
                "provider": "", "model": ""}
        try:
            sys.path.insert(0, HERE)
            import jolt_ai
            p = jolt_ai.Provider()
            info["can_ai"] = bool(p.key) and not p.offline
            info["provider"] = getattr(p, "name", "") or getattr(p, "profile", "")
            info["model"] = getattr(p, "model", "")
        except Exception as ex:
            info["ai_error"] = str(ex)
        try:
            import jolt_image
            info["can_gen"] = bool(jolt_image.alive())
        except Exception as ex:
            info["gen_error"] = str(ex)
        return info

    def save_upload(self, payload):
        """data URL 落盘到 成品/，返回相对路径。"""
        data = payload.get("data") or ""
        if not data.startswith("data:"):
            return {"ok": False, "error": "不是 data URL"}
        try:
            head, b64 = data.split(",", 1)
            ext = ".png"
            if "jpeg" in head or "jpg" in head:
                ext = ".jpg"
            elif "webp" in head:
                ext = ".webp"
            import base64 as _b64
            import hashlib as _hl
            blob = _b64.b64decode(b64)
            name = _hl.sha256(blob).hexdigest()[:12] + ext
            d = os.path.join(ROOT, "成品")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, name), "wb") as f:
                f.write(blob)
            return {"ok": True, "path": "成品/" + name, "name": name}
        except Exception as ex:
            return {"ok": False, "error": "保存失败：" + str(ex)}

    # ---------- 命名存储 ----------
    def _store_path(self, ns):
        ns = "".join(ch for ch in (ns or "") if ch.isalnum() or ch in "_-")
        if not ns:
            ns = "默认"
        d = os.path.join(ROOT, "数据")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, ns + ".json")

    def store_read(self, ns):
        p = self._store_path(ns)
        if not os.path.isfile(p):
            return {"ok": True, "items": []}
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            return {"ok": True, "items": data if isinstance(data, list) else []}
        except Exception as ex:
            return {"ok": False, "error": str(ex), "items": []}

    def store_write(self, payload):
        ns = payload.get("ns") or "默认"
        p = self._store_path(ns)
        items = payload.get("items")
        if items is None:
            return {"ok": False, "error": "缺少 items"}
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(items, f, ensure_ascii=False, indent=2)
            return {"ok": True, "items": items}
        except Exception as ex:
            return {"ok": False, "error": str(ex)}

    # ---------- 模型清单 ----------
    def list_models(self):
        text, image = [], []
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=4) as r:
                for m in json.loads(r.read().decode("utf-8")).get("models", []):
                    text.append(m.get("name"))
        except Exception:
            pass
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:8188/object_info/CheckpointLoaderSimple", timeout=4) as r:
                info = json.loads(r.read().decode("utf-8"))
                image = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        except Exception:
            pass
        return {"ok": True, "text": text, "image": image,
                "provider_name": "本地 Ollama + ComfyUI"}

    def list_images(self):
        exts = (".png", ".jpg", ".jpeg", ".webp")
        out = []
        for sub in ("素材", "图片", "成品", "皮肤", "outputs"):
            d = os.path.join(ROOT, sub)
            if not os.path.isdir(d):
                continue
            for dirpath, dirnames, filenames in os.walk(d):
                dirnames[:] = [x for x in dirnames if not x.startswith(".")]
                for fn in filenames:
                    if fn.lower().endswith(exts):
                        fp = os.path.join(dirpath, fn)
                        try:
                            out.append({"path": os.path.relpath(fp, ROOT).replace(os.sep, "/"),
                                        "size": os.path.getsize(fp),
                                        "mtime": os.path.getmtime(fp)})
                        except OSError:
                            pass
        out.sort(key=lambda x: -x["mtime"])
        return out[:200]

    def list_scripts(self):
        out = []
        for sub in ("接口", "脚本", "lib"):
            d = os.path.join(ROOT, sub)
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                if fn.endswith(".jol"):
                    out.append(sub + "/" + fn)
        return out

    # ---------- 跑脚本 ----------
    def run_script(self, payload):
        rel = (payload.get("script") or "").strip()
        args = payload.get("args") or []
        if not isinstance(args, list):
            args = [str(args)]

        p = safe_join(ROOT, rel)
        if not p or not os.path.isfile(p) or not p.endswith(".jol"):
            return {"ok": False, "error": "脚本不存在：" + rel}

        before = snapshot(ROOT)
        t0 = time.time()
        env = dict(os.environ, PYTHONIOENCODING="utf-8", JOLT_SERVE_ROOT=ROOT, JOLT_OUT_DIR=ROOT)
        # 参数里凡是能对上根目录下真实文件的，一律换成绝对路径：
        # 脚本都放在 接口/ 下，相对路径会按脚本目录解析，对不上根目录
        norm = []
        for a in args:
            a = str(a)
            cand = safe_join(ROOT, a) if a and not os.path.isabs(a) else None
            if cand and os.path.isfile(cand):
                norm.append(cand)
                continue
            # 界面传的是文件名，产物可能落在 图片/ 而不是 成品/，按 basename 兜底找一遍
            if a.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".svg")):
                base = os.path.basename(a.replace(chr(92), "/"))
                hit = None
                for sub in ("成品", "图片", "outputs", "素材", "皮肤"):
                    c = os.path.join(ROOT, sub, base)
                    if os.path.isfile(c):
                        hit = c
                        break
                norm.append(hit or a)
            else:
                norm.append(a)
        cmd = [sys.executable, JOLT_PY, p] + norm

        # 一次只跑一个脚本：避免两个任务同时写同名产物。
        # 忙的时候直接答复，不让请求干等 900 秒。
        if not LOCK.acquire(timeout=1.0):
            return {"ok": False, "error": "另一个任务正在执行，请稍后再试"}
        try:
            try:
                r = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                   text=True, encoding="utf-8", errors="replace",
                                   env=env, timeout=900)
                code, out, err = r.returncode, r.stdout, r.stderr
            except subprocess.TimeoutExpired:
                return {"ok": False, "error": "脚本超时（900 秒）"}
        finally:
            LOCK.release()

        after = snapshot(ROOT)
        new_files = [f for f, mt in after.items() if before.get(f) != mt]
        new_files.sort()
        files = []
        for f in new_files:
            try:
                item = {
                    "path": os.path.relpath(f, ROOT).replace("\\", "/"),
                    "name": os.path.basename(f),
                    "size": os.path.getsize(f),
                }
                if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    try:
                        from PIL import Image
                        with Image.open(f) as im:
                            item["w"], item["h"] = im.size
                    except Exception:
                        pass
                files.append(item)
            except OSError:
                pass

        return {
            "ok": code == 0,
            "code": code,
            "seconds": round(time.time() - t0, 1),
            "stdout": out or "",
            "stderr": re.sub(r"\x1b\[[0-9;]*m", "", err or ""),
            "files": files,
        }


BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def open_app_window(url, size="1440,940"):
    """开一个没有地址栏的独立窗口，像原生应用一样。"""
    for exe in BROWSERS:
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe, "--app=" + url,
                                  "--window-size=" + size,
                                  "--disable-features=TranslateUI"])
                return exe
            except Exception:
                continue
    webbrowser.open(url)
    return None


def watch_window(server):
    """窗口关了就把服务带走。"""
    while True:
        time.sleep(2.0)
        if not HEART["enabled"] or not HEART["seen"]:
            continue
        idle = time.time() - HEART["last"]
        if idle > HEART["grace"]:
            print("窗口已关闭，服务退出")
            try:
                server.shutdown()
            except Exception:
                pass
            return


def main(argv):
    global ROOT, PORT
    args = [a for a in argv if not a.startswith("-")]
    for a in argv:
        if a.startswith("--port="):
            PORT = int(a.split("=", 1)[1])
    if args:
        ROOT = os.path.abspath(args[0])
    if not os.path.isdir(ROOT):
        print("目录不存在：", ROOT)
        return 2

    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print(f"Jolt 服务已启动  {url}")
    print(f"  根目录 {ROOT}")
    print("  Ctrl+C 停止")
    if "--exit-on-close" in argv:
        HEART["enabled"] = True
        threading.Thread(target=watch_window, args=(srv,), daemon=True).start()

    if "--open" in argv:
        mode = "app"
        for a in argv:
            if a == "--tab":
                mode = "tab"
        if mode == "app":
            threading.Timer(0.75, lambda: open_app_window(url)).start()
        else:
            threading.Timer(0.75, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
