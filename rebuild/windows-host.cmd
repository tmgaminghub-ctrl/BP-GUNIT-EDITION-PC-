@echo off
rem From an x64 VS developer prompt. Use the release source prepared by
rem hybrid-inputs.sh with the matching FFmpeg libraries already restored.
setlocal
pushd "%~1" || exit /b 1
msbuild Windows\PPSSPP.sln /t:PPSSPPWindows /m:2 /nologo /v:minimal /p:Configuration=Release /p:Platform=x64 /p:TrackFileAccess=false /p:CL_MPCount=2
if errorlevel 1 exit /b 1
if not exist PPSSPPWindows64.exe exit /b 1
popd
