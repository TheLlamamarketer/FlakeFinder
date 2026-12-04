$ErrorActionPreference='Stop'
Set-Location -LiteralPath 'Z:\PO BOX\Alexander\flakefinder'
$env:PYTHONPATH=(Get-Location).Path
$out='C:\src\flakefinder\dec04-candidate'
$t=Join-Path ([IO.Path]::GetTempPath()) 'dec04-candidate-turret.py'
function CheckExit {if($LASTEXITCODE){throw "Previous program exited $LASTEXITCODE"}}
if(Get-Process | Where-Object {$_.ProcessName -match 'LabVIEW|NIS-Elements|NISBR|KsCam'}){throw 'Another camera owner is present'}
if(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {$_.CommandLine -match 'calibration\s+view|predicted_raster\s+run|recover_map.*scan'}){throw 'Another Python acquisition client is present'}

$runner=Join-Path $out 'run-edge-linear.py'
@'
from Nikon_test.calibration import upper_chip_edge as u
from Nikon_test import predicted_raster as r
def linear_rim(image, matrix, tangent, inside):
    return original(image.astype('float32') * 3, matrix, tangent, inside)
original=u.substrate_roi
u.substrate_roi=linear_rim
raise SystemExit(r.main())
'@ | Set-Content -LiteralPath $runner -Encoding UTF8
$source=Join-Path $out 'edge-overview-10x'
$new=Join-Path $out 'edge-linear-final'
New-Item -ItemType Directory -Path $new -ErrorAction Stop | Out-Null
Copy-Item -LiteralPath (Join-Path $source 'targets.json'),(Join-Path $source 'seed-plane.json') -Destination $new
& {
    $edge=Join-Path $out 'edge-linear-final'
    $point=Join-Path $edge 'edge-start-50x'
    $env50=Join-Path $edge 'edge-envelope-50x.json'
    $opt='C:\src\flakefinder\flake-session-20261202\optics50.json'
    $targets=Join-Path $edge 'targets.json'
    $seed=Join-Path $edge 'seed-plane.json'
    function Run-Edge($Label,$Ids,$Diagnostic,$InputTargets,$Kind) {
        $point=Join-Path $edge "$Label-start-live"
        $env50=Join-Path $edge "$Label-envelope-live.json"
        python -m Nikon_test.friday point 50 $point --mounting dec04-R61.113 --feature upper-edge-trial --illumination 'operator-confirmed white light, unfiltered' --exclusive | Out-Host
        CheckExit
        python -m Nikon_test.friday envelope $point $env50 --approved-by 'operator approval in current lab session' --scan-xy 44 54.7 19.05 31.4 --scan-z 613 648 | Out-Host
        CheckExit
        $plan=Join-Path $edge "$Label-plan.json"
        $run=Join-Path $edge $Label
        $args2=@('--focus-half','4','--approach','.30','--require-five','--image-format','tiff')
        if ($Diagnostic) {$args2+='--direction-diagnostic'}
        python $runner plan $point $opt $seed $plan --envelope $env50 --candidates $InputTargets --kind $Kind @args2 --ids @Ids | Out-Host
        CheckExit
        $code = python -c "from Nikon_test.predicted_raster import approval; from Nikon_test.calibration.map_recipe import read_recipe; import sys; print(approval(read_recipe(sys.argv[1])))" $plan
        CheckExit
        python $runner run $plan $run --approve "$code" --preview | Out-Host
        CheckExit
        if ((Get-Content -Raw (Join-Path $run 'run.json') | ConvertFrom-Json).status -ne 'complete') { throw 'Operator stopped or the edge route failed' }
        $run
    }
    $marks=Get-Content -Raw $targets | ConvertFrom-Json
    $pilot = Run-Edge 'pilot' @($marks.pilot_ids) $true $targets 'edges'
    $runs=@($pilot)
    $review=Join-Path $edge 'pilot-review'
    python -m Nikon_test.edge_focus_trial review $targets $review @runs
    CheckExit
    $deadline=(Get-Date).AddMinutes(12)
    for ($i=1; $i -le 2 -and (Get-Date) -lt $deadline; $i++) {
        $status=Get-Content -Raw (Join-Path $review 'edge-review.json') | ConvertFrom-Json
        if (!$status.pilot_missing.Count -or !$status.followup_ids.Count) { break }
        $runs+=Run-Edge "pilot-retry-$i" @($status.followup_ids) $true (Join-Path $review 'followups.json') 'alternatives'
        $review=Join-Path $edge "pilot-retry-review-$i"
        python -m Nikon_test.edge_focus_trial review $targets $review @runs
        CheckExit
    }
    if ((Get-Content -Raw (Join-Path $review 'edge-review.json') | ConvertFrom-Json).pilot_missing.Count) {
        Write-Output "Pilot unresolved, saved results at $review"
        return
    }
    $remain=@($marks.edges | Where-Object { $_.id -notin $marks.pilot_ids } | ForEach-Object { $_.id })
    $runs+=Run-Edge 'perimeter' $remain $false $targets 'edges'
    $review=Join-Path $edge 'perimeter-review'
    python -m Nikon_test.edge_focus_trial review $targets $review @runs
    CheckExit
    for ($i=1; $i -le 2 -and (Get-Date) -lt $deadline; $i++) {
        $status=Get-Content -Raw (Join-Path $review 'edge-review.json') | ConvertFrom-Json
        if ($status.status -eq 'qualified' -or !$status.followup_ids.Count) { break }
        $runs+=Run-Edge "perimeter-retry-$i" @($status.followup_ids) $false (Join-Path $review 'followups.json') 'alternatives'
        $review=Join-Path $edge "perimeter-retry-review-$i"
        python -m Nikon_test.edge_focus_trial review $targets $review @runs
        CheckExit
    }
    $review
}

$plane=Get-ChildItem (Join-Path $out 'edge-linear-final') -Recurse -Filter edge-plane.json | Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
$work=Join-Path $out 'final-raster-20x'
New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
if (!$plane) {
    $plane=Join-Path $work 'fixed-z-timing-control.json'
    '{"mounting_id":"dec04-R61.113","stage_rotation_deg":61.113,"stage_rotation_unit_code":2,"plane":{"coefficients":[0,0,626.70],"origin_xy_mm":[49.7319,26.5134]},"selected":"fixed-Z timing control, no qualified rim plane"}' | Set-Content -Encoding UTF8 -LiteralPath $plane
}
@'
from types import SimpleNamespace
import numpy as np
from Nikon_test.calibration.config import MotionSettings
from Nikon_test.calibration.focus_experiment import real_z,read_active_objective
from Nikon_test.calibration.motion import TangoXY
from Nikon_test.calibration.viewer_stage import jog_xy,verify_tango_port,check_nosepiece,switch_objective
from Nikon_test.calibration.camera import NikonCamera,processing_codes
from Nikon_test.recover_map import checked_rotation
cfg=SimpleNamespace(z_min=613.,z_max=650.,timeout=10.,tolerance=.02,command_units_per_um=20,settle=.1)
verify_tango_port('COM7')
with real_z(cfg,connect=True) as z, TangoXY(MotionSettings(xy_port='COM7',xy_baud=9600)) as xy:
    x=np.array(xy.position_native()); h=z.position();r,_=checked_rotation(xy,2)
    if not (44<=x[0]<=54.7 and 19.05<=x[1]<=31.4 and abs(r-61.113)<.02 and read_active_objective(z.owner)[0]==4):
        raise RuntimeError('Unexpected pose between the edge and raster runs')
    check_nosepiece(z.owner.Nosepiece,z)
    move=switch_objective(z.owner.Nosepiece,z,{1:5,2:10,3:20,4:50,5:100},4,3,h)
    height=move['final_z_um']
    target=[49.7319,26.5134]
    for axis in (0,1):
        if abs(x[axis]-target[axis])>.0001:
            _,_,p=jog_xy(xy,axis,target[axis]-x[axis],(44,54.7,19.05,31.4),.05)
            x=np.array(p)
        if abs(z.position()-height)>.02: raise RuntimeError('Stage Z changed during the low-magnification transfer')
    z.move(630.55,expected_z=height)
with NikonCamera() as camera:
    first=camera.next_frame(4)
    if processing_codes(first.metadata)['scene']!=80:
        camera._set_integer_features([(26,80)],'scene preset')
    camera.set_gain(200);camera.set_white_balance(322,98);camera.set_exposure(30000)
    for _ in range(25):
        m=camera.next_frame(3).metadata
        if processing_codes(m)['scene']==80 and m['exposure_us']==30000: break
    else: raise RuntimeError('No verified 30 ms Linear raster profile')
'@ | python -
CheckExit
$opt20='C:\src\flakefinder\flake-session-20261202\optics20.json'
foreach($mode in @('tiff','background-png')){
    $point=Join-Path $work "$mode-start"
    $env20=Join-Path $work "$mode-envelope.json"
    $plan=Join-Path $work "$mode-plan.json"
    python -m Nikon_test.friday point 20 $point --mounting dec04-R61.113 --feature local-textured-raster --illumination 'operator-confirmed white light, unfiltered' --exclusive
    CheckExit
    python -m Nikon_test.friday envelope $point $env20 --approved-by 'operator approval in current lab session' --scan-xy 48.5 51 25.4 27.8 --scan-z 621 641
    CheckExit
    python -m Nikon_test.predicted_raster plan $point $opt20 $plane $plan --envelope $env20 --rect 49.06 50.41 25.84 27.15 --grid camera --overlap .35 --coordinated --image-format tiff --background-writes
    CheckExit
    $code = python -c "from Nikon_test.predicted_raster import approval; from Nikon_test.calibration.map_recipe import read_recipe; import sys; print(approval(read_recipe(sys.argv[1])))" $plan
    CheckExit
    $extras=@(); if($mode -eq 'background-png'){$extras+='--archive-png'}
    python -m Nikon_test.predicted_raster run $plan (Join-Path $work $mode) --approve "$code" --preview --pilot 16 @extras
    CheckExit
}
python -m Nikon_test.reports.monday_products raster (Join-Path $work 'tiff/run.json') (Join-Path $work 'stitched') --sharper-pair --average-verified-pairs --native-tiles
CheckExit
'Automated final batch complete'
