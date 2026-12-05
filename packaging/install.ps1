# Jolt 安装脚本
# 用法：双击 安装.cmd（它会调用本脚本）
# 做四件事：复制程序、建快捷方式、注册 .jol 图标、把目录加进 PATH

$ErrorActionPreference = "Stop"

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = Join-Path $here "Jolt.exe"
if (-not (Test-Path $src)) {
    Write-Host "找不到 Jolt.exe，请把安装包解压后整体运行。" -ForegroundColor Red
    exit 1
}

# 从网上传过来的文件带「来自其他计算机」标记，不解除的话
# SmartScreen 会拦住 exe，杀软也可能直接删掉
Get-ChildItem $here -File | ForEach-Object {
    try { Unblock-File $_.FullName -ErrorAction SilentlyContinue } catch { }
}

$target = Join-Path $env:LOCALAPPDATA "Jolt"
Write-Host "安装到: $target"
New-Item -ItemType Directory -Path $target -Force | Out-Null

Copy-Item $src (Join-Path $target "Jolt.exe") -Force
foreach ($f in @("安装说明.md", "jolt-gui.vbs")) {
    $p = Join-Path $here $f
    if (Test-Path $p) { Copy-Item $p (Join-Path $target $f) -Force }
}

$exe = Join-Path $target "Jolt.exe"

# --- 快捷方式 ---
$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath("Desktop")
$programs = [Environment]::GetFolderPath("Programs")

function New-Shortcut($path, $sub, $icon) {
    $lnk = $ws.CreateShortcut($path)
    # 走隐藏启动器：Jolt.exe 是 console 子系统的，直接双击必然先开黑窗；
    # wscript 用窗口样式 0 拉起它，控制台生下来就是隐藏的，连闪都没有
    $lnk.TargetPath = Join-Path $env:WINDIR "System32\wscript.exe"
    $lnk.Arguments = "`"$(Join-Path $target 'jolt-gui.vbs')`" $sub"
    $lnk.WorkingDirectory = $target
    $lnk.IconLocation = "$icon,0"
    $lnk.Description = "Jolt"
    $lnk.Save()
}

$ico = Join-Path $target "jolt.ico"
$packIco = Join-Path $here "jolt.ico"
if (Test-Path $packIco) {
    # 安装包里带了多尺寸图标，直接复制（从 exe 抽出来的是低分辨率）
    Copy-Item $packIco $ico -Force
} else {
    try {
        Add-Type -AssemblyName System.Drawing
        $icon = [System.Drawing.Icon]::ExtractAssociatedIcon($exe)
        $fs = [System.IO.File]::Create($ico)
        $icon.Save($fs)
        $fs.Close()
    } catch { Write-Host "  （图标提取失败，用默认）" }
}

if (Test-Path $ico) { $ic = $ico } else { $ic = $exe }

New-Shortcut (Join-Path $desktop "Jolt Studio.lnk") "studio" $ic
New-Shortcut (Join-Path $programs "Jolt Studio.lnk") "studio" $ic
New-Shortcut (Join-Path $programs "Jolt 模型配置.lnk") "setup" $ic
Write-Host "  已创建快捷方式"

# --- .jol 文件关联 ---
$classes = "HKCU:\Software\Classes"
New-Item -Path "$classes\Jolt.Script\DefaultIcon" -Force | Out-Null
Set-ItemProperty -Path "$classes\Jolt.Script\DefaultIcon" -Name "(Default)" -Value "`"$ic`",0"
New-Item -Path "$classes\Jolt.Script\shell\open\command" -Force | Out-Null
Set-ItemProperty -Path "$classes\Jolt.Script\shell\open\command" -Name "(Default)" -Value "`"$exe`" `"%1`""
Set-ItemProperty -Path "$classes\Jolt.Script" -Name "FriendlyAppName" -Value "Jolt 脚本"
New-Item -Path "$classes\.jol" -Force | Out-Null
Set-ItemProperty -Path "$classes\.jol" -Name "(Default)" -Value "Jolt.Script"
New-Item -Path "$classes\.jol\OpenWithProgids" -Force | Out-Null
$rk = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey("Software\Classes\.jol\OpenWithProgids")
$rk.SetValue("Jolt.Script", [byte[]]@(), [Microsoft.Win32.RegistryValueKind]::None)
$rk.Close()
Write-Host "  已注册 .jol 关联"

# --- PATH ---
$old = [Environment]::GetEnvironmentVariable("Path", "User")
if ($old -notlike "*$target*") {
    [Environment]::SetEnvironmentVariable("Path", $old.TrimEnd(";") + ";" + $target, "User")
    Write-Host "  已加入 PATH（重开终端后 jolt 命令生效）"
}

# --- 通知 shell 刷新 ---
try {
    Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class SN { [DllImport("shell32.dll", CharSet=CharSet.Auto)] public static extern void SHChangeNotify(int e,int f,IntPtr a,IntPtr b); }
"@
    [SN]::SHChangeNotify(0x08000000, 0x1000, [IntPtr]::Zero, [IntPtr]::Zero)
} catch { }

Write-Host ""
Write-Host "安装完成。" -ForegroundColor Green
Write-Host "  桌面双击「Jolt Studio」开始使用"
Write-Host "  命令行输入 jolt 跑脚本"
Write-Host "  第一次用先点「Jolt 模型配置」填 API Key（不填也能离线跑）"
Write-Host ""
