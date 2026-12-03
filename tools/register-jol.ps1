# 把 .jol 关联到 Jolt：图标用仓库里的闪电，双击用 Studio 打开
# 用法：右键「使用 PowerShell 运行」，或在终端里
#   powershell -ExecutionPolicy Bypass -File tools\register-jol.ps1

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$ico = Join-Path $root "assets\jolt.ico"
$studio = Join-Path $root "jolt_studio.py"

if (-not (Test-Path $ico)) {
    Write-Host "找不到图标：$ico"
    Write-Host "先生成：python tools\make_icon.py"
    exit 1
}

# 找一个无控制台的 Python
$pyw = $null
foreach ($cand in @("pyw", "pythonw")) {
    $c = Get-Command $cand -ErrorAction SilentlyContinue
    if ($c) { $pyw = $c.Source; break }
}
if (-not $pyw) {
    $fallback = Join-Path $env:USERPROFILE ".dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
    if (Test-Path $fallback) { $pyw = $fallback }
}
if (-not $pyw) {
    Write-Host "找不到 pythonw，双击将改用 jolt-studio.cmd"
    $pyw = $null
}
Write-Host "Python: $pyw"

$progId = "Jolt.Script"
$base = "HKCU:\Software\Classes"

# 1. 扩展名 -> 程序标识
New-Item -Path "$base\.jol" -Force | Out-Null
Set-ItemProperty -Path "$base\.jol" -Name "(Default)" -Value $progId

# 2. 程序标识的显示名与图标
New-Item -Path "$base\$progId" -Force | Out-Null
Set-ItemProperty -Path "$base\$progId" -Name "(Default)" -Value "Jolt 脚本"
New-Item -Path "$base\$progId\DefaultIcon" -Force | Out-Null
Set-ItemProperty -Path "$base\$progId\DefaultIcon" -Name "(Default)" -Value "`"$ico`",0"

# 3. 双击 -> 在 Studio 里打开
New-Item -Path "$base\$progId\shell\open\command" -Force | Out-Null
if ($pyw) {
    $cmd = "`"$pyw`" `"$studio`" `"%1`""
} else {
    $cmd = "`"$(Join-Path $root 'jolt-studio.cmd')`" `"%1`""
}
Set-ItemProperty -Path "$base\$progId\shell\open\command" -Name "(Default)" -Value $cmd

# 4. 右键菜单：Run Jolt（在命令行里跑，能看输出）
$runCmd = "`"$(Join-Path $root 'jolt-run.cmd')`" `"%1`""
New-Item -Path "$base\$progId\shell\run" -Force | Out-Null
Set-ItemProperty -Path "$base\$progId\shell\run" -Name "(Default)" -Value "Run Jolt"
Set-ItemProperty -Path "$base\$progId\shell\run" -Name "Icon" -Value "`"$ico`",0"
New-Item -Path "$base\$progId\shell\run\command" -Force | Out-Null
Set-ItemProperty -Path "$base\$progId\shell\run\command" -Name "(Default)" -Value $runCmd

# 5. 让资源管理器重新读图标
try { & ie4uinit.exe -show } catch { }
Write-Host ""
Write-Host "已注册："
Write-Host "  .jol 图标  = $ico"
Write-Host "  双击打开   = $pyw $studio"
Write-Host "  右键 Run Jolt = jolt-run.cmd"
Write-Host ""
Write-Host "如果图标没变：任务管理器里重启 Windows 资源管理器，或注销重登。"
