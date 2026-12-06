# Dot-source from the repository root. Functions prepare commands, never switch the turret.
function Invoke-FFLab {
    $runtime = if ($env:FLAKEFINDER_PYTHON) { $env:FLAKEFINDER_PYTHON } else { 'python' }
    $forward = @($args)
    if ($forward.Count -ge 3 -and $forward[0] -eq '-m') {
        $route = switch ("$($forward[1]) $($forward[2])") {
            'flakefinder.workflows.friday point' { 'point' }
            'flakefinder.workflows.friday stack' { 'stack' }
            'flakefinder.workflows.friday route-run' { 'route' }
            'flakefinder.workflows.flatfield_profiles capture-manual' { 'flatfield' }
            'flakefinder.workflows.predicted_raster run' { 'raster' }
        }
        if ($route) {
            $forward = @('-m','flakefinder',$route) + @($forward | Select-Object -Skip 3)
        } elseif ($forward[1] -eq 'flakefinder.workflows.filter_reflectance') {
            $forward = @('-m','flakefinder','spectra') + @($forward | Select-Object -Skip 2)
        } elseif ($forward[1] -eq 'flakefinder.workflows.color_test' -and $forward[2] -in @('exposure','gain','white-balance','one-push','noise-burst','dark','flat','stability')) {
            $forward = @('-m','flakefinder','camera-series') + @($forward | Select-Object -Skip 2)
        }
    }
    & $runtime @forward
    if ($LASTEXITCODE -ne 0) { throw "FlakeFinder exited $LASTEXITCODE. Inspect the run journal before moving again." }
}
function Compress-FlakeArchive {
    param([Parameter(Mandatory)][string]$Archive, [switch]$ReclaimTiff)
    $mode = if ($ReclaimTiff) { '--apply' } else { '--keep-tiff' }
    Invoke-FFLab -m flakefinder.analysis.compact_tiff_archive $Archive $mode --jobs 2
}
function Read-MondayYes($Prompt) {
    if ((Read-Host $Prompt) -ne 'YES') { throw 'Operation deferred by operator' }
}
function Get-MondayNumbers($Prompt, $Count) {
    $values = @((Read-Host $Prompt).Trim() -split '\s+')
    if ($values.Count -ne $Count -or @($values | Where-Object { $_ -notmatch '^[+-]?(\d+(\.\d*)?|\.\d+)$' }).Count) {
        throw "Enter $Count numbers with decimal points, separated by spaces"
    }
    $values
}
function Start-Monday([string]$Friday = 'C:/src/flakefinder/friday-20261127-144324', [string]$Destination = '') {
    if (-not $Destination) { $Destination = "C:/src/flakefinder/monday-20261130-$(Get-Date -Format HHmmss)" }
    if (-not (Test-Path "$Friday/optics-primary/objectives.json")) { throw 'Supply the local optics reference session containing optics-primary/objectives.json' }
    if (Test-Path $Destination) { throw 'Choose a new Monday session directory' }
    $script:MondayRoot = $Destination
    $script:MondayFriday = $Friday
    $script:MondayOptics = "$Destination/objectives.json"
    $script:MondayOperator = Read-Host 'Operator name'
    $script:MondayLight = Read-Host 'Illumination, power, aperture and optical path'
    Invoke-FFLab -m flakefinder.diagnostics doctor
    Invoke-FFLab -m flakefinder.workflows.monday_focus optics $Friday $MondayOptics
    @{Friday=$Friday;Operator=$MondayOperator;Illumination=$MondayLight} | ConvertTo-Json | Set-Content -Encoding utf8 "$MondayRoot/session.json"
    Write-Host "Session: $MondayRoot"
}
function Open-Monday([Parameter(Mandatory)][string]$Session) {
    $p = (Resolve-Path $Session).Path
    $state = Get-Content -Raw "$p/session.json" | ConvertFrom-Json
    $script:MondayRoot = $p
    $script:MondayFriday = $state.Friday
    $script:MondayOptics = "$p/objectives.json"
    $script:MondayOperator = $state.Operator
    $script:MondayLight = $state.Illumination
    $script:MondayChip = $null
    $script:MondayTargetFile = $null
}
function Set-MondayChip([ValidateSet('cross-A','cross-B','sample')][string]$Name) {
    if (-not $MondayRoot) { throw 'Run Start-Monday first in this PowerShell session' }
    $script:MondayMount = "$Name-$(Split-Path $MondayRoot -Leaf)"
    $script:MondayChip = "$MondayRoot/$Name"
    New-Item -ItemType Directory -Force -Path $MondayChip | Out-Null
}
function Start-FlakeSession([string]$Reference = 'C:/src/flakefinder/friday-20261127-144324', [string]$Destination = '',
                            [ValidateSet('A','B')][string]$InitializeChip) {
    if (-not $Destination) { $Destination = "C:/src/flakefinder/flake-$(Get-Date -Format yyyyMMdd-HHmmss)" }
    Start-Monday -Friday $Reference -Destination $Destination
    if ($InitializeChip) {
        Set-FlakeChip $InitializeChip
        Initialize-FlakeChip
    }
}
function Open-FlakeSession([Parameter(Mandatory)][string]$Session) {
    Open-Monday -Session $Session
}
function Set-FlakeChip([ValidateSet('A','B')][string]$Chip = 'A') {
    if (-not $MondayRoot) { throw 'Start or open a FlakeFinder session first.' }
    $folder = "flake-chip-$($Chip.ToLowerInvariant())"
    if ($Chip -eq 'A' -and -not (Test-Path -LiteralPath "$MondayRoot/$folder") -and
        (Test-Path -LiteralPath "$MondayRoot/sample" -PathType Container)) {
        $folder = 'sample'
    }
    $script:MondayMount = "$folder-$(Split-Path $MondayRoot -Leaf)"
    $script:MondayChip = "$MondayRoot/$folder"
    $script:MondayTargetFile = $null
    New-Item -ItemType Directory -Force -Path $MondayChip | Out-Null
    Write-Host "Flake Chip ${Chip}: $MondayChip"
}
function Save-MondayPoint($Mag, $Path, $Feature, [string[]]$Options = @()) {
    Invoke-FFLab -m flakefinder.workflows.friday point $Mag $Path --mounting $MondayMount --feature $Feature `
        --illumination $MondayLight --exclusive @Options | Out-Host
}
function New-MondayStart($Mag, $Label, [string[]]$Options = @()) {
    Read-Host "Verify ${Mag}x at the current cleared pose and close any viewer. Press Enter to record" | Out-Null
    $path = "$MondayChip/start-$Label-$(Get-Date -Format HHmmssfff)"
    Save-MondayPoint $Mag $path start (@('--controller')+$Options)
    $path
}
function Get-MondayEnvelope($Mag, $Start) {
    $path = "$MondayChip/envelope-$Mag.json"
    if (-not (Test-Path $path)) {
        $xy = @(Get-MondayNumbers 'Reviewed Xmin Xmax Ymin Ymax (mm)' 4)
        $z = @(Get-MondayNumbers 'Reviewed Zmin Zmax (um), including approaches and focus brackets' 2)
        Invoke-FFLab -m flakefinder.workflows.friday envelope $Start $path --approved-by $MondayOperator --scan-xy @xy --scan-z @z | Out-Host
    }
    $path
}
function Get-MondayCode($Plan) {
    $summary = Invoke-FFLab -m flakefinder.workflows.predicted_raster show $Plan
    $summary | Out-Host
    $code = [regex]::Match(($summary -join ' '),'route approval code ([a-f0-9]{16})').Groups[1].Value
    if (-not $code) { throw 'Missing route approval code' }
    $code
}
function New-MondayPlan($Mag, $Label, $Start, $Plane, [string[]]$Options) {
    $envelope = Get-MondayEnvelope $Mag $Start
    $plan = "$MondayChip/$Label-plan.json"
    Invoke-FFLab -m flakefinder.workflows.predicted_raster plan $Start $MondayOptics $Plane $plan --envelope $envelope @Options | Out-Host
    $plan
}
function Confirm-MondayPlan($Plan) {
    $payload = Get-Content -Raw $Plan | ConvertFrom-Json
    $payload.sites | Select-Object id,feature_id,xy_mm,z_um,approach_um | Format-Table | Out-Host
    Read-MondayYes 'Type YES after reviewing the full XY/Z path, optical targets, clearance and exclusive control'
}
function Invoke-MondayPilot($Plan, $Run, [switch]$PilotOnly, [string[]]$Processing = @()) {
    Invoke-FFLab -m flakefinder.workflows.predicted_raster storage $Plan (Split-Path $Run -Parent) @Processing | Out-Host
    $code = Get-MondayCode $Plan
    Confirm-MondayPlan $Plan
    Invoke-FFLab -m flakefinder.workflows.predicted_raster run $Plan $Run --approve $code --pilot 16 --preview @Processing
    $status = Get-Content -Raw "$Run/run.json" | ConvertFrom-Json
    $status.pilot | Format-List
    if (-not $PilotOnly -and $status.status -eq 'pilot_complete') {
        Read-MondayYes 'Inspect normal row transitions, focus, camera and poses. Type YES to continue the previously approved route'
        Invoke-FFLab -m flakefinder.workflows.predicted_raster run $Plan $Run --approve $code --resume --preview @Processing
    }
}
function Invoke-MondayTargets($Plan, $Run, [switch]$PilotOnly) {
    if ($PilotOnly) { Invoke-MondayPilot $Plan $Run -PilotOnly; return }
    Invoke-FFLab -m flakefinder.workflows.predicted_raster storage $Plan (Split-Path $Run -Parent) | Out-Host
    $code = Get-MondayCode $Plan
    Confirm-MondayPlan $Plan
    Invoke-FFLab -m flakefinder.workflows.predicted_raster run $Plan $Run --approve $code
}
function Get-MondayTemplate($Mag) {
    $preferred = "$MondayChip/template-$Mag/template.png"
    if (Test-Path $preferred) { return $preferred }
    if ($Mag -eq 5 -and (Test-Path "$MondayFriday/objective-recovery/5/A0/template.png")) {
        return "$MondayFriday/objective-recovery/5/A0/template.png"
    }
    "$MondayFriday/objective-points/$Mag/A0/template.png"
}
function New-MondayTemplate([int]$Mag) {
    $box = @(Get-MondayNumbers 'Centered isolated cross box X Y WIDTH HEIGHT (native sensor pixels)' 4)
    Save-MondayPoint $Mag "$MondayChip/template-$Mag" template (@('--box')+$box)
}
function Invoke-MondayOverview([string[]]$Processing = @()) {
    $seeds = @()
    foreach ($i in 1..4) {
        Read-Host "At 5x center and focus the upper chip surface just inside the rim at location $i, one near each side" | Out-Null
        $path = "$MondayChip/overview-seed-$i"
        Save-MondayPoint 5 $path "seed_$i"
        $seeds += $path
    }
    $plane = "$MondayChip/provisional-plane.json"
    Invoke-FFLab -m flakefinder.workflows.monday_focus plane $MondayOptics $plane @seeds
    $rect = @(Get-MondayNumbers '5x approximate chip bounds Xmin Xmax Ymin Ymax in stage mm, including visible exterior margins' 4)
    $start = New-MondayStart 5 overview5
    $plan = New-MondayPlan 5 overview5 $start $plane (@('--native-area','--rect') + $rect)
    Invoke-MondayPilot $plan "$MondayChip/overview5" -Processing $Processing
}
function Find-MondayTargets([switch]$Patterned, [switch]$ConfirmCorners, [ValidateRange(1,3)][int]$EdgeReserves = 1) {
    $path = "$MondayChip/target-review"
    if (Test-Path $path) { $path = "$path-$(Get-Date -Format HHmmssfff)" }
    $options = @()
    if ($Patterned) { $options = @('--template',(Get-MondayTemplate 5),'--count','16') }
    if ($ConfirmCorners) { $options += '--confirm-corners' }
    Invoke-FFLab -m flakefinder.workflows.monday_targets find "$MondayChip/overview5" $path --edge-reserves $EdgeReserves @options
    $script:MondayTargetFile = "$path/targets.json"
    Invoke-Item "$path/targets.png"
}
function Get-MondayTargets([switch]$IfAvailable) {
    if ($MondayTargetFile -and $MondayTargetFile.StartsWith("$MondayChip/") -and
        (Test-Path -LiteralPath $MondayTargetFile -PathType Leaf)) { return $MondayTargetFile }
    $file = Get-ChildItem "$MondayChip/target-review*/targets.json" -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $file) {
        if ($IfAvailable) { return }
        throw 'Run Find-MondayTargets for this chip first'
    }
    $file.FullName
}
function Get-MondayPlane([switch]$IfAvailable) {
    $targetPath = Get-MondayTargets -IfAvailable
    $targets = if ($targetPath) { Get-Content -Raw -LiteralPath $targetPath | ConvertFrom-Json }
    $file = Get-ChildItem "$MondayChip/edge-review*/edge-plane.json" -File | Where-Object {
        $plane = Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json
        $plane.mounting_id -eq $MondayMount -and (-not $targets -or
            ($plane.stage_rotation_unit_code -eq $targets.rotation_units -and
             [Math]::Abs($plane.stage_rotation_deg - $targets.rotation) -le .02))
    } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $file) {
        if ($IfAvailable) { return }
        throw 'Run Initialize-FlakeChip to qualify the edge plane before independent validation or higher objectives.'
    }
    $file.FullName
}
function Invoke-MondayEdges([switch]$Fallback, [switch]$Repeat, [switch]$Visual, [string[]]$Only = @()) {
    $targets = Get-MondayTargets
    $label = 'edges50'
    $marks = $targets
    $kind = 'edges'
    $half = '1.2'
    if ($Repeat) {
        $previous = Get-ChildItem "$MondayChip/edge-review*/followups.json" -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $previous) { throw 'Run the primary edge review before its targeted follow-up' }
        $marks = $previous.FullName
        $available = @((Get-Content -Raw -LiteralPath $marks | ConvertFrom-Json).alternatives | ForEach-Object { $_.id })
        if (-not $available.Count) { throw 'No reviewed alternate sites remain. Inspect the edge review and consider Prepare-FlakeFocusPlane -Manual.' }
        if (@($Only | Where-Object { $_ -notin $available }).Count) {
            throw "Choose recheck sites from: $($available -join ', ')"
        }
        $kind = 'alternatives'
        $label = "edges50-recheck-$(Get-Date -Format yyyyMMdd-HHmmssfff)"
        $half = '2.4'
    }
    if (-not $Fallback) {
        $start = New-MondayStart 50 $label
        $options = @('--candidates',$marks,'--kind',$kind,'--focus-half',$half,'--approach','.3')
        if ($Only.Count) { $options += @('--ids')+$Only }
        $plan = New-MondayPlan 50 $label $start "$MondayChip/provisional-plane.json" $options
        Invoke-MondayTargets $plan "$MondayChip/$label"
    }
    if ($Fallback) {
        foreach ($side in 'top','right','bottom','left') {
            $name = "${side}_manual"
            Read-Host "At 50x center and visually focus a verified upper-surface edge on side $side" | Out-Null
            Save-MondayPoint 50 "$MondayChip/manual-edges/$name" $name @('--edge-side',$side)
        }
    }
    $runs = @(Get-ChildItem "$MondayChip/edges50*/run.json" -File | Sort-Object Name,FullName | ForEach-Object DirectoryName)
    $extra = @()
    if ($Fallback) { $extra = @('--manual-points',"$MondayChip/manual-edges") }
    if ($Visual) { $extra += '--visual' }
    $review = "$MondayChip/edge-review-$(Get-Date -Format HHmmssfff)"
    Invoke-FFLab -m flakefinder.workflows.monday_campaign edges $targets $review @runs @extra
    if (Test-Path "$review/edge-review.json") {
        Get-Content -Raw "$review/edge-review.json" | ConvertFrom-Json |
            Select-Object unresolved,thin_sides,biased_sides,followup_ids
    }
}
function Invoke-MondayCrosses([switch]$PilotOnly, [switch]$Direction, [switch]$Manual, [string[]]$Only = @()) {
    $targets = Get-MondayTargets
    $label = 'crosses50'
    if ($Direction) { $label = 'direction50' }
    $options = @('--candidates',$targets,'--kind','crosses','--template',(Get-MondayTemplate 50),'--focus-half','1.2','--approach','.3')
    if ($Manual) {
        if ($Direction -or $PilotOnly) { throw 'Manual residual recheck is a supervised same-focus diagnostic' }
        $label = 'crosses50-manual'
        if ($Only.Count) { $n = $Only.Count } else {
            $count = @(Get-MondayNumbers 'How many independently distributed visible crosses to teach' 1)
            $n = [int]$count[0]
        }
        if ($n -lt 1 -or $n -gt 20) { throw 'Use 1 to 20 visible crosses' }
        $points = @()
        foreach ($i in 1..$n) {
            $id = if ($Only.Count) { $Only[$i-1] } else { 'manual-cross-{0:d2}' -f $i }
            Read-Host "Center the independently selected $id at 50x, then press Enter" | Out-Null
            $folder = "$MondayChip/manual-crosses/$id"
            Save-MondayPoint 50 $folder $id
            $points += $folder
        }
        $options = @('--focus-half','1.2','--approach','.3','--points')+$points
        $Only = @()
    }
    $start = New-MondayStart 50 $label
    if ($Direction) {
        $options += '--direction-diagnostic'
        if (-not $Only.Count) { $Only = @((Get-Content -Raw $targets | ConvertFrom-Json).crosses | Select-Object -First 6 -ExpandProperty id) }
    }
    if ($Only.Count) { $options += @('--ids')+$Only }
    $plan = New-MondayPlan 50 $label $start (Get-MondayPlane) $options
    if ($PilotOnly) { Invoke-MondayPilot $plan "$MondayChip/$label" -PilotOnly } else { Invoke-MondayTargets $plan "$MondayChip/$label" }
}
function Review-MondayCrosses([switch]$Intercept, [switch]$Manual) {
    $run = if ($Manual) { "$MondayChip/crosses50-manual" } else { "$MondayChip/crosses50" }
    $record = Get-Content -Raw "$run/run.json" | ConvertFrom-Json
    $options = @('--validation',$run)
    if ($Intercept) { $options += @('--intercept',$record.plan.sites[0].feature_id) }
    foreach ($r in @(Get-ChildItem "$MondayChip/edges50*/run.json" -File -ErrorAction SilentlyContinue)) {
        $options += @('--edge-run',$r.DirectoryName)
    }
    Invoke-FFLab -m flakefinder.workflows.monday_focus review $record.plan.plane_source "$run/review-$(Get-Date -Format HHmmssfff)" @options
}
function Invoke-MondayRaster([ValidateSet(10,20,50)][int]$Mag, [switch]$PilotOnly, [switch]$Region, [switch]$Pinned, [switch]$ForLunch,
                            [switch]$RetryUnstablePair, [string[]]$Processing = @()) {
    if ($ForLunch -and $RetryUnstablePair) { throw 'Experimental stationary pair recovery requires supervision.' }
    $label = "scan$Mag"
    $polygon = Get-MondayTargets
    if ($Region) {
        $label = "region$Mag"
        $polygon = "$MondayChip/$label-area.json"
        Invoke-FFLab -m flakefinder.workflows.monday_targets region (Split-Path (Get-MondayTargets) -Parent) $polygon
    }
    $start = New-MondayStart $Mag $label
    $options = @('--polygon',$polygon)
    if ($RetryUnstablePair) { $options += '--retry-unstable-pair' }
    if ($ForLunch) { $options += '--no-coordinated' }
    if ($Pinned) {
        $cert = Get-ChildItem "$MondayChip/*-speed.json" -File | ForEach-Object { Get-Content -Raw $_.FullName | ConvertFrom-Json } |
            Where-Object { $_.objective -eq $Mag -and $_.guard -eq 'pinned' -and $_.eligible_for_operator_review }
        if (-not $cert) { throw 'Run and review the matched speed pilot on this objective first' }
        Read-MondayYes 'Type YES after comparing the original pairs and verifying the qualified camera profile'
        $options += @('--guard','pinned')
    }
    if ($Pinned) { $label = "$label-pinned" }
    $plan = New-MondayPlan $Mag $label $start (Get-MondayPlane) $options
    if ($Pinned) {
        $profile = (Get-Content -Raw $plan | ConvertFrom-Json).profile | ConvertTo-Json -Depth 10 -Compress
        if (-not @($cert | Where-Object { ($_.profile | ConvertTo-Json -Depth 10 -Compress) -ceq $profile }).Count) {
            throw 'The active camera profile differs from the measured speed comparison'
        }
    }
    Invoke-MondayPilot $plan "$MondayChip/$label" -PilotOnly:$PilotOnly -Processing $Processing
}
function Get-MondayMosaicRecord($Label, $Objective) {
    $folder = "$MondayChip/$Label"
    $path = "$folder/run.json"
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        if ((Test-Path -LiteralPath $folder) -or (Test-Path -LiteralPath "$MondayChip/$Label-plan.json")) {
            throw "Review the existing $Label files before starting or resuming that scan."
        }
        return
    }
    $record = Get-Content -Raw -LiteralPath $path | ConvertFrom-Json
    if ($record.plan.start.mounting_id -ne $MondayMount -or $record.plan.recipe.objective -ne $Objective) {
        throw "The $Label run belongs to a different mounting or objective. Select the current mounting's session."
    }
    if ($record.status -eq 'complete' -and (@($record.tiles).Count -eq 0 -or @($record.tiles).Count -ne @($record.plan.sites).Count)) {
        throw "The completed $Label record does not contain every planned tile. Review the run."
    }
    $record
}
function Export-FlakeMosaic {
    param([Parameter(Mandatory)][string]$Run, [string]$Output, [string]$ImageRoot,
          [switch]$Native, [switch]$FullPng)
    if (-not $Output) { $Output = "$Run-map-$(Get-Date -Format yyyyMMdd-HHmmssfff)" }
    $options = @('--sharper-pair','--average-verified-pairs')
    if ($Native) { $options += '--native-tiles' }
    if ($FullPng) { $options += '--full-png' }
    if ($ImageRoot) { $options += @('--image-root',$ImageRoot) }
    Invoke-FFLab -m flakefinder.analysis.monday_products raster $Run $Output @options | Out-Host
    Get-Item -LiteralPath $Output
}
function Invoke-FlakeMosaic([ValidateSet(5,10,20,50)][int]$Objective = 5, [switch]$Region,
                            [switch]$Native, [switch]$PilotOnly, [switch]$RetryUnstablePair,
                            [switch]$ArchivePng, [string]$FlatfieldProfile) {
    if (-not $MondayChip) { throw 'Select the mounted chip with Set-FlakeChip first.' }
    if ($Objective -eq 5 -and ($Region -or $PilotOnly -or $RetryUnstablePair)) {
        throw 'Use -Region, -PilotOnly or -RetryUnstablePair with a higher objective.'
    }
    $processing = @()
    if ($ArchivePng) { $processing += '--archive-png' }
    if ($FlatfieldProfile) { $processing += @('--flatfield-profile', (Resolve-Path -LiteralPath $FlatfieldProfile).Path) }

    $overview = Get-MondayMosaicRecord overview5 5
    if (-not $overview) {
        Write-Host 'No 5x overview for this mounting. Switch manually to 5x at a cleared pose to teach the overview.'
        $overviewProcessing = if ($Objective -eq 5) { $processing } else { @($processing | Where-Object { $_ -eq '--archive-png' }) }
        Invoke-MondayOverview -Processing $overviewProcessing
    } elseif ($overview.status -ne 'complete') {
        Write-Host 'Resume the 5x overview at its last verified pose.'
        $overviewProcessing = if ($Objective -eq 5) { $processing } else { @($processing | Where-Object { $_ -eq '--archive-png' }) }
        Resume-MondayRun overview5 -Processing $overviewProcessing
    }
    $overview = Get-MondayMosaicRecord overview5 5
    if ($overview.status -ne 'complete') { throw 'Complete the 5x overview before continuing' }

    $label = 'overview5'
    if ($Objective -ne 5) {
        $label = if ($Region) { "region$Objective" } else { "scan$Objective" }
        $scan = Get-MondayMosaicRecord $label $Objective
        if (-not $scan) {
            $targets = Get-MondayTargets -IfAvailable
            $matching = $false
            if ($targets) {
                $marks = Get-Content -Raw -LiteralPath $targets | ConvertFrom-Json
                $start = $overview.plan.start
                $matching = $marks.mounting_id -eq $MondayMount -and $marks.rotation_units -eq $start.stage_rotation_unit_code -and
                    [Math]::Abs($marks.rotation - $start.stage_rotation_deg) -le .02
            }
            if (-not $matching -or -not (Get-MondayPlane -IfAvailable)) {
                Initialize-FlakeChip
            }
            Invoke-MondayRaster $Objective -Region:$Region -PilotOnly:$PilotOnly -RetryUnstablePair:$RetryUnstablePair -Processing $processing
        } elseif ($scan.status -ne 'complete') {
            if (-not $PilotOnly) { Resume-MondayRun $label -Processing $processing }
        }
    }

    $record = Get-MondayMosaicRecord $label $Objective
    $renderPilot = $PilotOnly -and $record.status -eq 'pilot_complete'
    if ($record.status -ne 'complete' -and -not $renderPilot) { throw "Review the state of $label before stitching the mosaic." }
    $run = "$MondayChip/$label"
    $output = "$MondayChip/$label-mosaic-$(Get-Date -Format yyyyMMdd-HHmmssfff)"
    Export-FlakeMosaic $run $output -Native:$Native | Out-Null
    if ($PilotOnly -and $record.pilot) {
        $record.pilot | Select-Object tiles,mean_cycle_s,median_tile_s,p95_tile_s,wall_s | Format-List | Out-Host
        $pairs = Get-Content -Raw -LiteralPath "$output/pair-selection.json" | ConvertFrom-Json
        $pairs = @($pairs | Select-Object -First ([int]$record.pilot.tiles))
        $secondAhead = @($pairs | Where-Object { $_.scores[1] -ge 1.2 * $_.scores[0] -and $_.scores[1] -gt 0 }).Count
        Write-Host "Frame 2 scored at least 20% higher in $secondAhead of $($pairs.Count) pairs. Inspect the saved pairs for visible smear."
        $screened = @($record.tiles | Where-Object { $null -ne $_.pair_quality })
        if ($screened.Count) {
            $retried = @($screened | Where-Object { $null -ne $_.pair_quality.discarded_frame_number }).Count
            $rejected = @($screened | Where-Object { -not $_.pair_quality.stable }).Count
            Write-Host "Stationary screen: $retried extra frames, $rejected pairs still disagree out of $($screened.Count) screened."
        }
    }
    $preview = "$output/illumination-corrected/mosaic.png"
    if (-not (Test-Path -LiteralPath $preview)) { $preview = "$output/registered/mosaic.png" }
    Write-Host "Mosaic: $output"
    Invoke-Item -LiteralPath $preview
}
Set-Alias -Name Invoke-MondayMosaic -Value Invoke-FlakeMosaic
function Prepare-FlakeFocusPlane([switch]$Retry, [switch]$Manual, [switch]$Visual, [string[]]$Only = @()) {
    if ($Manual -and ($Retry -or $Only.Count)) {
        throw 'Manual fallback teaches one visually focused point on each side.'
    }
    Invoke-MondayEdges -Repeat:$Retry -Fallback:$Manual -Visual:$Visual -Only $Only
}
function Invoke-FlakeEdgeTrialRoute($Root, $Label, $Targets, $Kind, [string[]]$Ids, [switch]$Diagnostic, [switch]$Wider, $Start = '') {
    if (-not $Ids.Count) { throw 'No reviewed edge targets for this route.' }
    if (-not $Start) { $Start = New-MondayStart 50 "edge-$Label" }
    $envelope = Get-MondayEnvelope 50 $Start
    $plan = "$Root/$Label-plan.json"
    $half = if ($Wider) { '4.0' } else { '2.4' }
    $options = @('--candidates',$Targets,'--kind',$Kind,'--focus-half',$half,'--approach','.3','--require-five')
    if ($Diagnostic) { $options += '--direction-diagnostic' }
    Invoke-FFLab -m flakefinder.workflows.predicted_raster plan $Start $MondayOptics "$Root/seed-plane.json" $plan --envelope $envelope @options --ids @Ids | Out-Host
    Invoke-MondayTargets $plan "$Root/$Label" | Out-Host
    if ((Get-Content -Raw "$Root/$Label/run.json" | ConvertFrom-Json).status -ne 'complete') {
        throw 'Edge acquisition stopped. Inspect the journal before any additional motion.'
    }
    "$Root/$Label"
}
function Test-FlakeChipEdges([string]$SeedPlane = '', [datetime]$Deadline = [datetime]::MaxValue) {
    if (-not $MondayChip) { throw 'Select Flake Chip A with Set-FlakeChip first.' }
    $targets = Get-MondayTargets
    if (-not $SeedPlane) { $SeedPlane = "$MondayChip/provisional-plane.json" }
    $token = Get-Date -Format yyyyMMdd-HHmmssfff
    $root = "$MondayChip/upper-edge-trial-$token"
    New-Item -ItemType Directory -Path $root -ErrorAction Stop | Out-Null
    Invoke-FFLab -m flakefinder.workflows.edge_focus_trial prepare $targets "$root/targets.json"
    $reviewed = Get-Content -Raw "$root/targets.json" | ConvertFrom-Json
    Read-Host 'At 50x center a visible rim of the selected chip and visually focus the upper surface just inside it' | Out-Null
    $start = New-MondayStart 50 edge-anchor
    Invoke-FFLab -m flakefinder.workflows.edge_focus_trial anchor $SeedPlane $start $MondayOptics "$root/seed-plane.json"
    if ((Get-Date) -ge $Deadline) { Write-Warning "Edge time box elapsed before pilot. See $root"; return }
    $runs = @(Invoke-FlakeEdgeTrialRoute $root pilot "$root/targets.json" edges $reviewed.pilot_ids -Diagnostic -Start $start)
    $review = "$root/pilot-review"
    Invoke-FFLab -m flakefinder.workflows.edge_focus_trial review "$root/targets.json" $review @runs
    foreach ($round in 1..2) {
        $status = Get-Content -Raw "$review/edge-review.json" | ConvertFrom-Json
        if (-not $status.pilot_missing.Count -or (Get-Date) -ge $Deadline) { break }
        if (-not $status.followup_ids.Count) { throw "No pilot replacement remains. Review $review and revise the 5x edge marks." }
        $runs += Invoke-FlakeEdgeTrialRoute $root "pilot-retry-$round" "$review/followups.json" alternatives $status.followup_ids -Diagnostic -Wider
        $review = "$root/pilot-retry-review-$round"
        Invoke-FFLab -m flakefinder.workflows.edge_focus_trial review "$root/targets.json" $review @runs
    }
    if ((Get-Content -Raw "$review/edge-review.json" | ConvertFrom-Json).pilot_missing.Count) {
        throw "The separated pilot did not qualify. Review $review before planning more motion."
    }
    if ((Get-Date) -ge $Deadline) { Write-Warning "Edge time box elapsed before perimeter. See $review"; return }
    $remaining = @($reviewed.edges | Where-Object { $_.id -notin $reviewed.pilot_ids } | ForEach-Object { $_.id })
    $runs += Invoke-FlakeEdgeTrialRoute $root perimeter "$root/targets.json" edges $remaining
    $review = "$root/perimeter-review"
    Invoke-FFLab -m flakefinder.workflows.edge_focus_trial review "$root/targets.json" $review @runs
    foreach ($round in 1..2) {
        $status = Get-Content -Raw "$review/edge-review.json" | ConvertFrom-Json
        if ($status.status -eq 'qualified' -or -not $status.followup_ids.Count -or (Get-Date) -ge $Deadline) { break }
        $runs += Invoke-FlakeEdgeTrialRoute $root "perimeter-retry-$round" "$review/followups.json" alternatives $status.followup_ids -Wider
        $review = "$root/perimeter-retry-review-$round"
        Invoke-FFLab -m flakefinder.workflows.edge_focus_trial review "$root/targets.json" $review @runs
    }
    if (Test-Path -LiteralPath "$review/edge-plane.json") {
        $approved = "$MondayChip/edge-review-upper-$token"
        New-Item -ItemType Directory -Path $approved -ErrorAction Stop | Out-Null
        Copy-Item -LiteralPath "$review/edge-plane.json" -Destination $approved
        Write-Host "Qualified edge plane: $approved/edge-plane.json"
    } else {
        Write-Warning "No edge plane qualified. Inspect $review/edge-review.json for rejected sites and independent residuals."
    }
}
function Initialize-FlakeChip([ValidateRange(0,120)][int]$EdgeMinutes = 0) {
    if (-not $MondayChip) { throw 'Select the chip in the current FlakeFinder session first.' }
    $overview = Get-MondayMosaicRecord overview5 5
    if (-not $overview) {
        Invoke-MondayOverview
    } elseif ($overview.status -ne 'complete') {
        Resume-MondayRun overview5
    }
    $overview = Get-MondayMosaicRecord overview5 5
    if (-not $overview -or $overview.status -ne 'complete') { throw 'Complete the 5x overview before fitting the chip outline.' }
    $path = Get-MondayTargets -IfAvailable
    $start = $overview.plan.start
    if ($path) { $marks = Get-Content -Raw -LiteralPath $path | ConvertFrom-Json }
    if (-not $path -or $marks.mounting_id -ne $MondayMount -or $marks.rotation_units -ne $start.stage_rotation_unit_code -or
        [Math]::Abs($marks.rotation - $start.stage_rotation_deg) -gt .02) {
        Find-MondayTargets -ConfirmCorners -EdgeReserves 3
    }
    if (-not (Get-MondayPlane -IfAvailable)) {
        if ($EdgeMinutes) { Test-FlakeChipEdges -Deadline (Get-Date).AddMinutes($EdgeMinutes) }
        else { Test-FlakeChipEdges }
    }
    $planePath = Get-MondayPlane -IfAvailable:($EdgeMinutes -gt 0)
    Write-Host "Chip outline: $(Get-MondayTargets). Focus plane: $planePath"
}
function Test-FlakeMosaic([switch]$RetryUnstablePair, [switch]$ArchivePng, [string]$FlatfieldProfile) {
    Invoke-FlakeMosaic 20 -Region -Native -PilotOnly -RetryUnstablePair:$RetryUnstablePair -ArchivePng:$ArchivePng -FlatfieldProfile $FlatfieldProfile
}
function Test-FlakeBackgroundProcessing {
    param([Parameter(Mandatory)][string]$Plan, [string]$FlatfieldProfile)
    if (-not $MondayChip) { throw 'Select the chip in the current FlakeFinder session first.' }
    $Plan = (Resolve-Path -LiteralPath $Plan).Path
    $record = Get-Content -Raw -LiteralPath $Plan | ConvertFrom-Json
    if ($record.image_format -ne 'tiff' -or $record.focus_half_um) {
        throw 'Use an ordinary TIFF raster plan from the current mounting.'
    }
    if ($record.start.mounting_id -ne $MondayMount) { throw 'Use the current chip mounting plan.' }
    $root = "$MondayChip/background-pilot-$(Get-Date -Format yyyyMMdd-HHmmssfff)"
    New-Item -ItemType Directory -Path $root -ErrorAction Stop | Out-Null
    $modes = @('tiff', 'png')
    if ($FlatfieldProfile) {
        $FlatfieldProfile = (Resolve-Path -LiteralPath $FlatfieldProfile).Path
        $modes += 'png-flatfield'
    }
    $measurements = foreach ($mode in $modes) {
        $options = @()
        if ($mode -ne 'tiff') { $options += '--archive-png' }
        if ($mode -eq 'png-flatfield') { $options += @('--flatfield-profile', $FlatfieldProfile) }
        $pose = $record.start.stage_mm -join ', '
        Read-Host "For $mode, restore $($record.recipe.objective)x, XY $pose mm and Z $($record.start.z_um) um at the approved start. Close other camera and stage clients" | Out-Null
        Invoke-MondayPilot $Plan "$root/$mode" -PilotOnly -Processing $options | Out-Host
        $run = Get-Content -Raw -LiteralPath "$root/$mode/run.json" | ConvertFrom-Json
        if ($run.status -notin @('complete', 'pilot_complete')) { throw "The $mode acquisition stopped. Review its journal." }
        $post = $run.attempts[-1].background_processing
        if ($post -and $post.status -eq 'failed') { throw "The $mode background worker failed. Review its journal." }
        [pscustomobject]@{Mode=$mode; Tiles=$run.tiles.Count; MeanTile_s=$run.pilot.mean_cycle_s;
            P95Tile_s=$run.pilot.p95_tile_s; BackgroundP95_s=$post.p95_background_s; Closeout_s=$post.closeout_s}
    }
    $measurements | Export-Csv -NoTypeInformation -Path "$root/timing.csv"
    $measurements | Format-Table -AutoSize
    Write-Host "Timing and original captures: $root"
}
function Invoke-FlakeDiagnosticStack([ValidateSet(20,50)][int]$Objective = 50,
    [ValidateSet('unfiltered','540nm','560nm','600nm')][string]$Band = 'unfiltered',
    [int[]]$Roi = @(), [switch]$ArchivePng, [string]$FlatfieldProfile) {
    if (-not $MondayChip) { throw 'Select the chip in the current FlakeFinder session first.' }
    if ($Roi.Count -ne 4) { throw 'Supply a native-pixel X Y width height crop containing the labelled terraces and adjoining oxide.' }
    $tag = "flake-stack-$($Objective)x-$Band-$(Get-Date -Format yyyyMMdd-HHmmssfff)"
    Read-Host "Set and record filter $Band, exposure, gain and fixed WB. Center the traceable flake and visually focus with $($Objective)x" | Out-Null
    $start = New-MondayStart $Objective $tag
    $envelope = Get-MondayEnvelope $Objective $start
    $half = if ($Objective -eq 20) { '4.0' } else { '3.2' }
    $step = if ($Objective -eq 20) { '.25' } else { '.20' }
    $initial = Get-Content -Raw "$start/observation.json" | ConvertFrom-Json
    $limits = (Get-Content -Raw $envelope | ConvertFrom-Json).scopes.scan.z_um
    $halfWidth = [double]::Parse($half,[Globalization.CultureInfo]::InvariantCulture)
    if ($initial.z_um-$halfWidth -lt $limits[0] -or $initial.z_um+$halfWidth -gt $limits[1]) {
        throw 'The wider stationary stack leaves the approved Z envelope.'
    }
    Write-Host "Measured center Z $($initial.z_um) um, half range $half um, step $step um, approved bounds $limits"
    Read-MondayYes 'Type YES after verifying the filter, exclusive control, fixed XY, and full Z bracket clearance'
    $processing = @()
    if ($ArchivePng) { $processing += '--archive-png' }
    if ($FlatfieldProfile) { $processing += @('--flatfield-profile', (Resolve-Path -LiteralPath $FlatfieldProfile).Path) }
    Invoke-FFLab -m flakefinder.workflows.friday stack $start "$MondayChip/$tag" --scope scan --envelope $envelope --half $half --step $step --frames 2 --stationary --full-frames --target-type flake --require-five --roi @Roi --approve-motion @processing
}
function Invoke-MondayFlakes([int]$Count=4) {
    $source = @('scan20-pinned','scan20','region20','scan10','region10','overview5') | Where-Object {
        (Test-Path "$MondayChip/$_/run.json") -and @((Get-Content -Raw "$MondayChip/$_/run.json" | ConvertFrom-Json).tiles).Count
    } | Select-Object -First 1
    if (-not $source) { throw 'Acquire a real-sample overview first' }
    $marks = "$MondayChip/flake-marks"
    Invoke-FFLab -m flakefinder.workflows.monday_targets flakes "$MondayChip/$source" $marks --count $Count
    $start = New-MondayStart 50 flakes50
    $plan = New-MondayPlan 50 flakes50 $start (Get-MondayPlane) @('--candidates',"$marks/targets.json",'--kind','flakes','--focus-half','1.2','--approach','.3')
    Invoke-MondayTargets $plan "$MondayChip/flakes50"
}
function Invoke-MondayTransfer {
    $root = "$MondayChip/switches"
    Read-Host 'At 50x center and focus one distinctive cross with adjacent bare substrate' | Out-Null
    Save-MondayPoint 50 "$root/reference" fiducial @('--template',(Get-MondayTemplate 50))
    Invoke-FFLab -m flakefinder.workflows.monday_campaign fiducial "$root/reference" $MondayOptics "$root/fiducial.json"
    foreach ($pass in 'pass-01','pass-02') {
        $source = "$root/reference"
        if ($pass -eq 'pass-02') {
            $source = "$root/reference-130"
            Save-MondayPoint 50 $source fiducial @('--exposure-from',"$root/reference",'--exposure-scale','1.3','--max-clipping','.01')
        }
        foreach ($mag in 20,10,5,50) {
            $visit = "$root/$pass/$mag"
            $half = @{5='12';10='4';20='2';50='1.2'}[$mag]
            Read-MondayYes "At the verified safe transfer pose switch manually to ${mag}x. Keep raw XY/Z before compensation. Type YES"
            Save-MondayPoint $mag "$visit/raw" fiducial @('--exposure-from',$source,'--max-clipping','.01')
            $env = Get-MondayEnvelope $mag "$visit/raw"
            $plan = "$visit/compensated-plan.json"
            Invoke-FFLab -m flakefinder.workflows.predicted_raster plan "$visit/raw" $MondayOptics (Get-MondayPlane) $plan --envelope $env `
                --candidates "$root/fiducial.json" --kind fiducials --template (Get-MondayTemplate $mag) --focus-half $half --approach .3
            Invoke-MondayTargets $plan "$visit/compensated"
            $fit = (Get-Content -Raw "$visit/compensated/run.json" | ConvertFrom-Json).tiles[0].focus_check
            if ($fit.feature.landing_offset_um) {
                $x, $y = $fit.feature.landing_offset_um
                Write-Host ('{0}x landing X={1:F2}, Y={2:F2}, radial={3:F2} um' -f $mag,$x,$y,[math]::Sqrt($x*$x+$y*$y))
            }
        }
    }
}
function Invoke-MondayLunch([ValidateSet('scan20','region20','region50','crosses50','scan10','region10','scan20-pinned','region50-pinned')][string]$Label, [int]$Minutes=55) {
    $plan = "$MondayChip/$Label-plan.json"
    $run = "$MondayChip/$Label"
    if ((Get-Content -Raw $plan | ConvertFrom-Json).capture_guard -eq 'next') {
        throw 'This is a supervised immediate-pair raster. Use Resume-MondayRun while present, or start a fresh guarded raster with -ForLunch.'
    }
    $budget = Invoke-FFLab -m flakefinder.workflows.predicted_raster budget $run --minutes $Minutes | ConvertFrom-Json
    $budget | Format-List | Out-Host
    if (-not $budget.fit_tiles) { throw 'No remaining tiles fit, or the route is complete' }
    $code = Get-MondayCode $plan
    $manifest = Get-Content -Raw "$run/run.json" | ConvertFrom-Json
    (Get-Content -Raw $plan | ConvertFrom-Json).sites | Select-Object -Skip (@($manifest.tiles).Count) -First $budget.fit_tiles |
        Select-Object id,feature_id,xy_mm,z_um,approach_um | Format-Table | Out-Host
    Read-MondayYes 'Type YES after facility permits unattended work and you confirm objective, independent stop, last pose, clearance and the displayed prefix'
    try {
        Invoke-FFLab -m flakefinder.workflows.predicted_raster run $plan $run --approve $code --resume --lunch --unattended-permitted --minutes $Minutes --limit $budget.fit_tiles
    } finally {
        $record = Get-Content -Raw "$run/run.json" | ConvertFrom-Json
        Write-Host "Lunch $($record.status). $(@($record.tiles).Count) committed tiles in $run"
    }
}
function Resume-MondayRun([string]$Label, [string[]]$Processing = @()) {
    $plan = "$MondayChip/$Label-plan.json"
    $run = "$MondayChip/$Label"
    $code = Get-MondayCode $plan
    (Get-Content -Raw "$run/run.json" | ConvertFrom-Json).tiles | Select-Object -Last 1 | Select-Object id,actual | Format-List
    Read-MondayYes 'Type YES after resolving any fault and re-establishing the last committed pose and room to continue the approved route'
    Invoke-FFLab -m flakefinder.workflows.predicted_raster run $plan $run --approve $code --resume --preview @Processing
}
function Compare-MondaySpeed([ValidateSet('overview5','scan10','scan20','region10','region20','region50')][string]$Label) {
    $basePlan = "$MondayChip/$Label-plan.json"
    $baseRun = "$MondayChip/$Label"
    $payload = Get-Content -Raw $basePlan | ConvertFrom-Json
    $pilot = (Get-Content -Raw "$baseRun/run.json" | ConvertFrom-Json).pilot
    if (-not $pilot -or $pilot.tiles -lt 12) { throw 'Capture a representative baseline pilot first' }
    $payload.start | Select-Object objective,stage_mm,z_um,stage_rotation_deg | Format-List | Out-Host
    Read-MondayYes 'Return to the exact saved starting pose along a reviewed route. Type YES before recording the matched start'
    $start = New-MondayStart $payload.start.objective "$Label-speed"
    $plan = "$MondayChip/$Label-speed-plan.json"
    Invoke-FFLab -m flakefinder.workflows.predicted_raster speed-plan $basePlan $start $plan --count $pilot.tiles --guard pinned
    $code = Get-MondayCode $plan
    Confirm-MondayPlan $plan
    $variant = "$MondayChip/$Label-speed"
    Invoke-FFLab -m flakefinder.workflows.predicted_raster run $plan $variant --approve $code --pilot $pilot.tiles
    Invoke-FFLab -m flakefinder.workflows.monday_campaign speed $baseRun $variant "$MondayChip/$Label-speed.json"
}
function Invoke-MondayNoiseBurst([ValidateSet(5,10,20,50)][int]$Mag, [ValidateRange(20,100)][int]$Frames=64) {
    $roi = @(Get-MondayNumbers 'Uniform bare SiO2 ROI X Y WIDTH HEIGHT in native image pixels' 4)
    Read-MondayYes 'Keep the stage still, leave scan exposure and gain unchanged, and close the viewer. Type YES'
    Invoke-FFLab -m flakefinder.workflows.color_test noise-burst --objective $Mag --frames $Frames --stats-roi @roi `
        --illumination $MondayLight --confirm-exclusive-control --output-root "$MondayChip/noise"
}
function Invoke-MondayHandoff {
    $root = "$MondayRoot/handoff"
    Set-MondayChip cross-A
    Read-MondayYes 'At the cleared holder and 50x, center and focus the optically unique A reference. Type YES'
    Save-MondayPoint 50 "$root/A-first" anchor-A @('--controller')
    Read-MondayYes 'Confirm cleared supervised corridor and change to the physically separate B chip. Center and focus B, then type YES'
    Set-MondayChip cross-B
    Save-MondayPoint 50 "$root/B" anchor-B @('--controller')
    Read-MondayYes 'Verify the same cleared corridor, return to A and center the same physical A feature. Type YES'
    Set-MondayChip cross-A
    Save-MondayPoint 50 "$root/A-return" anchor-A @('--controller')
    Invoke-FFLab -m flakefinder.workflows.monday_campaign handoff $root "$root/review.json"
}
function Export-MondayPresentation {
    $figures = "$MondayRoot/presentation-$(Get-Date -Format HHmmssfff)"
    $a = "$figures/cross-A"
    Invoke-FFLab -m flakefinder.workflows.monday_focus prior-plane $MondayFriday "$a/edge-plane.json"
    Invoke-FFLab -m flakefinder.workflows.monday_focus review "$a/edge-plane.json" "$a/focus" --prior --edge-run "$MondayFriday/chip-edge-focus"
    Invoke-FFLab -m flakefinder.analysis.monday_products archive $MondayFriday $MondayOptics "$a/edge-plane.json" "$a/overview5"
    Invoke-FFLab -m flakefinder.analysis.monday_products raster "$a/overview5" "$a/mosaic5" --validation "$a/focus/validation.json"
    $targetsA = "$a/targets"
    Invoke-FFLab -m flakefinder.workflows.monday_targets find "$a/overview5" $targetsA --template "$MondayFriday/objective-recovery/5/A0/template.png"
    $registrations = @("$targetsA/targets.json")
    foreach ($name in 'cross-B','sample') {
        Set-MondayChip $name
        $dest = "$figures/$name"
        if (-not (Test-Path "$MondayChip/overview5/run.json")) { Write-Warning "Missing $name overview"; continue }
        $target = Get-ChildItem "$MondayChip/target-review*/targets.json" -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($target) { $registrations += $target.FullName }
        $plane = Get-ChildItem "$MondayChip/edge-review*/edge-plane.json" -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        $validation = if ($name -eq 'sample') { "$MondayChip/flakes50" } else { "$MondayChip/crosses50" }
        $options = @()
        if ($plane) {
            $runOpts = @()
            $frozen = $plane.FullName
            if (Test-Path "$validation/run.json") {
                $runOpts += @('--validation',$validation)
                $frozen = (Get-Content -Raw "$validation/run.json" | ConvertFrom-Json).plan.plane_source
            }
            $edgeRuns = @(Get-ChildItem "$MondayChip/edges50*/run.json" -File | ForEach-Object DirectoryName)
            foreach ($r in $edgeRuns) { $runOpts += @('--edge-run',$r) }
            Invoke-FFLab -m flakefinder.workflows.monday_focus review $frozen "$dest/focus" @runOpts
            $options = @('--validation',"$dest/focus/validation.json",'--plane',$frozen)
        }
        Invoke-FFLab -m flakefinder.analysis.monday_products raster "$MondayChip/overview5" "$dest/mosaic5" @options
        $runs = @("$MondayChip/overview5")
        foreach ($r in 'scan10','region10','scan20','scan20-pinned','region20','region50','region50-pinned','flakes50') {
            if (-not (Test-Path "$MondayChip/$r/run.json")) { continue }
            $raw = Get-Content -Raw "$MondayChip/$r/run.json" | ConvertFrom-Json
            if (-not @($raw.tiles).Count) { continue }
            $runs += "$MondayChip/$r"
            if ($r -ne 'flakes50') { Invoke-FFLab -m flakefinder.analysis.monday_products raster "$MondayChip/$r" "$dest/$r" }
        }
        if (Test-Path "$MondayChip/flake-marks/targets.json") {
            Invoke-FFLab -m flakefinder.analysis.monday_products nested "$dest/nested" @runs --targets "$MondayChip/flake-marks/targets.json"
        }
        if (Test-Path "$MondayChip/switches/pass-01") {
            Invoke-FFLab -m flakefinder.workflows.monday_campaign transfer "$MondayChip/switches" $MondayOptics "$dest/objective-transfer"
        }
        if (Test-Path "$MondayChip/direction50/run.json") {
            Invoke-FFLab -m flakefinder.workflows.monday_campaign direction "$MondayChip/direction50" "$dest/direction-review.json"
        }
    }
    Invoke-FFLab -m flakefinder.workflows.monday_campaign registration "$figures/chip-registration.json" @registrations
    Invoke-FFLab -m flakefinder.workflows.monday_campaign throughput $MondayRoot "$figures/throughput"
    Write-Host "Presentation products: $figures"
}
