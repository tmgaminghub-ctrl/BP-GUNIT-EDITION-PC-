@echo off
setlocal
pushd "%~dp0" || exit /b 1
py -3 -c "import sys, tkinter; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 (
    py -3 -B launcher\campaign.py
    goto done
)
python -c "import sys, tkinter; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 (
    python -B launcher\campaign.py
    goto done
)
echo Install Python 3.11 or newer with Tcl/Tk, or use the Windows x64 launcher ZIP.
pause
popd
exit /b 1
:done
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
popd
exit /b %rc%
