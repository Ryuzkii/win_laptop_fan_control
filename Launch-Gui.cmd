@echo off
if exist "%~dp0dist\ThinkBookFanControl.exe" (
    start "" "%~dp0dist\ThinkBookFanControl.exe"
) else (
    echo ThinkBookFanControl.exe has not been built yet.
    echo Run scripts/build.sh from the activated win-fan-control environment.
    pause
)
