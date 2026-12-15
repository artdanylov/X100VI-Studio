@echo off
set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=C:\Program Files\Autodesk\Maya2027\bin\mayapy.exe"
"%PY_EXE%" "%~dp0x100vi_liveview.py" %*
if errorlevel 1 (
    echo.
    echo [EXIT CODE %ERRORLEVEL%] Check crash_liveview.log if any.
    pause
)
