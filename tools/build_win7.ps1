# 【编码】本文件必须存为 UTF-8 **带 BOM**。Windows PowerShell 5.1 见不到 BOM 就按系统
#         ANSI 代码页（本机 936/GBK）解析，中文注释会变乱码并直接抛 ParserError
#         （2026-09-09 第一次跑就撞到）。同 installer/erpf.iss 的老规矩。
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

# 【不要设 ErrorActionPreference = "Stop"】PowerShell 5.1 会把原生程序写到 stderr 的
# 每一行都包成 ErrorRecord，PyInstaller 的 INFO 全走 stderr，于是构建刚开头就被
# 当成错误中断（2026-09-09 撞到）。这里一律**显式查 $LASTEXITCODE**。
$ErrorActionPreference = "Continue"
$repo = (Get-Location).Path
$src  = Join-Path $AsciiRoot "src"

if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    throw "找不到 Python 3.8 环境：$Venv。先按 docs/发版与运维.md 建好再跑。"
}

Write-Host "[win7] 同步源码到 ASCII 路径 $src"
$exclude = @('.venv','.venv38','dist','build','dist_installer','__pycache__','.pytest_cache','.ruff_cache','samples')
# 【config 不能整个排除，也不能整个镜像】2026-09-15 发 0.6.7 时两头都踩到了：
#   · 整个镜像（09-14 之前）→ /MIR 把 config 下**没进 git 的真配置**当成「源里没有」删光，
#     其中 llm.yaml 带着模型 API key；
#   · 整个排除（09-14 的修法）→ 真配置保住了，但**跟踪在 git 里的 *.example.yaml 也不再同步**，
#     构建树里的模板停在上一版。后果有两层：包会带着旧模板发出去（这一版的核对规则、图纸、
#     表单参数都在那几份里），而且 `git status` 恒不干净 → 发布闸门拒发（当天就是这么被拦下的）。
# 所以按文件分：跟踪的模板照常镜像，没进 git 的真配置**先挪走、建完再放回**。
$realCfg = Join-Path $AsciiRoot "config_kept"
New-Item -ItemType Directory -Force $realCfg | Out-Null
Get-ChildItem (Join-Path $src "config") -Filter *.yaml -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -notlike '*.example.yaml' } |
    ForEach-Object { Move-Item $_.FullName $realCfg -Force }
& robocopy $repo $src /MIR /XD $exclude /XF "*.pyc" /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy 失败，退出码 $LASTEXITCODE" }

Get-ChildItem $realCfg -Filter *.yaml -ErrorAction SilentlyContinue |
    ForEach-Object { Move-Item $_.FullName (Join-Path $src "config") -Force }

Write-Host "[win7] PyInstaller 构建（Python 3.8 + PySide2）"
Push-Location $src
try {
    $buildLog = Join-Path $AsciiRoot "build_win7.log"
    & "$Venv\Scripts\python.exe" -m PyInstaller ERPF_win7.spec --noconfirm --log-level WARN *> $buildLog
    if ($LASTEXITCODE -ne 0) {
        Get-Content $buildLog -Tail 25
        throw "PyInstaller 失败，退出码 $LASTEXITCODE（完整日志：$buildLog）"
    }
} finally { Pop-Location }

$exe = Join-Path $src "dist\ERPF-win7\ERPF.exe"
if (-not (Test-Path $exe)) { throw "构建没出产物：$exe" }

Write-Host "[win7] 冒烟自检（离屏）"
Push-Location (Split-Path $exe)
try {
    $env:QT_QPA_PLATFORM = "offscreen"
    # 打出来的是无控制台的窗口程序，PowerShell 不会等它，必须 Start-Process -Wait 取退出码
    $proc = Start-Process -FilePath $exe -ArgumentList "--selftest" `
                          -WorkingDirectory (Split-Path $exe) -Wait -PassThru -WindowStyle Hidden
    if ($proc.ExitCode -ne 0) { throw "自检没过，退出码 $($proc.ExitCode) —— 别拿这个包去发版" }
    Write-Host "[win7] 自检通过（12 个页面都建得起来）"
} finally { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue; Pop-Location }

Write-Host "[win7] 把产物取回仓库 dist\ERPF-win7（给 ISCC 用）"
& robocopy (Join-Path $src "dist\ERPF-win7") (Join-Path $repo "dist\ERPF-win7") /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "取回产物失败，退出码 $LASTEXITCODE" }

Write-Host "[win7] 完成。下一步：ISCC installer\erpf_win7.iss"
# robocopy 成功时返回 1~7（1 = 有文件被复制），脚本若就此结束，这个 1 会成为脚本自己的
# 退出码，看起来像失败（2026-09-09 撞到，白查一轮）。显式归零。
exit 0
