@echo off
rem 双击启动明之言ERPF系统。窗口关掉不影响应用运行。
rem 若提示找不到 python，说明 .venv 没建好，先看 README 的快速上手。
cd /d %~dp0
start "" ".venv\Scripts\pythonw.exe" main.py
exit
