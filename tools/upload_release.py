"""用 GitHub API 建 Release 并上传附件。token 从 git 凭据里取，不落盘。"""
import json
import os
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REPO = "JIAJOLOVE/Jolt"
TAG = "v0.0.6"
NAME = "Jolt v0.0.6"
NOTES = os.path.join(HERE, ".github", "release-v0.0.6.md")
ASSETS = [
    os.path.join(HERE, "安装包", "下载", "Jolt-v0.0.6-win64.zip"),
    os.path.join(HERE, "dist", "jolt-0.0.6.vsix"),
    os.path.join(HERE, "dist", "jolt-0.0.6.vsix.zip"),
]


def token():
    env = os.environ.get("GIT_TERMINAL_PROMPT", "")
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    p = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    os.environ["GIT_TERMINAL_PROMPT"] = env
    for line in p.stdout.splitlines():
        if line.startswith("password="):
            return line[len("password="):]
    return ""


def api(path, method="GET", payload=None, raw=None, ctype="application/json"):
    url = path if path.startswith("http") else "https://api.github.com" + path
    data = raw if raw is not None else (json.dumps(payload).encode() if payload else None)
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + TOKEN,
        "User-Agent": "jolt-release",
        "Accept": "application/vnd.github+json",
        "Content-Type": ctype,
    })
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read().decode() or "{}")


TOKEN = token()
if not TOKEN:
    print("拿不到 token")
    sys.exit(1)

body = open(NOTES, encoding="utf-8").read()
try:
    rel = api(f"/repos/{REPO}/releases/tags/{TAG}")
    print("已存在:", rel["html_url"])
except Exception:
    rel = api(f"/repos/{REPO}/releases", "POST", {
        "tag_name": TAG, "name": NAME, "body": body,
        "draft": False, "prerelease": False})
    print("已创建:", rel["html_url"])

rid = rel["id"]
have = {a["name"] for a in rel.get("assets", [])}
for path in ASSETS:
    name = os.path.basename(path)
    if name in have:
        print("跳过（已存在）:", name)
        continue
    if not os.path.isfile(path):
        print("缺文件:", path)
        continue
    with open(path, "rb") as f:
        blob = f.read()
    up = api(f"https://uploads.github.com/repos/{REPO}/releases/{rid}/assets?name={urllib.parse.quote(name)}",
             "POST", raw=blob, ctype="application/octet-stream")
    print(f"已上传: {name}  {up.get('size', 0)/1024/1024:.1f} MB")

rel = api(f"/repos/{REPO}/releases/{rid}")
print("\n=== 最终 ===")
print("标题:", rel["name"], "| 标签:", rel["tag_name"], "| 草稿:", rel["draft"])
print("正文:", len(rel["body"]), "字符")
for a in rel["assets"]:
    print(f"  {a['name']}  {a['size']/1024/1024:.2f} MB  下载 {a['download_count']} 次")
print("链接:", rel["html_url"])
