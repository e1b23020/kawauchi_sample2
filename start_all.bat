@echo off
rem Start nanobot / popout / file_found together, each in its own window.
rem To stop: press Ctrl+C in each window, or just close it.
chcp 65001 > nul
set ROOT=%~dp0

rem 1. nanobot (Discord gateway)
start "nanobot" cmd /k "%USERPROFILE%\.nanobot\venv\Scripts\nanobot.exe" gateway

rem 2. popout (uses popout\.venv)
start "popout" /D "%ROOT%popout" cmd /k "%ROOT%popout\.venv\Scripts\python.exe" main.py

rem 3. file_found (file watcher -> Discord webhook)
start "docs" /D "%ROOT%docs" cmd /k python discord_webhook2.py
