@echo off
setlocal DisableDelayedExpansion
rem Workflow specified by the user; implementation assisted by Codex.
rem SPDX-License-Identifier: MIT
chcp 65001 >nul
set "PIME_APPLY_SCRIPT=%~dp0apply_bpmf.py"
set "PIME_APPLY_RESULT=2"

if not exist "%PIME_APPLY_SCRIPT%" goto missing_script
if not "%ProgramFiles(x86)%"=="" if exist "%ProgramFiles(x86)%\PIME\python\python3\python.exe" goto use_x86_python
if not "%ProgramFiles%"=="" if exist "%ProgramFiles%\PIME\python\python3\python.exe" goto use_native_python
where py.exe >nul 2>nul
if not errorlevel 1 goto use_py_launcher
where python.exe >nul 2>nul
if not errorlevel 1 goto use_path_python
echo ERROR: Python 3 was not found. Check that PIME with the Bopomofo component is installed.
goto finish

:use_x86_python
set "PIME_APPLY_PYTHON=%ProgramFiles(x86)%\PIME\python\python3\python.exe"
goto run_python

:use_native_python
set "PIME_APPLY_PYTHON=%ProgramFiles%\PIME\python\python3\python.exe"
goto run_python

:use_path_python
set "PIME_APPLY_PYTHON=python.exe"
goto run_python

:run_python
"%PIME_APPLY_PYTHON%" -B -X utf8 "%PIME_APPLY_SCRIPT%" %*
set "PIME_APPLY_RESULT=%ERRORLEVEL%"
goto finish

:use_py_launcher
py.exe -3 -B -X utf8 "%PIME_APPLY_SCRIPT%" %*
set "PIME_APPLY_RESULT=%ERRORLEVEL%"
goto finish

:missing_script
echo ERROR: apply_bpmf.py was not found next to this CMD file.

:finish
if not "%PIME_APPLY_NO_PAUSE%"=="1" pause
exit /b %PIME_APPLY_RESULT%
