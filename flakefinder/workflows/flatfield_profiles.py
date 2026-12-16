"""Package an independently validated flat field or capture a supervised manual dither."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image

from flakefinder.hardware.camera import LINEAR_SCENE, ConstantSettings, acquire_frames, first_scene_frame, require_scene
from flakefinder.imaging.images import read_image, write_json, write_tiff
from flakefinder.imaging.flatfield import FlatFields
from flakefinder.calibration.map_recipe import example, read_recipe, Z_TOL
from flakefinder.calibration.objective_review import profile, verify_profile
from flakefinder.workflows.flatfield_review import apply_gain
from flakefinder.workflows.friday import check_pose, read_pose
from flakefinder.workflows.recover_map import devices


def package(archive, output):
    area=archive/"dither20/blue-flake"
    measured=read_recipe(area/"manifest.json")
    report=read_recipe(archive/"dither20-comparison.json")
    source=archive/"dither20-reviewed/center_3x3-gain.npy"
    setting=profile(dict(metadata=measured["sites"][0]["metadata"],
                         illumination="unfiltered current mounting"))
    for site in measured["sites"]:
        verify_profile(site["metadata"],setting)
    gain=np.load(source,allow_pickle=False)
    if list(gain.shape[::-1])!=measured["frame_wh"] or not np.isfinite(gain).all() or gain.min()<=0:
        raise ValueError("Archived gain differs from native positive sensor geometry")
    output.mkdir(parents=True,exist_ok=False)
    path=output/"shared-gain.npy"
    shutil.copyfile(source,path)
    write_json(output/"profile.json",dict(objective=20,frame_wh=measured["frame_wh"],camera=setting,
        gain_file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        source="2 December 2026 Flake Chip A physical blue-flake dither, center 3x3 fit",
        independent_validation="2 December physical quiet-substrate dither, 325 pairs",
        uncorrected=report["forward_raw"],corrected=report["forward_3x3"],
        policy="Same original channels multiplied by one gain before stitching, float32"))
    return setting


def image_metadata(path):
    if path.suffix.lower() in (".tif",".tiff"):
        import tifffile
        with tifffile.TiffFile(path) as image:
            return json.loads(image.pages[0].description)
    with Image.open(path) as image:
        if "Description" in image.info:
            return json.loads(image.info["Description"])
        d=json.loads(image.info["TIFF_metadata"])
        tag=next(row["value"] for row in d["tags"] if row["code"]==270)
        return json.loads(tag.replace(r'\"','"') if tag.startswith(r'{\"') else tag)


def correct(args):
    record=read_recipe(args.profile)
    if args.objective!=record["objective"] or args.illumination!=record["camera"]["illumination"]:
        raise ValueError("Objective or operator-recorded optical profile differs")
    metadata=image_metadata(args.image)
    verify_profile(metadata,record["camera"])
    gain=args.profile.parent/record["gain_file"]
    if hashlib.sha256(gain.read_bytes()).hexdigest()!=record["sha256"]:
        raise ValueError("Shared gain content differs from the manifest checksum")
    corrected=apply_gain(read_image(args.image),np.load(gain,allow_pickle=False))
    with args.output.open("xb") as file:
        np.save(file,corrected,allow_pickle=False)


def measure(args):
    """Derive a calibrated intensity image from any recorded native RGB frame."""
    journal = read_recipe(args.journal)
    context = journal.get("context",journal)
    metadata = image_metadata(args.image)
    calibration = FlatFields().measurement([metadata.get("camera",metadata)],context)
    native = read_image(args.image)
    if calibration.field:
        corrected = calibration.saved_pixels(native,args.native_roi or journal.get("roi_xywh",context.get("roi_xywh")))
        intensities = dict(corrected_dn=corrected)
    else:
        intensities = dict(native_dn=native)
    with args.output.open("xb") as stream:
        np.savez_compressed(stream,**intensities,native_clipping=native==np.iinfo(native.dtype).max,
                            flatfield_sha256=calibration.evidence()["sha256"] or "",
                            flatfield_status=calibration.status,native_file=str(args.image))


def capture(args):
    """The operator positions each site with the installed controls."""
    planned=read_recipe(args.grid)
    if planned["grid_size"]!=3 or not args.exclusive:
        raise ValueError("Use the reviewed 3x3 plan with exclusive microscope access")
    cfg=example(planned["objective"])
    args.output.mkdir(parents=True,exist_ok=False)
    record=dict(planned,sites=[],provenance=args.mounting+" / "+args.illumination+" / "+args.region,
                image_root=str(args.output.resolve()),status="incomplete")
    expected_pose=None
    expected_profile=None
    for target in planned["sites"]:
        print(f'{target["id"]}  X {target["stage_mm"][0]:.4f}  Y {target["stage_mm"][1]:.4f} mm')
        from flakefinder.runtime import operator_input
        reply=operator_input(f"{target['id']}: X {target['stage_mm'][0]:.4f}, Y {target['stage_mm'][1]:.4f} mm. "
                             "Position using cleared manual controls; keep Z fixed. Close other camera/stage clients and confirm [q to stop]. ")
        if reply.strip().lower()=="q":
            record.update(status="cancelled")
            write_json(args.output/"manifest.json",record)
            from flakefinder.runtime import Cancelled
            raise Cancelled("Operator ended flat-field acquisition")
        with devices(cfg,None,False,live=False) as (camera,xy,z,verify,slot):
            initial=read_pose(xy,z,verify)
            if np.linalg.norm(np.subtract(initial["stage_mm"],target["stage_mm"]))>.02:
                raise RuntimeError("Measured XY differs from planned site by more than 20 um")
            if expected_pose is None:
                expected_pose=initial
            check_pose(initial,dict(expected_pose,stage_mm=initial["stage_mm"]))
            count=5 if target["id"].startswith("center") or target["grid_rc"] in ([0,0],[1,0]) else 3
            burst=[]
            guard=ConstantSettings()
            first = first_scene_frame(camera,args.expect_scene)
            for frame in acquire_frames(camera,count,first=first,mode="fresh"):
                guard.check(frame)
                setting=profile(dict(metadata=frame.metadata,illumination=args.illumination))
                if setting["color"]!=1 or list(frame.pixels.shape[1::-1])!=planned["frame_wh"]:
                    raise ValueError("Acquire full native RGB24")
                require_scene(frame.metadata, args.expect_scene)
                if expected_profile is None:
                    expected_profile=setting
                verify_profile(frame.metadata,expected_profile)
                burst.append(frame)
            actual=read_pose(xy,z,verify)
            check_pose(actual,initial,tolerance=Z_TOL)
        paths=[f'{target["id"]}/rgb_{k+1}.tif' for k in range(count)]
        for path,frame in zip(paths,burst,strict=True):
            write_tiff(args.output/path,frame.pixels,frame.metadata)
        record["sites"].append(dict(target,stage_mm=actual["stage_mm"],commanded_stage_mm=target["stage_mm"],
                                    pose=actual,slot=slot,images=paths,frames=[f.metadata for f in burst]))
        write_json(args.output/"manifest.json",record)
    record.update(status="complete",imaging_profile=expected_profile)
    write_json(args.output/"manifest.json",record)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    pack=sub.add_parser("package-20x")
    for arg in ("archive","output"):pack.add_argument(arg,type=Path)
    app=sub.add_parser("apply")
    for arg in ("profile","image","output"):app.add_argument(arg,type=Path)
    app.add_argument("--objective",required=True,type=int)
    app.add_argument("--illumination",required=True)
    measured = sub.add_parser("measure",help="Export intensities, calibration status and the native clipping mask")
    for arg in ("image","journal","output"):
        measured.add_argument(arg,type=Path)
    measured.add_argument("--native-roi",nargs=4,type=int,metavar=("X","Y","W","H"))
    take=sub.add_parser("capture-manual")
    for arg in ("grid","output"):take.add_argument(arg,type=Path)
    for field in ("mounting","illumination","region"):take.add_argument("--"+field,required=True)
    take.add_argument("--exclusive",action="store_true",required=True)
    take.add_argument("--expect-scene",type=int,choices=(16,LINEAR_SCENE),default=LINEAR_SCENE,
                      help="Select and verify the Nikon scene code (default: 80, Linear)")
    args=parser.parse_args(argv)
    if args.command=="package-20x":package(args.archive,args.output)
    elif args.command=="apply":correct(args)
    elif args.command=="measure":measure(args)
    else:capture(args)


if __name__=="__main__":
    main()
