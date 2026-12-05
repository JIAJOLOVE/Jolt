# Jolt 卸载脚本
$target = Join-Path $env:LOCALAPPDATA "Jolt"

Write-Host "卸载 Jolt ..."

$desktop = [Environment]::GetFolderPath("Desktop")
$programs = [Environment]::GetFolderPath("Programs")
foreach ($p in @(
        (Join-Path $desktop "Jolt Studio.lnk"),
        (Join-Path $programs "Jolt Studio.lnk"),
        (Join-Path $programs "Jolt 模型配置.lnk"))) {
    if (Test-Path $p) { Remove-Item $p -Force; Write-Host "  删除 $p" }
}

foreach ($k in @("HKCU:\Software\Classes\Jolt.Script",
                 "HKCU:\Software\Classes\.jol")) {
    if (Test-Path $k) { Remove-Item $k -Recurse -Force; Write-Host "  清理 $k" }
}

$old = [Environment]::GetEnvironmentVariable("Path", "User")
if ($old -like "*$target*") {
    $new = ($old -split ";" | Where-Object { $_ -and $_ -ne $target }) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $new, "User")
    Write-Host "  已从 PATH 移除"
}

if (Test-Path $target) {
    Remove-Item $target -Recurse -Force
    Write-Host "  已删除 $target"
}

$cfg = Join-Path $env:USERPROFILE ".jolt"
if (Test-Path $cfg) {
    Write-Host ""
    Write-Host "配置还在: $cfg（含 API Key，要不要删你自己决定）"
}

Write-Host ""
Write-Host "卸载完成。" -ForegroundColor Green
