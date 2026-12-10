# 【编码】本文件必须存为 UTF-8 **带 BOM**。Windows PowerShell 5.1 见不到 BOM 就按系统
#         ANSI 代码页（本机 936/GBK）解析，中文注释会变乱码并直接抛 ParserError
#         （2026-09-09 第一次跑就撞到）。同 installer/erpf.iss 的老规矩。
# Win7 版一键构建（2026-09-09）。在**仓库根目录**下用 PowerShell 跑：
#     .\tools\build_win7.ps1                     # 发版用：从 HEAD 那个提交出 Win7 程序包
#     .\tools\build_win7.ps1 -SyncOnly           # 开发用：把工作树（含没提交的改动）同步过去跑三关
#
# 为什么要有这个脚本：Win7 版的构建条件和 Win10 版完全不同，手工复现要踩三个坑
# （全部是 2026-09-09 实测踩出来的，脚本里逐条兜住了）：
#   1. **构建路径必须纯 ASCII**：PySide2/Qt5.15 装在含中文的路径下，QApplication 一构造
#      就 0xC0000409 崩，Qt 连日志都来不及打；Python 3.8 的 pathlib 解析中文路径抛
#      WinError 123。所以构建一律在 $AsciiRoot 下面进行。
#   2. **要 Python 3.8**：Win7 上不去的两道坎是 python314.dll 要 PathCch（Win8+）、
#      Qt6 的 qwindows.dll 要 WinRT（Win8+）。3.8 + PySide2/Qt5.15 两样都不沾。
#   3. **PyInstaller 会拒收两套 Qt 绑定**：packaging/win7 里的空 hook 盖掉分析期的
#      PySide6 hook，ERPF_win7.spec 里再摘掉 PySide6 的运行时 hook。
#
# 前置：Python 3.8 环境在 $Venv（建法见 docs/发版与运维.md）。
#
# 两种模式（2026-10-04 改，W19）：
#   · **发版（缺省）**：在 $AsciiRoot\wt 建一个 git 工作树，检出 $Commit（缺省 HEAD）那个提交再打包。
#     打的是**提交**不是共用工作树——别的会话没写完的改动进不了包，build_info 天然记成 clean；
#     也就不用再把 .git 整个镜像过去、镜像前后各 fsck 一遍、把真配置挪走再挪回来
#     （那一套只是为了防它自己：镜像会拿坏的 .git 盖掉好的、/MIR 会删掉真配置）。
#     打完跑 tools\verify_dist.py（模板、真配置与密钥、离屏自检、DLL 闭包，查完往包里写检查戳），
#     过了才把产物取回 $OutDist（缺省仓库的 dist\ERPF-win7，给 ISCC 用）。
#   · **只同步（-SyncOnly）**：把工作树镜像到 $src 就停，给 Win7 三关排查
#     （win7_qt_scan / win7_click_sweep / win7_dialog_sweep）准备好 ASCII 路径下的最新源码，
#     **含没提交的改动**——这正是工作树做不到的那一半（2026-09-24 加）。不镜像 .git
#     （三关用不着 git；src 里旧的 .git 镜像会被撤掉，要 git 的测试不在 src 里跑），
#     config 只同步模板形状的文件（*.example.yaml、prompt_*.md，含没提交的），
#     构建树里的真配置一个不碰、仓库里的真配置（llm.yaml 带 key）一个不带过去。

param(
    [string]$AsciiRoot = "",
    [string]$Venv      = "",
    [string]$Commit    = "HEAD",
    [string]$OutDist   = "",
    [switch]$SyncOnly
)

# 构建根缺省先认 D:\erpf7、再认 C:\erpf7（2026-10-23）：开发机上 C:\erpf7 与 Python 3.8 本体 C:\Py38ERPF
# 被整个清掉，用户拍板重建到 D 盘；出差笔记本那台还在 C:\erpf7。哪儿有 venv 就用哪儿，两处都没有按 D 盘报错。
# 两个参数照旧能显式给。
if (-not $AsciiRoot) {
    $AsciiRoot = "D:\erpf7"
    if (-not (Test-Path "D:\erpf7\venv\Scripts\python.exe") -and (Test-Path "C:\erpf7\venv\Scripts\python.exe")) {
        $AsciiRoot = "C:\erpf7"
    }
}
if (-not $Venv) { $Venv = Join-Path $AsciiRoot "venv" }

# 【不要设 ErrorActionPreference = "Stop"】PowerShell 5.1 会把原生程序写到 stderr 的
# 每一行都包成 ErrorRecord，PyInstaller 的 INFO 全走 stderr，于是构建刚开头就被
# 当成错误中断（2026-09-09 撞到）。这里一律**显式查 $LASTEXITCODE**。
$ErrorActionPreference = "Continue"
# 仓库根按**脚本自己的位置**取，不按当前目录（2026-09-24 对抗式复核逮到）：从 tools\ 里跑的话
# 当前目录是 tools，`git -C` 会往上找到仓库，而 /MIR 只会把 tools\ 镜像过去。
$repo = Split-Path $PSScriptRoot -Parent
$src  = Join-Path $AsciiRoot "src"
$wt   = Join-Path $AsciiRoot "wt"

if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    throw "找不到 Python 3.8 环境：$Venv。先按 docs/发版与运维.md 建好再跑。"
}
# 先确认 git 在：`& 不存在的命令` 只报一句 CommandNotFound、脚本照走，
# `$LASTEXITCODE` 还是上一个程序留下的 0（2026-09-24 复核实测）。
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "找不到 git：发版要从提交建工作树。"
}
# 仓库本身也可能是个工作树（那时 .git 是个文件），所以不限定是目录
if (-not (Test-Path (Join-Path $repo ".git"))) {
    throw "$repo 下面没有 .git——这个脚本得放在仓库的 tools\ 里跑。"
}

if ($SyncOnly) {
    # ── 开发用：同步工作树（含没提交的改动）到 $src，不构建 ─────────────────────────
    Write-Host "[win7] 只同步（-SyncOnly）：工作树 → $src（不带 .git、不带真配置）"
    $cfgSrc = Join-Path $repo "config"
    $cfgDst = Join-Path $src "config"
    # .git 不镜像（三关与测试用不着；镜像过去还得防「坏的盖好的」）。config 整个交给下面单独处理：
    # /XD 写**完整路径**，只挡仓库根下这一个 config，目标那边的 config 也就不会被 /MIR 清掉（实测）
    $exclude = @('.git','.venv','.venv38','dist','build','dist_installer','__pycache__','.pytest_cache',
                 '.ruff_cache','samples','规则用')
    # git 忽略的东西一律不带过去，构建树里已有的也撤掉（2026-10-04）：.gitignore 挡着的正是真实客户单据
    # （规则用/、samples/、docs/ 下的原件与人员名单）和发信口令这类只该在这台开发机上的东西，老的整棵
    # 镜像把它们原样抄进了 $src，三关与测试一样用不着。config 归下面单独那一段，构建产物与缓存不动。
    $keepIgnored = @('config','dist','build','dist_installer','.venv','.venv38','.pytest_cache','.ruff_cache')
    $prevEnc = [Console]::OutputEncoding
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    try {
        $listed = & git -C $repo -c core.quotepath=false ls-files --others --ignored --exclude-standard --directory
    } finally { [Console]::OutputEncoding = $prevEnc }
    # 测试与自检留在仓库根上的临时目录（这台机器从仓库里起的 Python 只能往仓库里写，tmp 都落在这儿）
    # 一个一个写进 /XD 会把命令行撑过 32767 个字：2026-12-08 根上堆了八百多个，robocopy 根本没起来，
    # 脚本却照样说「已同步」，三关与测试跑的全是上一次的源码。这几种名字收成一条通配（只在仓库根上有，
    # 别处叫这个名字的只在 build\ 里，那儿本来就不带）。
    $residue = @('erpf-selftest-*','erpf_pytest_session_*','pytest-of-*','measure-doc-fill-*','tmp*')
    $xdIgnored = @(); $xfIgnored = @(); $relIgnored = @()
    foreach ($line in @($listed)) {
        if (-not $line) { continue }
        $rel = $line.TrimEnd('/') -replace '/', '\'
        $leaf = Split-Path $rel -Leaf
        if ($keepIgnored -contains ($rel -split '\\')[0] -or $leaf -eq '__pycache__' -or $leaf -like '*.pyc') { continue }
        $relIgnored += $rel
        if ($line.EndsWith('/')) {
            $isResidue = $false
            if ($rel -notmatch '\\') { foreach ($pat in $residue) { if ($rel -like $pat) { $isResidue = $true; break } } }
            if (-not $isResidue) { $xdIgnored += (Join-Path $repo $rel) }
        } else { $xfIgnored += (Join-Path $repo $rel) }
    }
    # 起不来（命令行太长、找不到程序）时 $LASTEXITCODE 不会变，还是上一个程序留下的 0：先垫一个 99
    $global:LASTEXITCODE = 99
    & robocopy $repo $src /MIR /XD $exclude $cfgSrc $residue $xdIgnored /XF "*.pyc" $xfIgnored /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy 失败，退出码 $LASTEXITCODE（99 = 没起来，多半是命令行太长）" }
    foreach ($rel in $relIgnored) {
        $stale = Join-Path $src $rel
        if (Test-Path -LiteralPath $stale) {
            Remove-Item -LiteralPath $stale -Recurse -Force
            Write-Host "[win7] 已撤掉构建树里不该有的：$rel"
        }
    }

    # config 只同步**模板形状**的那几份（*.example.yaml 与 prompt_*.md），按名字从工作树取：
    # 仓库里的真配置（llm.yaml 带 key、app.yaml 指着这台机器的数据盘）一个不带过去，
    # 构建树里的真配置一个不碰。2026-09-15 两头都踩过：整个镜像会把构建树的真配置删光，
    # 整个排除又让模板停在上一版。不按 `git ls-files` 取（2026-10-04 复核）：-SyncOnly 就是为了
    # 带上**没提交**的改动，新加还没提交的提示词按 ls-files 取不过去、读它的代码却过去了。
    New-Item -ItemType Directory -Force $cfgDst | Out-Null
    $names = @()
    foreach ($f in @(Get-ChildItem -LiteralPath $cfgSrc -File |
                     Where-Object { $_.Name -like '*.example.yaml' -or $_.Name -like 'prompt_*.md' })) {
        $names += $f.Name
        Copy-Item -LiteralPath $f.FullName -Destination $cfgDst -Force
    }
    # 老做法（整棵镜像）留在 $src 里的 .git 停在当时那个提交上；/XD .git 两头都挡，它永远不会更新。
    # 留着它，src 里任何问 git 的测试都对着一份过期的索引和 HEAD 跑——撤掉，src 里不跑要 git 的测试。
    $srcGit = Join-Path $src ".git"
    if (Test-Path -LiteralPath $srcGit) {
        Remove-Item -LiteralPath $srcGit -Recurse -Force
        if (Test-Path -LiteralPath $srcGit) { throw "撤不掉 $src 里过期的 .git 镜像：$srcGit" }
        Write-Host "[win7] 已撤掉 $src 里过期的 .git 镜像（-SyncOnly 不带 .git；要 git 的测试不在 src 里跑）"
    }
    # 仓库里删掉的模板，构建树里也删掉（只删模板形状的文件，真配置不在这个范围里）
    Get-ChildItem $cfgDst -File |
        Where-Object { ($_.Name -like '*.example.yaml' -or $_.Name -like 'prompt_*.md') -and ($names -notcontains $_.Name) } |
        Remove-Item -Force
    Write-Host "[win7] 已同步（模板 $($names.Count) 份），没有构建。三关排查照 CLAUDE.md「Win7 版」那一节跑。"
    exit 0
}

# ── 发版：从提交建工作树 → 打包 → 发布前检查 → 取回产物 ────────────────────────
$head = & git -C $repo rev-parse --verify "$Commit^{commit}" 2>&1
if ($LASTEXITCODE -ne 0) { throw "认不出要构建的提交「$Commit」：$head" }
$head = "$head".Trim()
$dirty = & git -C $repo --no-optional-locks status --porcelain
if ($dirty) {
    Write-Host "[win7] 共用工作树里有没提交的改动——这次打的是提交 $($head.Substring(0, 10))，它们不会进包。"
}

# 上一次留下的工作树整个撤掉重建：build/、dist/ 都是上一次的，留着只会让人分不清哪份是新的
& git -C $repo worktree prune
if (Test-Path $wt) {
    $out = & git -C $repo worktree remove --force $wt 2>&1
    if (Test-Path $wt) {
        throw "上一次的构建工作树 $wt 撤不掉：$out。它要是不归 git 管（不是这个脚本建的），先看清里面是什么再删。"
    }
    & git -C $repo worktree prune
}
Write-Host "[win7] 建构建工作树 $wt（提交 $($head.Substring(0, 10))）"
$out = & git -C $repo worktree add --detach $wt $head 2>&1
if ($LASTEXITCODE -ne 0) { throw "建工作树失败：$(($out | Select-Object -Last 3) -join '；')" }

Write-Host "[win7] PyInstaller 构建（Python 3.8 + PySide2）"
Push-Location $wt
try {
    # LibreDWG 读图通道（2026-10-22）：Win7 上装不了官网的 ODA 转换器，随包带它当只读通道。二进制与源码包不进 git，
    # 按钉死的 sha256 取回到工作树的 packaging\win7\libredwg\；下载过一次就留在 $AsciiRoot\cache\libredwg 里
    # （夜间版的发布页 GitHub 上可能被删）。哈希对不上返回 2，别绕过去
    & "$Venv\Scripts\python.exe" (Join-Path $wt "tools\fetch_libredwg.py") --cache (Join-Path $AsciiRoot "cache\libredwg")
    if ($LASTEXITCODE -ne 0) { throw "取不回 LibreDWG 读图通道（退出码 $LASTEXITCODE），没有打包" }

    # 随包的 7-Zip（解 rar / 7z；Win10 那份 2026-11-18 加的，Win7 这份 2026-12-02 跟上）：同样不进 git，按钉死的 sha256
    # 取回到工作树的 packaging\7zip\；下载过一次就留在 $AsciiRoot\cache\7zip 里。哈希对不上返回 2，别绕过去
    & "$Venv\Scripts\python.exe" (Join-Path $wt "tools\fetch_7zip.py") --cache (Join-Path $AsciiRoot "cache\7zip")
    if ($LASTEXITCODE -ne 0) { throw "取不回随包的 7-Zip（退出码 $LASTEXITCODE），没有打包" }

    $buildLog = Join-Path $AsciiRoot "build_win7.log"
    & "$Venv\Scripts\python.exe" -m PyInstaller ERPF_win7.spec --noconfirm --log-level WARN *> $buildLog
    if ($LASTEXITCODE -ne 0) {
        Get-Content $buildLog -Tail 25
        throw "PyInstaller 失败，退出码 $LASTEXITCODE（完整日志：$buildLog）"
    }
} finally { Pop-Location }

$dist = Join-Path $wt "dist\ERPF-win7"
if (-not (Test-Path (Join-Path $dist "ERPF.exe"))) { throw "构建没出产物：$dist\ERPF.exe" }

# 发布前检查：模板与提示词、真配置与密钥、离屏 --selftest（它自己隔离库与服务器，
# data_root 另指临时目录）、DLL 闭包（Win7 要的 UCRT 必须打在包里）。查完往包里写检查戳，
# publish_release.py 没见到通过的戳就不发。用工作树里那份脚本——它和这个包是同一个提交。
Write-Host "[win7] 发布前检查（模板、密钥、离屏自检、DLL 闭包）"
& "$Venv\Scripts\python.exe" (Join-Path $wt "tools\verify_dist.py") --variant win7 --dist $dist --repo $wt
if ($LASTEXITCODE -ne 0) { throw "发布前检查没过，退出码 $LASTEXITCODE —— 别拿这个包去发版" }

if (-not $OutDist) { $OutDist = Join-Path $repo "dist\ERPF-win7" }
Write-Host "[win7] 把产物取回 $OutDist（给 ISCC 用）"
$global:LASTEXITCODE = 99
& robocopy $dist $OutDist /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "取回产物失败，退出码 $LASTEXITCODE（99 = 没起来）" }

Write-Host "[win7] 完成。下一步：ISCC installer\erpf_win7.iss；发布另跑 publish_release.py --win7（先 --dry-run）。"
# robocopy 成功时返回 1~7（1 = 有文件被复制），脚本若就此结束，这个 1 会成为脚本自己的
# 退出码，看起来像失败（2026-09-09 撞到，白查一轮）。显式归零。
exit 0
