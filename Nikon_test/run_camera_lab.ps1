param(
    [string]$SessionRoot = "results/calibration/lab_session_01"
)

# Run from repository root. Camera tests only: no XY/Z controller is opened.
$ErrorActionPreference = "Stop"
if (-not (Test-Path -LiteralPath "Nikon_test/calibration")) {
    throw "Run this script from the FlakeFinder repository root."
}
if (Test-Path -LiteralPath $SessionRoot) {
    throw "Choose a NEW SessionRoot; this path already exists."
}
New-Item -ItemType Directory -Path $SessionRoot | Out-Null
Start-Transcript -LiteralPath (Join-Path $SessionRoot "console.txt")
try {
    python -m Nikon_test.calibration doctor
    if ($LASTEXITCODE -ne 0) { throw "Doctor failed. Install/check dependencies first." }
    python -m Nikon_test.calibration lab-tests --output (Join-Path $SessionRoot "camera_tests")
    if ($LASTEXITCODE -ne 0) { throw "Camera suite stopped; preserve its reports and console log." }
    python -m Nikon_test.calibration session-summary $SessionRoot
    Write-Host "Open camera_tests/reference.tif and SESSION_SUMMARY.md. Check phase statuses in camera_tests/suite.json."
    Write-Host "Copy this session directory home, including any failed reports."
}
finally {
    Stop-Transcript
}
