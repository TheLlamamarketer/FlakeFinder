param(
    [Parameter(Mandatory)] [ValidateSet('WhiteBalance', 'Exposure', 'DarkExposure')] [string] $Mode,
    [Parameter(Mandatory)] [ValidateSet('wafer-ic', 'default', 'linear')] [string] $Scene,
    [Parameter(Mandatory)] [string] $OutputRoot,
    [Parameter(Mandatory)] [ValidateCount(4,4)] [double[]] $Pose,
    [Parameter(Mandatory)] [string] $Illumination,
    [Parameter(Mandatory)] [ValidateCount(4,4)] [int[]] $FlakeRoi,
    [Parameter(Mandatory)] [ValidateCount(4,4)] [int[]] $SubstrateRoi,
    [int[]] $RedCodes = @(282, 302, 322, 342, 362),
    [int[]] $BlueCodes = @(78, 88, 98, 108, 118),
    [double[]] $ExposureMs = @(10, 20, 30, 45, 60),
    [switch] $ConfirmExclusiveControl
)

$ErrorActionPreference = 'Stop'
if (-not $ConfirmExclusiveControl) {
    throw 'Close NIS-Elements and other camera clients and confirm exclusive camera control.'
}

$passRoot = Join-Path $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputRoot) "$Mode-$Scene"
$common = @('--objective', '50', '--frames', '16', '--expect-scene', $Scene,
    '--return-baseline', '--confirm-exclusive-control', '--output-root', $passRoot,
    '--illumination', $Illumination, '--pose') + $Pose +
    @('--flake-roi') + $FlakeRoi + @('--substrate-roi') + $SubstrateRoi +
    @('--stats-roi') + $SubstrateRoi

Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if ($Mode -eq 'WhiteBalance') {
        $arguments = @('white-balance') + $common + @('--red-codes') + $RedCodes + @('--blue-codes') + $BlueCodes
    } else {
        # For DarkExposure, block light without changing the camera profile or focus.
        $arguments = @('exposure') + $common + @('--ms') + $ExposureMs
    }
    python -m flakefinder camera-series @arguments
    if ($LASTEXITCODE -ne 0) {
        throw 'Calibration acquisition failed. Check the console and the saved results before continuing.'
    }
}
finally {
    Pop-Location
}
