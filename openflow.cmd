@echo off
setlocal
cd /d "%~dp0"

rem Put `openflow` on PATH for new terminals. %USERPROFILE%\.local\bin is already the user bin.
set "BIN=%USERPROFILE%\.local\bin"
set "SHIM=%BIN%\openflow.cmd"
if not exist "%BIN%" mkdir "%BIN%"
findstr /L /C:"%~f0" "%SHIM%" >nul 2>&1
if errorlevel 1 (
    >"%SHIM%" echo @echo off
    >>"%SHIM%" echo call "%~f0" %%*
    >>"%SHIM%" echo exit /b %%ERRORLEVEL%%
)
rem Drop the shim from before the rename when it points at this repository.
set "OLD=%BIN%\flow.cmd"
findstr /L /C:"%~dp0flow.cmd" "%OLD%" >nul 2>&1
if not errorlevel 1 del "%OLD%"

if not exist "%~dp0OpenFlow.exe" (
    call "%~dp0build_exe.cmd" --start
    exit /b %ERRORLEVEL%
)
start "" "%~dp0OpenFlow.exe"
exit /b 0
