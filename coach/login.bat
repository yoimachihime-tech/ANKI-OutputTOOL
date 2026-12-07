@echo off
rem AnkiWeb login for the coach (password is not saved)
cd /d "%LOCALAPPDATA%"
"C:\Python314\python.exe" "%~dp0login.py"
if errorlevel 1 pause
