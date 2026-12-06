import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
import tifffile

sys.path.insert(0, str(Path.cwd()))
from flakefinder.analysis.monday_products import render
from flakefinder.analysis.overlap_registration import refine_raster, saved_field


def source_map(archive, output, mag):
    raw = archive / f"mosaic{mag}"
    name = f"mosaic{mag}-review"
    archived = archive / name / "source-tiles.json"
    local = output / name / "source-tiles.json"
    if archived.is_file():
        return raw, json.loads(archived.read_text(encoding="utf-8"))
    if local.is_file():
        mapping = json.loads(local.read_text(encoding="utf-8"))
        if Path(mapping["image_root"]).resolve() == raw.resolve():
            return raw, mapping
    with tempfile.TemporaryDirectory() as temp:
        review = Path(temp) / name
        render(raw, review)
        return raw, json.loads((review/"source-tiles.json").read_text(encoding="utf-8"))


def warp_mosaic(archive, output, mag, scratch, registration_path=None):
    raw, mapping = source_map(archive, output, mag)
    matrix = np.asarray(mapping["pixel_to_stage_um"])
    w, h = mapping["frame_wh"]
    corners = np.array([[0, 0], [w-1, 0], [0, h-1], [w-1, h-1]])
    mid = np.array([w-1, h-1]) / 2
    footprint = (corners-mid) @ matrix.T
    sites = mapping["tiles"]
    run_path = raw / "run.json"
    run_sha256 = hashlib.sha256(run_path.read_bytes()).hexdigest()
    if registration_path is None:
        cached = output / f"mosaic{mag}-registration" / "registration.json"
        if cached.is_file() and json.loads(cached.read_text(encoding="utf-8"))["source_run_sha256"] == run_sha256:
            registration_path = cached
    registration = mapping.get("registration")
    centers = 1000 * np.asarray([site["registered_center_mm"] for site in sites])
    if registration_path is not None:
        recipe = json.loads(registration_path.read_text(encoding="utf-8"))
        if (recipe.get("objective", 50) != mag or recipe["source_run_sha256"] != run_sha256
                or recipe["source_ids"] != [site["id"] for site in sites]):
            raise ValueError("Registration does not match the saved source fields")
        centers = 1000 * np.asarray(recipe["registered_centers_mm"], dtype=float)
        if centers.shape != (len(sites), 2) or not np.isfinite(centers).all():
            raise ValueError("Registration has missing or invalid field positions")
        method = recipe["selected"]
        baseline = recipe.get("baseline", "stage")
        if method == baseline:
            raise ValueError("Registration did not improve on the previous geometry on held-out overlaps")
        registration = dict(method=method, file=str(registration_path.resolve()),
                            locked_test_pairs=recipe["locked_test_pairs"],
                            baseline=baseline, baseline_error=recipe["models"][baseline],
                            registered_error=recipe["models"][method])
    elif not isinstance(registration, dict):
        # Older review manifests contain only coarse centers. Validate
        # against the native source images before publishing them again.
        run = json.loads(run_path.read_text(encoding="utf-8"))
        raw_tiles = {tile["id"]: tile for tile in run["tiles"]}
        run["tiles"] = [raw_tiles[site["id"]] for site in sites]
        offset = np.asarray(run["plan"]["parcentric_vs_50_um"])
        measured = np.array([tile["actual"]["stage_mm"] for tile in run["tiles"]]) - offset / 1000
        refined, registration, _ = refine_raster(lambda index: saved_field(raw, sites[index]),
                                                 measured, matrix, run, prior_centers=centers/1000)
        if refined is None:
            registration["selected"] = "previous export" if mag != 50 else "stage"
            print(f"{mag}x: {registration['status']}; {registration['selected']} placement needs seam review.",
                  flush=True)
            if mag == 50:
                centers = 1000 * measured
        else:
            centers = 1000 * refined
    low = centers.min(axis=0) + footprint.min(axis=0)
    high = centers.max(axis=0) + footprint.max(axis=0)
    pitch = np.linalg.svd(matrix, compute_uv=False).min()
    width, height = np.ceil((high-low)/pitch).astype(int) + 1
    origin = np.array([low[0], high[1]])
    scale = np.diag([1, -1]) / pitch
    linear = scale @ matrix
    positions = (centers-origin) @ scale.T
    canvas = np.memmap(scratch / "rgb", mode="w+", dtype="uint8", shape=(height, width, 3))
    # Zero encodes empty. At a covered output pixel, larger weights are closer to a field center.
    weights = np.memmap(scratch / "weights", mode="w+", dtype="float32", shape=(height, width))
    gain = None
    if mag == 20:
        gain = np.load(archive / "dither20-reviewed" / "full-gain.npy", allow_pickle=False)
    mask_source = np.ones((h, w), np.uint8)
    print(f"{mag}x: stitching {len(sites)} fields at {width} x {height}", flush=True)
    for index, (site, center) in enumerate(zip(sites, positions, strict=True), 1):
        translation = center-linear @ mid
        boundary = corners @ linear.T + translation
        x0, y0 = np.maximum(0, np.floor(boundary.min(axis=0)).astype(int))
        x1, y1 = np.minimum([width, height], np.ceil(boundary.max(axis=0)).astype(int)+1)
        transform = np.column_stack((linear, translation-[x0, y0]))
        patch_size = (x1-x0, y1-y0)
        rgb = saved_field(raw, site)
        if gain is not None:
            peak = np.maximum(np.maximum(rgb[...,0], rgb[...,1]), rgb[...,2])
            factor = np.minimum(gain, np.float32(255)/np.maximum(1, peak))
            rgb = np.rint(rgb * factor[..., None]).astype(np.uint8)
        pixels = cv2.warpAffine(rgb, transform, patch_size, borderMode=cv2.BORDER_REPLICATE)
        mask = cv2.warpAffine(mask_source, transform, patch_size, flags=cv2.INTER_NEAREST)
        xdist = (np.arange(x0, x1, dtype=np.float32)-center[0])**2
        ydist = (np.arange(y0, y1, dtype=np.float32)-center[1])**2
        weight = np.float32(1) / (np.float32(1) + ydist[:, None]+xdist)
        previous = weights[y0:y1, x0:x1]
        use = (weight > previous) & mask.astype(bool)
        np.copyto(canvas[y0:y1, x0:x1], pixels, where=use[..., None])
        np.copyto(previous, weight, where=use)
        if index % 50 == 0:
            print(f"{mag}x: {index}/{len(sites)} fields", flush=True)
    del previous, weights
    info = dict(objective=mag, fields=len(sites), width_px=int(width), height_px=int(height),
                um_per_pixel=float(pitch), top_left_stage_xy_um=origin.tolist(), axes="right +X, up +Y",
                source_archive=str(raw), registration=registration,
                coordinate_reference=(f"image-registered layout with nominal {mag}x pixel scale"
                                      if registration.get("selected", registration.get("method")) != "stage"
                                      else "original stage coordinate frame"),
                resampling="bilinear from nearest field center", uncovered_pixels="black",
                flatfield="forward 20x full dither with shared display multiplier" if gain is not None else None)
    return canvas, info


def downsample(source, path):
    h, w = source.shape[:2]
    result = np.memmap(path, mode="w+", dtype="uint8", shape=((h+1)//2, (w+1)//2, 3))
    for y in range(0, h, 1024):
        for x in range(0, w, 1024):
            block = source[y:y+1024, x:x+1024]
            height, width = (block.shape[0]+1)//2, (block.shape[1]+1)//2
            result[y//2:y//2+height, x//2:x//2+width] = cv2.resize(
                block, (width, height), interpolation=cv2.INTER_AREA)
    return result


def tiff_tiles(image, size):
    h, w = image.shape[:2]
    for y in range(0, h, size):
        for x in range(0, w, size):
            block = image[y:y+size, x:x+size]
            tile = np.zeros((size, size, 3), np.uint8)
            tile[:block.shape[0], :block.shape[1]] = block
            yield tile


def export(archive, output, mag, *, destination, replace=False, registration_path=None):
    stem = f"flake-chip-A-{mag}x"
    target = destination / f"{stem}.ome.tif"
    if target.exists() and not replace:
        raise FileExistsError(target)
    partial = target.with_suffix(".partial")
    with tempfile.TemporaryDirectory(dir=destination, prefix=f"scratch-{mag}x-") as work:
        scratch = Path(work)
        level, info = warp_mosaic(archive, output, mag, scratch, registration_path)
        levels = max(0, int(np.ceil(np.log2(max(level.shape[:2])/1024))))
        pitch = info["um_per_pixel"]
        try:
            with tifffile.TiffWriter(partial, bigtiff=True, ome=True) as writer:
                for index in range(levels+1):
                    print(f"{mag}x: writing level {index+1}/{levels+1}: {level.shape[:2]}", flush=True)
                    pixels_per_cm = 10000/(pitch*2**index)
                    metadata = dict(axes="YXS", PhysicalSizeX=pitch, PhysicalSizeXUnit="µm",
                                    PhysicalSizeY=pitch, PhysicalSizeYUnit="µm") if index == 0 else None
                    writer.write(tiff_tiles(level, 512), shape=level.shape, dtype=np.uint8,
                                 photometric="rgb", tile=(512,512), compression="deflate",
                                 compressionargs={"level": 1}, maxworkers=4, metadata=metadata,
                                 resolution=(pixels_per_cm, pixels_per_cm), resolutionunit="CENTIMETER",
                                 subifds=levels if index == 0 else None, subfiletype=1 if index else 0)
                    if index < levels:
                        level = downsample(level, scratch / f"level{index+1}")
                preview = cv2.cvtColor(level, cv2.COLOR_RGB2BGR)
                cv2.imwrite(str(destination / f"{stem}-preview.png"), preview)
            with tifffile.TiffFile(partial) as image:
                verified = image.series[0].levels
                assert len(verified) == levels+1 and image.is_ome and image.is_bigtiff
                assert all(item.pages[0].is_tiled for item in verified)
                assert verified[0].shape == (info["height_px"], info["width_px"], 3)
                for item in verified:
                    page = item.pages[0]
                    tile_index = len(page.dataoffsets)//2
                    image.filehandle.seek(page.dataoffsets[tile_index])
                    data = image.filehandle.read(page.databytecounts[tile_index])
                    decoded, _, _ = page.decode(data, tile_index)
                    assert decoded.shape[-3:] == (512, 512, 3)
                info["pyramid_shapes"] = [list(item.shape) for item in verified]
            partial.replace(target)
            target.with_suffix(".json").write_text(json.dumps(info, indent=2), encoding="utf-8")
            print(f"{mag}x: complete, {target.stat().st_size/1e9:.2f} GB", flush=True)
        finally:
            del level


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("magnifications", type=int, nargs="+")
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--output-dir", type=Path, help="Export directory (defaults to the acquisition archive's parent)")
    parser.add_argument("--registration", type=Path, help="Validated registration for the selected scan")
    args = parser.parse_args()
    if args.registration is not None and len(args.magnifications) != 1:
        parser.error("--registration requires a single magnification")
    destination = (args.output_dir or args.archive.parent).resolve()
    if destination.is_relative_to(Path(__file__).resolve().parents[3]):
        parser.error("Choose an OME-TIFF export directory outside the repository")
    destination.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(3)
    for mag in args.magnifications:
        export(args.archive, Path(__file__).resolve().parent, mag, destination=destination,
               replace=args.replace, registration_path=args.registration)



