@echo off
setlocal DisableDelayedExpansion
rem Workflow specified by the user; implementation assisted by Codex.
rem SPDX-License-Identifier: MIT
chcp 65001 >nul
set "PIME_APPLY_SCRIPT=%~dp0apply_bpmf.py"
set "PIME_APPLY_RESULT=2"
set "PIME_APPLY_PYTHON="
set "PIME_DIR="

if not exist "%PIME_APPLY_SCRIPT%" goto missing_script
rem Open the chooser on double-click, before SHIFT consumes the arguments.
set "PIME_APPLY_MENU="
if "%~1"=="" set "PIME_APPLY_MENU=--menu"
rem SHIFT preserves the original argument list for Python.
:scan_options
if "%~1"=="" goto find_python
set "PIME_OPTION=%~1"
if "%PIME_OPTION%"=="--install-dir" set "PIME_DIR=%~2"
if "%PIME_OPTION:~0,14%"=="--install-dir=" set "PIME_DIR=%PIME_OPTION:~14%"
shift /1
goto scan_options

:find_python
if defined PIME_DIR call :embedded
if not defined PIME_APPLY_PYTHON call :registered 32
if not defined PIME_APPLY_PYTHON call :registered 64
if defined PIME_APPLY_PYTHON goto run_python
if not "%ProgramFiles(x86)%"=="" if exist "%ProgramFiles(x86)%\PIME\python\python3\python.exe" goto use_x86_python
if not "%ProgramFiles%"=="" if exist "%ProgramFiles%\PIME\python\python3\python.exe" goto use_native_python
where py.exe >nul 2>nul
if not errorlevel 1 goto use_py_launcher
where python.exe >nul 2>nul
if not errorlevel 1 goto use_path_python
echo ERROR: Python 3 was not found. Check that PIME with the Bopomofo component is installed.
goto finish

:registered
set "PIME_DIR="
for /f "tokens=*" %%R in ('%SystemRoot%\System32\reg.exe query HKLM\SOFTWARE\PIME /ve /reg:%1 2^>nul') do set "PIME_DIR=%%R"
if not defined PIME_DIR exit /b
rem The default value's label can contain spaces in some locales.
for /f "tokens=*" %%D in ("%PIME_DIR:*REG_SZ=%") do set "PIME_DIR=%%D"
rem Ignore missing values and relative paths reported by a stale entry.
if not "%PIME_DIR:~1,2%"==":\" if not "%PIME_DIR:~0,2%"=="\\" exit /b

:embedded
if not exist "%PIME_DIR%\PIMELauncher.exe" exit /b
if exist "%PIME_DIR%\python\python3\python.exe" set "PIME_APPLY_PYTHON=%PIME_DIR%\python\python3\python.exe"
exit /b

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
"%PIME_APPLY_PYTHON%" -B -X utf8 "%PIME_APPLY_SCRIPT%" %PIME_APPLY_MENU% %*
set "PIME_APPLY_RESULT=%ERRORLEVEL%"
goto finish

:use_py_launcher
py.exe -3 -B -X utf8 "%PIME_APPLY_SCRIPT%" %PIME_APPLY_MENU% %*
set "PIME_APPLY_RESULT=%ERRORLEVEL%"
goto finish

:missing_script
echo ERROR: apply_bpmf.py was not found next to this CMD file.

:finish
if not "%PIME_APPLY_NO_PAUSE%"=="1" pause
exit /b %PIME_APPLY_RESULT%
