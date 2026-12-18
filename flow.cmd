@echo off
rem Existing terminal shortcuts still call this path after the rename.
call "%~dp0openflow.cmd" %*
exit /b %ERRORLEVEL%
