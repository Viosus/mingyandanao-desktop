@echo off
rem 打包 Windows 版（产物 dist\ERPF\ERPF.exe）。照 GlassApp 打包链惯例。
cd /d %~dp0
.venv\Scripts\python.exe -m PyInstaller ERPF.spec --noconfirm
if errorlevel 1 (
  echo 打包失败
  exit /b 1
)
echo 打包完成：dist\ERPF\ERPF.exe
