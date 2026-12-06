# Dot-source after monday_lab.ps1. Set $work to the current session's experiment directory.
function New-Dec04Run([string]$Label) {
    if (-not (Test-Path -LiteralPath $work -PathType Container)) { throw 'Set $work to the current experiment directory first.' }
    $path = Join-Path $work "$Label-$(Get-Date -Format yyyyMMdd-HHmmssfff)"
    New-Item -ItemType Directory -Path $path -ErrorAction Stop | Out-Null
    $path
}
function Get-Dec04Point($Mag, $Root, $Specimen, $Light) {
    Save-MondayPoint $Mag "$Root/point" $Specimen @('--illumination', $Light)
    $record = Get-Content -Raw -LiteralPath "$Root/point/observation.json" | ConvertFrom-Json
    [pscustomobject]@{
        Record = $record
        Pose = @($record.stage_mm[0], $record.stage_mm[1], $record.z_um, $record.stage_rotation_deg)
    }
}
function Get-Dec04Box($Name) {
    $box = @(Get-MondayNumbers "Native $Name box X Y W H from the saved observation" 4)
    if (@($box | Where-Object { $_ -notmatch '^\d+$' }).Count -or $box[2] -eq '0' -or $box[3] -eq '0') {
        throw 'Use nonnegative integer pixel coordinates and positive box dimensions.'
    }
    $box
}
function Invoke-Dec04Stationary($Command, $Root, $Mag, $Point, $Light, [string[]]$Options) {
    $pose = $Point.Pose
    Invoke-FFLab -m flakefinder.workflows.color_test $Command --objective $Mag --pose @pose --illumination $Light `
        --rotation-code $Point.Record.stage_rotation_unit_code --confirm-exclusive-control --output-root $Root @Options | Out-Host
    $results = @(Get-ChildItem -LiteralPath $Root -Filter results.json -File -Recurse)
    if ($results.Count -ne 1 -or (Get-Content -Raw -LiteralPath $results[0].FullName | ConvertFrom-Json).status -ne 'complete') {
        throw "Cannot find one complete stationary run under $Root"
    }
    $results[0].FullName
}
function Invoke-Dec04Response {
    param([ValidateSet('wafer-ic','linear')][string]$Scene, [double[]]$Ms = @(10,20,30,45,60),
          [int[]]$Wb = @(322,100,98), [int]$Gain = 200,
          [int[]]$Red = @(302,322,342), [int[]]$Blue = @(88,98,108),
          [switch]$LadderOnly, [string]$Label = 'baseline')
    $root = New-Dec04Run "response-$Scene-$Label"
    $point = Get-Dec04Point 50 $root 'reference-ABC' $MondayLight
    $a = @(Get-Dec04Box A)
    $b = @(Get-Dec04Box B)
    $c = @(Get-Dec04Box C)
    $oxide = @(Get-Dec04Box oxide)
    $options = @('--frames','5','--return-baseline','--expect-scene',$Scene,'--expect-gain',$Gain,'--expect-wb') +
        $Wb + @('--flake-roi') + $a + @('--substrate-roi') + $oxide + @('--stats-roi') + $oxide
    $commands = @('exposure')
    if (-not $LadderOnly) { $commands += 'white-balance' }
    $runs = @{}
    foreach ($phase in @('light','dark')) {
        Read-Host "Set $phase using the shutter. Keep camera, pose, filter and aperture fixed, then close the viewer" | Out-Null
        foreach ($command in $commands) {
            $extra = if ($command -eq 'exposure') { @('--ms') + $Ms }
                     else { @('--red-codes') + $Red + @('--blue-codes') + $Blue }
            $runs["$command-$phase"] = Invoke-Dec04Stationary $command "$root/$command-$phase" 50 $point $MondayLight ($options + $extra)
        }
    }
    Read-Host 'Reopen the shutter and verify the original field' | Out-Null
    foreach ($command in $commands) {
        Invoke-FFLab -m flakefinder.analysis.stationary_response $runs["$command-light"] "$root/$command-review" `
            --dark $runs["$command-dark"] --roi A @a --roi B @b --roi C @c --roi oxide @oxide | Out-Host
    }
    $root
}
function Invoke-Dec04Candidate {
    param([ValidateSet(20,50,100)][int]$Mag = 20, [ValidateSet('wafer-ic','linear')][string]$Scene = 'wafer-ic',
          [string]$Detector, [string]$Profile, [double]$Exposure = 0, [int]$Gain = 200, [int[]]$Wb = @(322,100,98),
          [string]$Specimen = '20x-096986', [string]$Light = $MondayLight)
    $root = New-Dec04Run "candidate-$Mag-$Scene"
    $point = Get-Dec04Point $Mag $root $Specimen $Light
    $box = @(Get-Dec04Box candidate)
    $oxide = @(Get-Dec04Box 'bare oxide')
    $options = @('--frames','32','--expect-scene',$Scene,'--expect-gain',$Gain,'--expect-wb') + $Wb + @('--stats-roi') + $oxide
    if ($Exposure) { $options += @('--expect-ms',$Exposure) }
    $run = Invoke-Dec04Stationary noise-burst "$root/burst" $Mag $point $Light $options
    Invoke-FFLab -m flakefinder.analysis.stationary_response $run "$root/contrast" --roi candidate @box --roi oxide @oxide | Out-Host
    if ($Detector) {
        if (-not $Profile) { throw 'Supply the compatible gain profile JSON with the frozen detector.' }
        $search = @(Get-Dec04Box 'candidate outline including a clean margin')
        Invoke-FFLab -m flakefinder.analysis.dec04_followup detector $Detector "$root/frozen" `
            --run $run --profile $Profile --candidate @box --oxide @oxide --search @search | Out-Host
    }
    $run
}
function Invoke-Dec04Stack {
    param([ValidateSet(20,50,100)][int]$Mag, [string]$Specimen = 'isolated',
          [string]$Light = $MondayLight, [string]$Label = 'white', [switch]$Cross,
          [ValidateSet(16,80)][int]$Scene, [string]$CrossEnvelope, [string]$MatchStart, [int[]]$Roi)
    $root = if ($Cross) { Join-Path $work $Label } else { New-Dec04Run "stack-$Specimen-$Mag-$Label" }
    $half = @{20='8.0';50='4.0';100='1.0'}[$Mag]
    $step = @{20='.40';50='.20';100='.10'}[$Mag]
    $kind = 'flake'
    $direction = @('--upward-only')
    if ($Cross) { $half = '2.4'; $kind = 'cross'; $direction = @() }
    $site = New-MondayStart $Mag (Split-Path -Leaf $root) @('--illumination',$Light)
    $point = Get-Content -Raw -LiteralPath "$site/observation.json" | ConvertFrom-Json
    if ($Scene -and $point.processing.scene -ne $Scene) { throw "Expected delivered scene $Scene" }
    if ($MatchStart) {
        $first = Get-Content -Raw -LiteralPath "$MatchStart/observation.json" | ConvertFrom-Json
        foreach ($key in @('mounting_id','slot','objective','stage_rotation_deg','stage_rotation_unit_code','illumination')) {
            if ($first.$key -ne $point.$key) { throw "Matched stack changed $key" }
        }
        foreach ($key in @('exposure_us','gain','mode','color','width','height','roi_left','roi_top')) {
            if ($first.metadata.$key -ne $point.metadata.$key) { throw "Matched stack changed camera $key" }
        }
        if (($first.white_balance_rgb -join ',') -ne ($point.white_balance_rgb -join ',') -or
            [Math]::Abs($first.stage_mm[0]-$point.stage_mm[0]) -gt .001 -or
            [Math]::Abs($first.stage_mm[1]-$point.stage_mm[1]) -gt .001 -or
            [Math]::Abs($first.z_um-$point.z_um) -gt .05) { throw 'Matched stack changed WB or start pose.' }
    }
    if (-not $Roi) { $Roi = @(Get-Dec04Box "$Specimen focus ROI") }
    $envelope = if ($CrossEnvelope) { $CrossEnvelope } else { Get-MondayEnvelope $Mag $site }
    Read-MondayYes 'Type YES after verifying the complete Z bracket, approach, return, clearance and exclusive control'
    # The existing stack CLI creates its output directory exclusively.
    $output = if ($Cross) { $root } else { Join-Path $root 'capture' }
    Invoke-FFLab -m flakefinder.workflows.friday stack $site $output --scope scan --envelope $envelope --half $half `
        --step $step --frames 2 @direction --full-frames --target-type $kind --require-five --roi @Roi --approve-motion | Out-Host
    [pscustomobject]@{Start=$site; Stack="$output/stack.json"; Roi=$Roi}
}
function Invoke-Dec04Spectrum {
    param([ValidateSet('reference','isolated')][string]$Specimen, [int[]]$Bands = @(560,600),
          [double]$MaxMs = 0, [ValidateRange(3,16)][int]$Frames = 8, [int]$Scene = 16,
          [int]$Gain = 200, [int[]]$Wb = @(322,100,98))
    $root = New-Dec04Run "spectrum-$Specimen"
    $point = Get-Dec04Point 50 $root $Specimen $MondayLight
    $pose = $point.Pose
    $options = @('--filters') + $Bands
    if ($Specimen -eq 'isolated') { $options += '--isolated' }
    if ($MaxMs) { $options += @('--maximize-ms',$MaxMs) }
    Invoke-FFLab -m flakefinder.workflows.filter_reflectance --fixed-profile @options --output-root $root --frames $Frames `
        --expect-gain $Gain --expect-scene $Scene --expect-wb @Wb --pose @pose --rotation-code $point.Record.stage_rotation_unit_code `
        --illumination $MondayLight --confirm-exclusive-control
}
function Invoke-Dec04Flatfield {
    param([ValidateSet(20,50)][int]$Mag, [ValidateSet(16,80)][int]$Scene = 80)
    $root = New-Dec04Run "flat-$Mag-scene$Scene"
    foreach ($role in @('fit','validation')) {
        Read-Host "At ${Mag}x, find the $role field, verify scene $Scene and set the intended white-light profile" | Out-Null
        $point = Get-Dec04Point $Mag (Join-Path $root $role) "flat-$role" $MondayLight
        if ($point.Record.processing.scene -ne $Scene) { throw "Expected scene $Scene" }
        $center = $point.Record.stage_mm
        Invoke-FFLab -m flakefinder.workflows.flatfield_review plan-grid $MondayOptics $Mag "$root/$role-grid.json" --center-mm @center --size 3 | Out-Host
        Read-MondayYes "Type YES after reviewing $root/$role-grid.json and clearing these manual positions"
        Invoke-FFLab -m flakefinder.workflows.flatfield_profiles capture-manual "$root/$role-grid.json" "$root/$role-capture" `
            --mounting $MondayMount --illumination $MondayLight --region $role --expect-scene $Scene --exclusive | Out-Host
    }
    $fit = "$root/fit-capture/manifest.json"
    $validation = "$root/validation-capture/manifest.json"
    Invoke-FFLab -m flakefinder.workflows.flatfield_review evaluate $fit "$root/review" --validation $validation | Out-Host
    Invoke-FFLab -m flakefinder.analysis.dec04_followup qualify-flatfield $fit $validation `
        "$root/review/flatfield-report.json" "$root/qualified" | Out-Host
    "$root/qualified/profile.json"
}
function Invoke-Dec04Placements([string]$Detector, [string]$Profile, [string]$Light = $MondayLight) {
    $root = New-Dec04Run 'candidate-20-9-placements'
    $point = Get-Dec04Point 20 $root '20x-096986' $Light
    $center = $point.Record.stage_mm
    $box = @(Get-Dec04Box candidate)
    $oxide = @(Get-Dec04Box oxide)
    $search = @(Get-Dec04Box 'candidate outline including a clean margin')
    # Keep the entire candidate and substrate boxes in view at the planned shifts.
    Invoke-FFLab -m flakefinder.workflows.flatfield_review plan-grid $MondayOptics 20 "$root/grid.json" `
        --center-mm @center --size 3 --step-fraction .23
    Read-MondayYes 'Review grid.json. Type YES only if all native boxes remain in view and all manual positions are cleared'
    Invoke-FFLab -m flakefinder.workflows.flatfield_profiles capture-manual "$root/grid.json" "$root/capture" `
        --mounting $MondayMount --illumination $Light --region 'isolated candidate placements' --exclusive
    Invoke-FFLab -m flakefinder.analysis.dec04_followup detector $Detector "$root/comparison" `
        --run "$root/capture/manifest.json" --profile $Profile --candidate @box --oxide @oxide --search @search
}
function Invoke-Dec04ExposureAveraging {
    param([ValidateSet(20,50)][int]$Mag = 50, [double]$ShortMs, [ValidateRange(2,8)][int]$Average = 4,
          [switch]$Baseline128)
    if ($ShortMs -le 0 -or $ShortMs*$Average -gt 1000) { throw 'Enter a positive short exposure and a verified long exposure up to 1000 ms.' }
    $root = New-Dec04Run "integration-$Mag"
    $longMs = $ShortMs*$Average
    Read-Host "Set the verified unclipped $ShortMs ms exposure and close the viewer" | Out-Null
    $point = Get-Dec04Point $Mag $root 'isolated exposure averaging' $MondayLight
    $box = @(Get-Dec04Box candidate)
    $oxide = @(Get-Dec04Box oxide)
    $guards = @('--expect-gain',$point.Record.metadata.gain,'--expect-wb') + $point.Record.white_balance_rgb + @('--stats-roi') + $oxide
    $short = Invoke-Dec04Stationary noise-burst "$root/short" $Mag $point $MondayLight `
        ($guards + @('--expect-ms',$ShortMs,'--frames','32'))
    if ($Baseline128) {
        Invoke-Dec04Stationary noise-burst "$root/baseline" $Mag $point $MondayLight `
            ($guards + @('--expect-ms',$ShortMs,'--frames','128')) | Out-Host
    }
    Read-Host "Set $longMs ms. Keep pose/illumination/WB/scene/gain fixed and close the viewer" | Out-Null
    $longPoint = Get-Dec04Point $Mag "$root/long-pose" 'isolated exposure averaging' $MondayLight
    $long = Invoke-Dec04Stationary noise-burst "$root/long" $Mag $longPoint $MondayLight `
        ($guards + @('--expect-ms',$longMs,'--frames','20'))
    Invoke-FFLab -m flakefinder.analysis.dec04_followup integration $short $long "$root/matched-integration.csv" `
        --average $Average --candidate @box --oxide @oxide
}
function Invoke-Dec04ScenePair {
    param([string]$Detector, [string]$Profile16, [string]$Profile80, [string]$Specimen = '20x-096986')
    $root = New-Dec04Run 'candidate-20-scene-pair'
    $runs = @()
    foreach ($scene in @(16,80)) {
        $profile = if ($scene -eq 16) { $Profile16 } else { $Profile80 }
        $preset = if ($scene -eq 16) { 'wafer-ic' } else { 'linear' }
        $camera = (Get-Content -Raw -LiteralPath $profile | ConvertFrom-Json).camera
        $ms = $camera.exposure_us / 1000
        Read-Host "Set scene $scene, $ms ms, gain $($camera.gain) and WB $($camera.white_balance_rgb -join '/'). Keep same 20x field, lamp and aperture" | Out-Null
        $point = Get-Dec04Point 20 "$root/scene$scene" $Specimen $camera.illumination
        if ($scene -eq 16) {
            $box = @(Get-Dec04Box candidate)
            $oxide = @(Get-Dec04Box oxide)
            $search = @(Get-Dec04Box 'candidate outline including a clean margin')
        }
        $options = @('--frames','20','--expect-scene',$preset,'--expect-ms',$ms,'--expect-gain',$camera.gain,'--expect-wb') +
            $camera.white_balance_rgb + @('--stats-roi') + $oxide
        $runs += Invoke-Dec04Stationary noise-burst "$root/run$scene" 20 $point $camera.illumination $options
    }
    Invoke-FFLab -m flakefinder.analysis.dec04_followup detector $Detector "$root/comparison" `
        --run $runs[0] --profile $Profile16 --run $runs[1] --profile $Profile80 --candidate @box --oxide @oxide --search @search
}
function Invoke-Dec04Region {
    param([ValidateSet(20,50)][int]$Mag = 50, [string]$Filter = 'white', [string]$Condition,
          [ValidateSet(16,80)][int]$Scene = 16, [double]$SideMm = .50, [double[]]$Center)
    if (-not $Condition -or $Center.Count -ne 2 -or $SideMm -le 0) { throw 'Supply verified optics, X/Y center and a positive region size.' }
    $plane = Get-MondayPlane
    $root = New-Dec04Run "region-$Mag-$Filter-scene$Scene"
    $light = "$Condition / $Filter"
    $start = New-MondayStart $Mag (Split-Path -Leaf $root) @('--illumination',$light)
    $point = Get-Content -Raw -LiteralPath "$start/observation.json" | ConvertFrom-Json
    if ($point.processing.scene -ne $Scene) { throw "Expected scene $Scene" }
    $half = $SideMm/2
    $rect = @(($Center[0]-$half), ($Center[0]+$half), ($Center[1]-$half), ($Center[1]+$half))
    Read-MondayYes 'Type YES after checking that the current filter and exposure are correct and independent focus checks pass for this plane'
    $plan = New-MondayPlan $Mag (Split-Path -Leaf $root) $start $plane (@('--rect') + $rect + @('--native-area'))
    Invoke-MondayTargets $plan "$root/raw"
    Write-Host "Export offline with Export-FlakeMosaic -Run '$root/raw' -Output '$root/map' -Native"
}
