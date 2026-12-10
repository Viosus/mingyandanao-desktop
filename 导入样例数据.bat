@echo off
rem 导入 samples 目录里的整套单据并跑一次核对（可重复运行）。
cd /d %~dp0
".venv\Scripts\python.exe" tools\import_samples.py
echo.
pause
