@echo off
setlocal
set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY_EXE%" (
    echo Python 3.13 not found at %PY_EXE%
    exit /b 1
)

if exist dist\X100VI_Studio rmdir /s /q dist\X100VI_Studio
mkdir dist\X100VI_Studio

echo [1/3] Building single standalone X100VI_Studio.exe...
"%PY_EXE%" -m PyInstaller --noconfirm --clean build_release.spec
if errorlevel 1 exit /b 1

echo [2/3] Assembling clean single-exe release folder...
move /y dist\X100VI_Studio.exe dist\X100VI_Studio\ >nul
copy /y README_RELEASE.txt dist\X100VI_Studio\README.txt >nul

echo [3/3] Creating dist\X100VI_Studio_win64.zip...
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Compress-Archive -Path dist\X100VI_Studio -DestinationPath dist\X100VI_Studio_win64.zip -Force"
if errorlevel 1 exit /b 1

if exist build rmdir /s /q build
echo Done! Single-exe release package: dist\X100VI_Studio_win64.zip
endlocal
