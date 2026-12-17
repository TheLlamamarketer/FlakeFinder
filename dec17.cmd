@echo off
setlocal
pushd "%~dp0" || exit /b 1
if defined FLAKEFINDER_PYTHON (
    "%FLAKEFINDER_PYTHON%" -m tools.lab.dec17 %*
) else (
    py -3 -m tools.lab.dec17 %*
)
set "ff_result=%errorlevel%"
popd
exit /b %ff_result%
