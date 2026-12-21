"""Extract repeat-aware RGB profiles from the archived Nikon image crops."""

import argparse
import csv
import json
from pathlib import Path

from flakefinder.history import history_path

import numpy as np

from flakefinder.imaging.images import read_image
from flakefinder.optics.datasets import catalogue,read_json
from flakefinder.optics import edge_profiles


def write_rows(path, rows):
    if not rows:
        return
    names = list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w",newline="",encoding="utf-8") as file:
        writer = csv.DictWriter(file,fieldnames=names)
        writer.writeheader()
        writer.writerows(rows)


def selected(row):
    path = row["manifest"]
    return (("filter-cross50/" in path or "/objective-points/" in path or "/objective-recovery/" in path
             or "/cross-footprint-check/" in path or "dense_z_" in path)
            and row["heights"] >= 5 and row["pixel_to_stage_um"] is not None)


def extract(root, dataset, frames):
    reference = max(frames,key=lambda row:row["z_score"] or 0)
    dense = "dense_z_" in dataset["manifest"]
    if dense:
        # Retain dense near-focus sampling and farther points for diffraction validation.
        center = reference["measured_z_um"] if reference["z_score"] else 624.
        frames = [r for r in frames if abs(r["measured_z_um"]-center)<=12
                  or abs(r["measured_z_um"]-center)<=30 and r["measured_z_um"]%2 == 0]

    def pixels(path):
        image = read_image(path)
        # Cross ROI taught for this particular full-field dense archive.
        return image[826:1210,1252:1636] if dense else image

    reference_file = root/reference["image"]
    if dense and (reference_file.parent/"reference.png").is_file():
        reference_file = reference_file.parent/"reference.png"
    image = pixels(reference_file)
    wl = dataset["wavelength_nm"]
    channel = (2 if wl<490 else 1 if wl<590 else 0) if wl else None
    geometry = edge_profiles.cross_edges(image,channel=channel)
    if len(geometry) < 2:
        raise ValueError("fewer than two straight edges")
    half_width = {5:4.,10:6.,20:10.,50:17.}[dataset["objective"]]
    x = np.linspace(-half_width,half_width,97)
    norm = np.array([e.normal_xy for e in geometry])
    pitch = np.linalg.norm(norm@np.asarray(dataset["pixel_to_stage_um"]).T,axis=1)
    raw,centered,shifts,clipping = [],[],[],[]
    for frame in frames:
        frame_pixels = pixels(root/frame["image"])
        if frame_pixels.shape != image.shape:
            raise ValueError("frame geometry changed within the sweep")
        rows = [edge_profiles.sample(frame_pixels,spec,x) for spec in geometry]
        profiles,clip = map(np.asarray,zip(*rows,strict=True))
        shifted,offset = [],[]
        for profile in profiles:
            dominant = channel if channel is not None else int(np.argmax(
                abs(np.median(profile[:12],axis=0)-np.median(profile[-12:],axis=0))))
            curve,delta = edge_profiles.align(x,profile,dominant,max(2.,half_width*.30))
            shifted.append(curve)
            offset.append(delta)
        raw.append(profiles)
        clipping.append(clip)
        centered.append(shifted)
        shifts.append(offset)
    raw,centered,clipping,shifts = [np.asarray(arr,np.float32) for arr in (raw,centered,clipping,shifts)]
    z = np.array([f["measured_z_um"] for f in frames])
    noise = [np.std(raw[i]-raw[i+1],axis=1)/np.sqrt(2) for i in range(len(z)-1)
             if z[i]==z[i+1] and frames[i]["repeat"] != frames[i+1]["repeat"]]
    return dict(x_px=x,z_um=z,raw=raw,aligned=centered,shift_px=shifts,clipping_fraction=clipping,
                edge_names=np.array([e.name for e in geometry]),pitch_um=pitch,
                repeat_profile_noise_dn=np.median(noise,axis=0) if noise else np.full((len(geometry),3),np.nan),
                source_image=np.array([f["image"] for f in frames]),centers_xy=np.array([e.center_xy for e in geometry]),
                normal_xy=norm,tangent_xy=np.array([e.tangent_xy for e in geometry]),
                half_length_px=np.array([e.half_length_px for e in geometry]))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--optics",type=Path)
    p.add_argument("--include",action="append",default=[],
                   help="Also extract a catalogued cross stack whose manifest contains this text")
    args = p.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=False)
    optics = read_json(args.optics or history_path(args.archive, "2026-11-30/objectives.json"))
    datasets,frames,canonical = catalogue(args.archive,optics)
    write_rows(args.output/"datasets.csv",datasets)
    write_rows(args.output/"frames.csv",frames)
    prepared = []
    for row in datasets:
        requested = any(token in row["manifest"] for token in args.include)
        if (not selected(row) and not requested) or row["sweep"] not in canonical:
            continue
        if row["heights"]<5 or row["pixel_to_stage_um"] is None:
            prepared.append(dict(row,rejection="Need five heights and calibrated objective sampling"))
            continue
        try:
            profile = extract(args.archive,row,canonical[row["sweep"]])
        except (OSError,ValueError,KeyError) as error:
            prepared.append(dict(row,rejection=str(error)))
            continue
        name = f"profiles-{len(prepared):03d}.npz"
        np.savez_compressed(args.output/name,**profile)
        prepared.append(dict(row,profile=name,extracted_frames=len(profile["raw"]),
                             reference_setup="geometry from one high-edge-energy frame of this sweep"))
    (args.output/"prepared.json").write_text(json.dumps(prepared,indent=2),encoding="utf-8")
    print(f"{len(datasets)} sweep records, {len(frames)} frame records, {sum('profile' in r for r in prepared)} profile sweeps")


if __name__ == "__main__":
    main()
