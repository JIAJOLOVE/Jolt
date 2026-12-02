// Jolt VS Code 扩展 —— 无构建步骤，纯 JS
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");

function workspaceRoot() {
  const folders = vscode.workspace.workspaceFolders;
  return folders && folders.length ? folders[0].uri.fsPath : undefined;
}

function quote(p) {
  return '"' + p + '"';
}

/**
 * 决定用什么命令跑 .jol：
 *   1. 设置项 jolt.runner
 *   2. 工作区根目录的 jolt.cmd   （自己会找 Python，最稳）
 *   3. 工作区根目录的 jolt.py + python
 *   4. PATH 上的 jolt
 */
function buildCommand(filePath) {
  const cfg = vscode.workspace.getConfiguration("jolt");
  const root = workspaceRoot();

  const explicit = (cfg.get("runner") || "").trim();
  if (explicit && fs.existsSync(explicit)) {
    return `${quote(explicit)} ${quote(filePath)}`;
  }

  if (root) {
    const cmd = path.join(root, "jolt.cmd");
    if (fs.existsSync(cmd)) {
      return `${quote(cmd)} ${quote(filePath)}`;
    }
    const py = path.join(root, "jolt.py");
    if (fs.existsSync(py)) {
      const python = cfg.get("python") || "python";
      return `${python} ${quote(py)} ${quote(filePath)}`;
    }
  }

  return `jolt ${quote(filePath)}`;
}

function runInTerminal(text, name) {
  const root = workspaceRoot();
  const term = vscode.window.createTerminal({ name, cwd: root });
  term.show(true);
  term.sendText(text, true);
}

async function runFile() {
  const editor = vscode.window.activeTextEditor;
  if (!editor) {
    vscode.window.showWarningMessage("Jolt: 没有打开的文件");
    return;
  }
  if (editor.document.languageId !== "jolt") {
    vscode.window.showWarningMessage("Jolt: 当前文件不是 .jol");
    return;
  }
  await editor.document.save();
  runInTerminal(buildCommand(editor.document.uri.fsPath), "Jolt");
}

async function runTests() {
  const root = workspaceRoot();
  if (!root) {
    vscode.window.showWarningMessage("Jolt: 需要先打开工作区");
    return;
  }
  const script = path.join(root, "tests", "run_tests.py");
  if (!fs.existsSync(script)) {
    vscode.window.showWarningMessage("Jolt: 找不到 tests/run_tests.py");
    return;
  }
  const cmd = path.join(root, "jolt.cmd");
  const text = fs.existsSync(cmd)
    ? `${quote(cmd)} ${quote(script)}`
    : `python ${quote(script)}`;
  runInTerminal(text, "Jolt Tests");
}

function activate(context) {
  context.subscriptions.push(
    vscode.commands.registerCommand("jolt.run", runFile),
    vscode.commands.registerCommand("jolt.runTests", runTests)
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
