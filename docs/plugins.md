# 插件

插件放在 `jolt.py` 同级的 `plugins/<名字>/plugin.json` 里，分两类：

| 类型 | `type` | 是什么 | 例子 |
|---|---|---|---|
| **头文件插件** | `header` | 像头文件一样，给语言和输出框补一种文件的「认识」能力 | `ai-preview`：让 `.ai` / `.pdf` 能在输出框里直接显示 |
| **拓展插件** | `extension` | 一个独立的功能 / 界面，用命令调起 | `blocks`：编程拼图，`jolt blocks` 打开 |

## 命令

```cmd
jolt plugin list                看装了哪些插件
jolt plugin info <名字>         看单个插件
jolt plugin install <目录>      装一个插件（复制到 plugins/）
jolt plugin remove <名字>       卸载
jolt plugin enable <名字>       启用（删掉 .disabled 标记）
jolt plugin disable <名字>      停用（写 .disabled 标记）
jolt plugin preview <文件>      用头文件插件把文件渲染成图片，打印图片路径
```

## 清单 plugin.json

```json
{
  "name": "ai-preview",
  "title": "Adobe Illustrator / PDF 预览",
  "type": "header",
  "version": "0.1.0",
  "entry": "preview.py",
  "exts": [".ai", ".pdf"],
  "description": "让输出框能显示 .ai / .pdf 的第一页"
}
```

| 字段 | 谁用 | 说明 |
|---|---|---|
| `name` | 都要 | 唯一名字 |
| `title` | 都要 | 显示名 |
| `type` | 都要 | `header` 或 `extension` |
| `version` | 都要 | 版本 |
| `entry` | 都要 | 入口文件（相对插件目录） |
| `exts` | 头文件 | 处理的扩展名，如 `[".ai", ".pdf"]` |
| `commands` | 拓展 | 注册的命令，如 `["blocks"]` |
| `description` | 都要 | 说明 |

停用的插件目录下会有一个 `.disabled` 文件。

---

## 头文件插件

**协议**：入口 `.py` 导出 `preview(path, out_dir=None)`，返回一张图片的路径；处理不了就返回 `None`。

**效果**：Studio 输出框里出现已安装插件认得的扩展名的文件路径时，会调用插件渲染成图并直接内联显示缩略图；在资源管理器里点这个文件也会走同一路径。

**例子：`ai-preview`**

`.ai` 文件本质是 PDF（Illustrator 默认「创建 PDF 兼容文件」），插件用 Windows 自带的
`Windows.Data.Pdf`（WinRT，通过 `pdf2png.ps1`）把第一页渲染成 PNG，缓存在
`%TEMP%\jolt_plugin_preview\`。

> 注意：不满足 PDF 兼容的 `.ai` 渲染不出来，会退回普通文件处理。

## 拓展插件

**协议**：`commands` 里声明的命令名会被 `jolt` 接管，`jolt <命令> [参数…]` 会以子进程运行入口脚本；运行时 `PYTHONPATH` 里会有 Jolt 本体目录，插件可以直接 `import jolt`。

**例子：`blocks`**

`plugins/blocks/` 是编程拼图（积木编辑器），`jolt blocks` 打开。它原来是写死在
`jolt.py` 里的内建命令，现在拆成插件：移除这个目录或 `jolt plugin disable blocks`
之后 `jolt blocks` 就不再存在。

## 自己写一个

头文件插件（最小）：

```python
# plugins/my-viewer/preview.py
def preview(path, out_dir=None):
    # 把 path 变成一张 png，返回它的路径；做不了就 return None
    return None
```

```json
{
  "name": "my-viewer", "title": "我的查看器",
  "type": "header", "version": "0.1.0", "entry": "preview.py",
  "exts": [".xyz"]
}
```

```cmd
jolt plugin install D:\我的插件\my-viewer
```

拓展插件（最小）：

```python
# plugins/my-tool/tool.py
import sys
print("my-tool", sys.argv[1:])
```

```json
{
  "name": "my-tool", "title": "我的工具",
  "type": "extension", "version": "0.1.0", "entry": "tool.py",
  "commands": ["my-tool"]
}
```

```cmd
jolt plugin install D:\我的插件\my-tool
jolt my-tool hello
```
