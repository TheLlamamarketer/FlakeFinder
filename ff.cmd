@echo off
setlocal
pushd "%~dp0" || exit /b 1
if defined FLAKEFINDER_PYTHON (
    "%FLAKEFINDER_PYTHON%" -m flakefinder %*
) else (
    py -3 -m flakefinder %*
)
set "ff_result=%errorlevel%"
popd
exit /b %ff_result%
