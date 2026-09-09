# Win7 版一键构建（2026-09-09）。在**仓库根目录**下用 PowerShell 跑：
#     .\tools\build_win7.ps1
#
# 为什么要有这个脚本：Win7 版的构建条件和 Win10 版完全不同，手工复现要踩三个坑
# （全部是 2026-09-09 实测踩出来的，脚本里逐条兜住了）：
#   1. **构建路径必须纯 ASCII**：PySide2/Qt5.15 装在含中文的路径下，QApplication 一构造
#      就 0xC0000409 崩，Qt 连日志都来不及打；Python 3.8 的 pathlib 解析中文路径抛
#      WinError 123。所以脚本把源码同步到 $AsciiRoot 再构建。
#   2. **要 Python 3.8**：Win7 上不去的两道坎是 python314.dll 要 PathCch（Win8+）、
#      Qt6 的 qwindows.dll 要 WinRT（Win8+）。3.8 + PySide2/Qt5.15 两样都不沾。
#   3. **PyInstaller 会拒收两套 Qt 绑定**：packaging/win7 里的空 hook 盖掉分析期的
#      PySide6 hook，ERPF_win7.spec 里再摘掉 PySide6 的运行时 hook。
#
# 前置：Python 3.8 环境在 $Venv（建法见 docs/发版与运维.md）。

param(
    [string]$AsciiRoot = "C:\erpf7",
    [string]$Venv      = "C:\erpf7\venv"
)

$ErrorActionPreference = "Stop"
$repo = (Get-Location).Path
$src  = Join-Path $AsciiRoot "src"

if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    throw "找不到 Python 3.8 环境：$Venv。先按 docs/发版与运维.md 建好再跑。"
}

Write-Host "[win7] 同步源码到 ASCII 路径 $src"
$exclude = @('.venv','.venv38','dist','build','dist_installer','__pycache__','.pytest_cache','.ruff_cache','samples')
& robocopy $repo $src /MIR /XD $exclude /XF "*.pyc" /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy 失败，退出码 $LASTEXITCODE" }

Write-Host "[win7] PyInstaller 构建（Python 3.8 + PySide2）"
Push-Location $src
try {
    & "$Venv\Scripts\python.exe" -m PyInstaller ERPF_win7.spec --noconfirm --log-level WARN
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败，退出码 $LASTEXITCODE" }
} finally { Pop-Location }

$exe = Join-Path $src "dist\ERPF-win7\ERPF.exe"
if (-not (Test-Path $exe)) { throw "构建没出产物：$exe" }

Write-Host "[win7] 冒烟自检（离屏）"
Push-Location (Split-Path $exe)
try {
    $env:QT_QPA_PLATFORM = "offscreen"
    & $exe --selftest
    if ($LASTEXITCODE -ne 0) { throw "自检没过，退出码 $LASTEXITCODE —— 别拿这个包去发版" }
} finally { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue; Pop-Location }

Write-Host "[win7] 把产物取回仓库 dist\ERPF-win7（给 ISCC 用）"
& robocopy (Join-Path $src "dist\ERPF-win7") (Join-Path $repo "dist\ERPF-win7") /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "取回产物失败，退出码 $LASTEXITCODE" }

Write-Host "[win7] 完成。下一步：ISCC installer\erpf_win7.iss"
