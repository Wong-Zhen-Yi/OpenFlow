@echo off
setlocal
cd /d "%~dp0"
set "TARGET=%CD%\OpenFlow.exe"
set "BUILT=%CD%\app\target\release\openflow.exe"

where.exe cargo.exe >nul 2>&1
if errorlevel 1 goto prebuilt
cargo build --release --locked --manifest-path app\Cargo.toml
if errorlevel 1 (
    if "%~1"=="--start" goto prebuilt
    exit /b 1
)
rem Old Start menu shortcuts still launch this file. Only refresh a recognized app build.
set "LEGACY="
if exist "Whisper flow.exe" (
    fc /b "%BUILT%" "Whisper flow.exe" >nul 2>&1
    if errorlevel 1 (
        powershell.exe -NoProfile -Command "$file = Get-Item -LiteralPath 'Whisper flow.exe'; if ($file.LinkType -or $file.VersionInfo.OriginalFilename -notin 'whisper-flow.exe','openflow.exe') { exit 1 }"
        if not errorlevel 1 set "LEGACY=Whisper flow.exe"
    )
)
if not defined LEGACY if exist "%TARGET%" (
    fc /b "%BUILT%" "%TARGET%" >nul 2>&1
    if not errorlevel 1 goto current
)

rem The freshly built Rust exe can stop both app versions without invoking the old launcher.
"%BUILT%" --quit
set "QUIT=%ERRORLEVEL%"
if not "%QUIT%"=="0" if not "%QUIT%"=="2" goto busy
copy /y "%BUILT%" "%TARGET%" >nul || exit /b 1
echo Built "%TARGET%"
if defined LEGACY (
    copy /y "%BUILT%" "%LEGACY%" >nul || exit /b 1
    echo Updated "%LEGACY%" for existing shortcuts.
)
if "%~1"=="--start" goto setup
if "%QUIT%"=="2" start "" "%TARGET%"
exit /b 0

:current
if "%~1"=="--start" goto setup
exit /b 0

:prebuilt
if "%~1"=="--start" if exist "%TARGET%" (
    if exist "%BUILT%" (
        fc /b "%BUILT%" "%TARGET%" >nul 2>&1
        if not errorlevel 1 goto setup
    )
    rem When no build is available, only call --quit on a recognized native exe.
    powershell.exe -NoProfile -Command "if ((Get-Item -LiteralPath 'OpenFlow.exe').VersionInfo.OriginalFilename -ne 'openflow.exe') { exit 1 }"
    if not errorlevel 1 goto setup
)
echo Install Rust from https://rustup.rs, then run this file again to build OpenFlow.
exit /b 1

:setup
if exist ".venv\Scripts\python.exe" if exist ".venv\.openflow-ready" (
    fc /b "uv.lock" ".venv\.openflow-ready" >nul 2>&1
    if not errorlevel 1 goto launch
)
if exist ".venv\Scripts\python.exe" if exist ".venv\.local-dictation-ready" (
    fc /b "uv.lock" ".venv\.local-dictation-ready" >nul 2>&1
    if not errorlevel 1 goto launch
)

where.exe uv.exe >nul 2>&1
if errorlevel 1 (
    echo OpenFlow needs uv to set up transcription. Install it from
    echo https://docs.astral.sh/uv/getting-started/installation/ and run this file again.
    exit /b 1
)
"%TARGET%" --quit
if errorlevel 3 goto busy
if errorlevel 1 if not errorlevel 2 goto busy
echo Preparing Whisper...
set "EXTRA="
where.exe nvidia-smi.exe >nul 2>&1
if not errorlevel 1 set "EXTRA=--extra nvidia"
uv sync --locked %EXTRA% || exit /b 1
copy /y "uv.lock" ".venv\.openflow-ready" >nul || exit /b 1

:launch
start "" "%TARGET%"
exit /b %ERRORLEVEL%

:busy
echo OpenFlow is busy or could not close. Finish the dictation or quit it, then try again.
exit /b 1
