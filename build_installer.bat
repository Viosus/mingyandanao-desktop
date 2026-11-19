@echo off
rem 明言大脑电脑版 安装包构建：PyInstaller -> 发布前检查 -> Inno Setup -> dist_installer\ERPF-Setup-*.exe
rem 体例照抄 D:\GlassApp\build_installer.bat，提示文案改成中文人话（铁律 6）。
rem 【只构建、不发布】（2026-10-04）原先最后一步会自动调 tools\publish_release.py，而发版机上
rem web_release 是配好的——试打一个包就等于发到下载页。发布另跑那一条命令（先加 --dry-run 看一遍）。
rem 【行尾】本文件与 build_windows.bat 必须是 CRLF，.gitattributes 钉着、tests\test_build_chain.py 盯着；
rem         原先那段「build_windows.bat 是 LF 就自己再打一次」的兜底因此删了。
rem 需要 Inno Setup 6（免费）：https://jrsoftware.org/isdl.php
rem
rem 【编码】本文件是 UTF-8 无 BOM（跟 build_windows.bat 一致）。本机系统代码页是 936，
rem         所以第一句先 chcp 65001，否则下面的中文在 cmd 窗口里全是乱码。
rem         顺带把被调用的 build_windows.bat 的中文也一起修好了。
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo  明言大脑电脑版 安装包构建
echo ============================================================
echo.
echo [0/3] 取回随包带的 7-Zip（解 rar / 7z，按钉死的 sha256 核过）...
rem 2026-11-18：二进制与源码包不进 git，缓存在 packaging\7zip\.download；ERPF.spec 里再核一遍，缺一样都不许打包。
".venv\Scripts\python.exe" "tools\fetch_7zip.py"
if errorlevel 1 (
  echo.
  echo 【失败】7-Zip 没取回来，原因见上面几行；没有打包。
  pause
  exit /b 1
)

echo [1/3] 先用 PyInstaller 打程序包 ...
rem 先把哨兵删掉再构建（2026-09-08 加）。下面那句 if not exist 原本只问「dist\ERPF\ERPF.exe 在不在」，
rem 那回答的是「有没有一个 exe」，不是「这一轮有没有产出 exe」——上一轮留下的旧产物同样能
rem 让它通过，于是兜底不触发，链子带着**上一版的程序包**一路走到 ISCC，打出一个内容是旧版、
rem 版本号却是新版的安装包。删了哨兵，语义才回到它本来的意思。
if exist "%~dp0dist\ERPF\ERPF.exe" del /q "%~dp0dist\ERPF\ERPF.exe"
call "%~dp0build_windows.bat"
if errorlevel 1 (
  echo.
  echo 【失败】PyInstaller 打包没通过，安装包没有生成。
  echo         先照上面的输出把打包问题解决，再重新跑本脚本。
  echo         如果满屏是 "... is not recognized as an internal or external command"，
  echo         是 build_windows.bat 的行尾被存成了 LF（cmd.exe 只认 CRLF），存回 CRLF 即可。
  pause
  exit /b 1
)
if not exist "%~dp0dist\ERPF\ERPF.exe" (
  echo.
  echo 【失败】没找到 dist\ERPF\ERPF.exe，PyInstaller 好像没真出东西。
  echo         请先单独跑一遍 build_windows.bat 看它报什么。
  pause
  exit /b 1
)
echo       程序包已就绪：dist\ERPF\ERPF.exe

echo.
echo [2/3] 发布前检查程序包（模板、真配置与密钥、离屏自检、DLL 闭包）...
rem 查完往包里写检查戳；publish_release.py 没见到通过的戳就不发（2026-10-04）。
".venv\Scripts\python.exe" "tools\verify_dist.py" --variant win10
if errorlevel 1 (
  echo.
  echo 【失败】程序包没过发布前检查，原因见上面几行；没有编安装包。
  pause
  exit /b 1
)

rem 找 ISCC.exe：扫「仅当前用户」装法的 %LOCALAPPDATA%\Programs、再扫 Program Files 下任何
rem "Inno Setup*" 目录（后扫到的覆盖前者），最后再看 PATH 里有没有。和 GlassApp 的探测逻辑保持一致。
rem 「仅当前用户」那一路 2026-10-04 加：原先只扫 Program Files，装成仅当前用户的机器上找不到，
rem 发版文档只好写死一条手工命令，而那条路径在现在这台发版机上又不存在。
set "ISCC="
for /d %%D in ("%LOCALAPPDATA%\Programs\Inno Setup*") do if exist "%%D\ISCC.exe" set "ISCC=%%D\ISCC.exe"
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
echo [3/3] 用 Inno Setup 编译安装包 ...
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

echo.
echo ============================================================
echo  完成。安装包在：dist_installer\ERPF-Setup-*.exe
echo  这个脚本只构建、没有发布。要发布另跑（先加 --dry-run 只看不发）：
echo      ".venv\Scripts\python.exe" "tools\publish_release.py" --dry-run
echo      ".venv\Scripts\python.exe" "tools\publish_release.py"
echo  （版本号三处一起改：bll\version.py、installer\erpf.iss、installer\erpf_win7.iss，
echo    tests\test_version.py 盯着；发布目标在 config\paths.yaml 的 web_release）
echo  装机步骤见：docs\装机与部署.md
echo ============================================================
pause
