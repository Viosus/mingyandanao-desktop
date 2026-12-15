@echo off
rem Weekly read-only run of the loop ledger against the company database.
rem Called by the Windows scheduled task on the dev machine, with --data-root pointing at a logged-in data root.
rem Newest summary: build\loop_ledger\ (fixed file, rewritten every run). All the work is in tools\loop_ledger.py.
cd /d "%~dp0.."
".venv\Scripts\python.exe" -X utf8 tools\loop_ledger.py %*
exit /b %ERRORLEVEL%
