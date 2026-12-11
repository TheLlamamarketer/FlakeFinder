"""Compare verified lossless encodings on representative saved native TIFFs."""
import argparse
import csv
import json
from pathlib import Path
import tempfile
import time
import uuid

import numpy as np
from PIL import Image
import psutil
import tifffile

from flakefinder.imaging.images import read_image, write_json, write_png
from flakefinder.workflows.optical_research import campaign_path, read


def sample_paths(root):
    paths = {}
    for manifest_path in sorted(root.glob("*/*/manifest.json")):
        manifest = read(manifest_path)
        for entry in manifest["steps"].values():
            if entry["status"] != "complete":
                continue
            result = read(manifest_path.parent / entry["attempt"] / "result.json")
            folder = manifest_path.parent / result["product_path"]
            filename = folder / "stack.json"
            if not filename.exists():
                filename = folder / "frames.json"
            frames = read(filename)["frames"]
            if not frames:
                continue
            for index in {0, len(frames) // 2, len(frames) - 1}:
                row = frames[index]
                product = folder / (row.get("full_frame_path") or row["path"])
                if product.is_file() and product.suffix.lower() in (".tif", ".tiff"):
                    group = (result["context"]["objective"], manifest["experiment"])
                    paths.setdefault(group, [])
                    if len(paths[group]) < 4 and product not in paths[group]:
                        paths[group].append(product)
    for journal in sorted((root / "mosaics").glob("*/run.json")):
        run = read(journal)
        if run["status"] != "complete" or not run["tiles"]:
            continue
        key = (run["configuration"]["objective"], "mosaic")
        group = paths.setdefault(key, [])
        for tile in (run["tiles"][0], run["tiles"][len(run["tiles"]) // 2], run["tiles"][-1]):
            image = journal.parent / tile["images"][0]
            if image.is_file() and image not in group and len(group) < 4:
                group.append(image)
    return [(objective, group, path) for (objective, group), values in paths.items() for path in values]


def measure(source, temp):
    pixels = read_image(source)
    with tifffile.TiffFile(source) as handle:
        raw_metadata = handle.pages[0].description
    metadata = json.loads(raw_metadata)
    photometric = "rgb" if pixels.ndim == 3 else "minisblack"
    process = psutil.Process()
    for codec in ("png-3", "tiff-deflate", "npz"):
        output = temp / ("benchmark." + {"png-3":"png", "tiff-deflate":"tif", "npz":"npz"}[codec])
        t0, c0 = time.perf_counter(), time.process_time()
        if codec == "png-3":
            write_png(output, pixels, metadata, compression=3)
        elif codec == "tiff-deflate":
            tifffile.imwrite(output, pixels, compression="deflate", photometric=photometric,
                             description=raw_metadata, metadata=None)
        else:
            np.savez_compressed(output, pixels=pixels, metadata=raw_metadata)
        encode_cpu, encode_s = time.process_time()-c0, time.perf_counter()-t0
        rss_after_encode_bytes = process.memory_info().rss
        t0, c0 = time.perf_counter(), time.process_time()
        if codec == "npz":
            with np.load(output, allow_pickle=False) as archive:
                decoded, recovered = archive["pixels"], json.loads(archive["metadata"].item())
        else:
            decoded = read_image(output)
            if codec == "png-3":
                with Image.open(output) as image:
                    recovered = json.loads(image.info["Description"])
            else:
                with tifffile.TiffFile(output) as handle:
                    recovered = json.loads(handle.pages[0].description)
        decode_cpu, decode_s = time.process_time()-c0, time.perf_counter()-t0
        if decoded.dtype != pixels.dtype or not np.array_equal(decoded, pixels) or recovered != metadata:
            raise RuntimeError(f"Pixels or camera metadata changed with {codec}: {source}")
        size = output.stat().st_size
        yield dict(codec=codec, original_bytes=source.stat().st_size, encoded_bytes=size,
                   compression_ratio=source.stat().st_size / size, pixels_equal=True, metadata_equal=True,
                   encode_s=encode_s, encode_cpu_s=encode_cpu, encode_mp_s=pixels.shape[0]*pixels.shape[1]/1e6/encode_s,
                   decode_s=decode_s, decode_cpu_s=decode_cpu, decode_mp_s=pixels.shape[0]*pixels.shape[1]/1e6/decode_s,
                   rss_after_encode_bytes=rss_after_encode_bytes)
        output.unlink()


def route_projections(root, rows):
    """Project measured native mosaic codecs onto a two-frame full-chip route."""
    from flakefinder.workflows.predicted_raster import grid

    mounts = {record["id"]: (path.parent, record) for path in (root / "mounts").glob("*/mount.json")
              if (record := read(path))["status"] == "complete"}
    projections = []
    used = set()
    for path in sorted((root / "mosaics").glob("*/run.json")):
        run = read(path)
        key = run["configuration"]["mounting_id"], run["configuration"]["objective"]
        if run["status"] != "complete" or key in used or key[0] not in mounts:
            continue
        mount_dir, mount = mounts[key[0]]
        outline = mount_dir / mount["id"] / mount.get("outline_path", "outline") / "targets.json"
        if not outline.is_file():
            continue
        polygon = np.asarray(read(outline)["corners_xy_mm"])
        matrix = np.asarray(run["plan"]["pixel_to_stage_um"])
        wh = np.asarray(run["plan"]["recipe"]["frame_wh"])
        try:
            tile_count = sum(1 for _ in grid(polygon, matrix, wh, .25, camera_axes=True))
        except ValueError:
            continue
        used.add(key)
        time_between_frames = float(np.median([tile["elapsed_s"] / len(tile["images"]) for tile in run["tiles"]]))
        frame_count = 2 * tile_count
        for codec in ("png-3", "tiff-deflate", "npz"):
            readings = [row for row in rows if row["objective"] == key[1] and row["experiment"] == "mosaic"
                        and row["codec"] == codec]
            if not readings:
                continue
            encoded = float(np.median([row["encoded_bytes"] for row in readings]))
            original = float(np.median([row["original_bytes"] for row in readings]))
            encode_time = float(np.median([row["encode_s"] for row in readings]))
            backlog = max(0, frame_count - int(frame_count * time_between_frames / encode_time))
            projections.append(dict(mounting_id=key[0], objective=key[1], codec=codec,
                                    estimated_tiles=tile_count, frames=frame_count,
                                    estimated_compressed_bytes=round(frame_count * encoded),
                                    median_observed_s_per_frame=time_between_frames,
                                    projected_pending_frames=backlog,
                                    projected_pending_original_bytes=round(backlog * original)))
    return projections


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--campaign", default="2026-12-11")
    cli.add_argument("--dry-run", action="store_true")
    args = cli.parse_args(argv)
    root = campaign_path(args.campaign)
    if args.dry_run:
        print(f"Would benchmark original campaign TIFFs under {root} using PNG, Deflate TIFF and NPZ.")
        return 0
    sources = sample_paths(root)
    if not sources:
        cli.error("No completed TIFF sources were found in this campaign")
    out = root / "storage-benchmarks" / uuid.uuid4().hex[:8]
    out.mkdir(parents=True)
    rows = []
    with tempfile.TemporaryDirectory(dir=out) as location:
        for objective, group, source in sources:
            rows.extend(dict(objective=objective, experiment=group, source=source.relative_to(root).as_posix(), **row)
                        for row in measure(source, Path(location)))
    with (out / "benchmark.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    projections = route_projections(root, rows)
    write_json(out / "summary.json", dict(rows=rows, original_files_preserved=True, projections=projections,
               scope="Offline sequential codec measurements. RSS is a post-encode sample. "
                     "When native mosaics and a measured outline are available, full-chip size and "
                     "backlog use the sampled codec timings and acquisition cadence. These are projections."))
    print(out)
    return 0
