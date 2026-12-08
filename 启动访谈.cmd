@echo off
cd /d "%~dp0"
python -m easybench --open
if errorlevel 1 pause
