# Run from a checkout using the local Windows Python launcher.
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($env:FLAKEFINDER_PYTHON) {
        & $env:FLAKEFINDER_PYTHON -m flakefinder @args
    } else {
        & py -3 -m flakefinder @args
    }
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
