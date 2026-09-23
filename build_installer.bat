@echo off
rem 明之言ERPF系统 安装包一条龙：PyInstaller -> Inno Setup -> dist_installer\ERPF-Setup-*.exe
rem 体例照抄 D:\GlassApp\build_installer.bat，提示文案改成中文人话（铁律 6）。
rem 需要 Inno Setup 6（免费）：https://jrsoftware.org/isdl.php
rem
rem 【编码】本文件是 UTF-8 无 BOM（跟 build_windows.bat 一致）。本机系统代码页是 936，
rem         所以第一句先 chcp 65001，否则下面的中文在 cmd 窗口里全是乱码。
rem         顺带把被调用的 build_windows.bat 的中文也一起修好了。
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo  明之言ERPF系统 安装包构建
echo ============================================================
echo.
echo [1/2] 先用 PyInstaller 打程序包 ...
rem 先把哨兵删掉再构建（2026-09-08 加）。下面第 31 行原本只问「dist\ERPF\ERPF.exe 在不在」，
rem 那回答的是「有没有一个 exe」，不是「这一轮有没有产出 exe」——上一轮留下的旧产物同样能
rem 让它通过，于是兜底不触发，链子带着**上一版的程序包**一路走到 ISCC，打出一个内容是旧版、
rem 版本号却是新版的安装包。删了哨兵，语义才回到它本来的意思。
if exist "%~dp0dist\ERPF\ERPF.exe" del /q "%~dp0dist\ERPF\ERPF.exe"
call "%~dp0build_windows.bat"
set "BUILD_RC=%ERRORLEVEL%"

rem ── build_windows.bat 挂了的兜底 ─────────────────────────────────────────
rem 2026-08-27 实测：build_windows.bat 的行尾是裸 LF，而 cmd.exe 要求 CRLF。
rem 裸 LF 会让 cmd 从中间把行切断，症状是满屏
rem     'xe）。照' is not recognized as an internal or external command
rem     '1' is not recognized as an internal or external command
rem 然后必然报"打包失败"。这跟 Python 环境、跟 ERPF.spec 都没关系。
rem
rem 正解是把 build_windows.bat 转成 CRLF（内容一个字都不用改），但那个文件不在本次
rem 允许改动的范围内，所以这里退一步：它没出东西的话，本脚本直接用同样的命令再打一次，
rem 并且**把原因明说**，不闷声绕过去。
if %BUILD_RC% NEQ 0 goto :fallback
if not exist "%~dp0dist\ERPF\ERPF.exe" goto :fallback
goto :build_ok

:fallback
echo.
echo ------------------------------------------------------------
echo 【注意】build_windows.bat 没能出东西，本脚本改为直接调用 PyInstaller 兜底。
echo.
echo   如果上面刷了一堆 "... is not recognized as an internal or external
echo   command"，那不是 Python 的问题 —— 是 build_windows.bat 的行尾是 LF，
echo   而 cmd.exe 只认 CRLF，行被从中间切断了。
echo   根治办法：用 VS Code 打开 build_windows.bat，右下角行尾从 LF 改成 CRLF，
echo   保存即可（内容一个字都不用改）。改完这段兜底就不会再触发。
echo ------------------------------------------------------------
echo.
".venv\Scripts\python.exe" -m PyInstaller ERPF.spec --noconfirm
if errorlevel 1 (
  echo.
  echo 【失败】PyInstaller 打包没通过，安装包没有生成。
  echo         先照上面的输出把打包问题解决，再重新跑本脚本。
  echo         venv 不在 .venv 的话，请按实际路径手工跑一遍：
  echo             ^<你的python^> -m PyInstaller ERPF.spec --noconfirm
  pause
  exit /b 1
)

:build_ok
if not exist "%~dp0dist\ERPF\ERPF.exe" (
  echo.
  echo 【失败】没找到 dist\ERPF\ERPF.exe，PyInstaller 好像没真出东西。
  echo         请先单独跑一遍 build_windows.bat 看它报什么。
  pause
  exit /b 1
)
echo       程序包已就绪：dist\ERPF\ERPF.exe

rem 找 ISCC.exe：优先扫 Program Files 下任何 "Inno Setup*" 目录（版本新的后扫到、覆盖前者），
rem 最后再看 PATH 里有没有。和 GlassApp 的探测逻辑保持一致。
set "ISCC="
for /d %%D in ("%ProgramFiles(x86)%\Inno Setup*") do if exist "%%D\ISCC.exe" set "ISCC=%%D\ISCC.exe"
for /d %%D in ("%ProgramFiles%\Inno Setup*") do if exist "%%D\ISCC.exe" set "ISCC=%%D\ISCC.exe"
where iscc >nul 2>nul && set "ISCC=iscc"

if not defined ISCC (
  echo.
  echo ============================================================
  echo  【缺少工具】本机没有装 Inno Setup，做不出安装包。
  echo ============================================================
  echo.
  echo  程序本身已经打好了，在 dist\ERPF\ERPF.exe，可以先拷贝整个 dist\ERPF 目录应急。
  echo  但要出一个能双击安装的 Setup.exe，需要装一次 Inno Setup 6（免费，装一次就够）：
  echo.
  echo    下载地址：https://jrsoftware.org/isdl.php
  echo    选 "innosetup-6.x.x.exe"，一路下一步默认安装即可。
  echo.
  echo  装完重新跑本脚本 build_installer.bat 就会自动找到它。
  echo  如果你装到了非默认目录，把那个目录里的 ISCC.exe 所在路径加进系统 PATH 也行。
  echo.
  echo  顺带一提：想要**中文**的安装界面，还需要把 ChineseSimplified.isl 放到
  echo  Inno 安装目录的 Languages 子目录下（Inno 官方包不带简中）。详见
  echo  installer\erpf.iss 里 [Languages] 段的注释，或 docs\装机与部署.md。
  echo  不放也能编，只是安装向导的「下一步 / 取消」这类按钮是英文。
  echo.
  pause
  exit /b 1
)

echo.
echo [2/2] 用 Inno Setup 编译安装包 ...
echo       ISCC: %ISCC%
"%ISCC%" "%~dp0installer\erpf.iss"
if errorlevel 1 (
  echo.
  echo 【失败】Inno Setup 编译没通过，看上面几行它报的是哪个文件哪一行。
  echo         最常见的两种：
  echo           1. dist\ERPF\ 是空的或缺文件  ——  重新跑 build_windows.bat
  echo           2. installer\erpf.iss 被编辑器存成了「UTF-8 无 BOM」 ——  存回「UTF-8 带 BOM」
  pause
  exit /b 1
)

rem ── 发布到云服务器下载页（config/paths.yaml 的 web_release，没配会如实跳过；
rem     本地取包目录 release_dir 2026-09-15 删：用户「指向本地目录的配置全不留」）──
echo.
echo [3/3] 发布到云服务器下载页 ...
".venv\Scripts\python.exe" "tools\publish_release.py"
rem 发布脚本会在「包里可能夹带没提交的改动」时拒发并返回 1（2026-09-08 加的闸门）。
rem 这里必须接住它：不接的话本脚本照样打印「完成」、返回 0，等于把拒发悄悄吞掉，
rem 而「失败却报成功」正是这条链上最难查的一类问题。
if errorlevel 1 (
  echo.
  echo ============================================================
  echo  【没有发布】安装包已经打好了，但发布这一步被拦下了，原因见上面几行。
  echo  处理：把未提交的改动提交或还原，重新构建一次再发；
  echo        确实要强行发布就手动跑：
  echo            ".venv\Scripts\python.exe" "tools\publish_release.py" --allow-dirty
  echo ============================================================
  pause
  exit /b 1
)

echo.
echo ============================================================
echo  完成。安装包在：dist_installer\ERPF-Setup-*.exe
echo  （版本号三处一起改：bll\version.py、installer\erpf.iss、installer\erpf_win7.iss，
echo    tests\test_version.py 盯着；发布目标在 config\paths.yaml 的 web_release）
echo  装机步骤见：docs\装机与部署.md
echo ============================================================
pause
