@echo off
rem Weekly real-model run of the compare groups (sandbox, test key). About 10 CNY and 20 minutes per run.
rem Called by the Windows scheduled task on the dev machine; all the work is in tools\weekly_compare.py.
rem Result summary: build\compare_runs\weekly-last.json   Logs: build\compare_runs\weekly\
cd /d "%~dp0.."
".venv\Scripts\python.exe" -X utf8 tools\weekly_compare.py %*
exit /b %ERRORLEVEL%
