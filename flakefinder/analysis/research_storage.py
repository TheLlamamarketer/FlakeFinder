"""Compare verified lossless encodings on representative saved native TIFFs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from importlib.util import find_spec
from pathlib import Path
import tempfile
from threading import Event, Thread
import time
import uuid

import numpy as np
from PIL import Image, TiffImagePlugin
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


CODECS = (("png-3", "png", 3, False),) + tuple(
    (f"tiff-{compression}{f'-{level}' if level else ''}{'-h' if predictor else ''}",
     compression, level, predictor)
    for compression, levels in (("zstd", (1, 3, 5, 9)), ("deflate", (1, 3, 6)), ("lzw", (None,)))
    for level in levels for predictor in (False, True)
)


def measure(source, temp, repeats=1):
    process = psutil.Process()
    native_lzw = find_spec("imagecodecs") is not None
    rows = []
    for repeat in range(repeats):
        # Reverse alternate passes to reduce persistent ordering and filesystem cache bias.
        for codec, compression, level, predictor in CODECS[::(-1 if repeat % 2 else 1)]:
            output = temp / ("benchmark.png" if compression == "png" else "benchmark.tif")
            with tifffile.TiffFile(source) as handle:
                dtype, shape = handle.pages[0].dtype, handle.pages[0].shape
            pillow_lzw = compression == "lzw" and not native_lzw
            if pillow_lzw and dtype != np.dtype("uint8") and len(shape) == 3:
                continue  # Pillow cannot store 16-bit RGB. Install imagecodecs for this input type.
            rss_start = process.memory_info().rss
            peak = [rss_start]
            stop = Event()

            def sample_rss():
                while not stop.wait(.002):
                    peak[0] = max(peak[0], process.memory_info().rss)

            sampler = Thread(target=sample_rss, daemon=True)
            sampler.start()
            try:
                start, cpu = time.perf_counter(), time.process_time()
                pixels = read_image(source)
                with tifffile.TiffFile(source) as handle:
                    description = handle.pages[0].description
                metadata = json.loads(description)
                t_read, c_read = time.perf_counter(), time.process_time()
                if compression == "png":
                    write_png(output, pixels, metadata, compression=3)
                elif pillow_lzw:
                    tags = TiffImagePlugin.ImageFileDirectory_v2()
                    tags[270], tags[317] = description, 2 if predictor else 1
                    Image.fromarray(pixels).save(output, compression="tiff_lzw", tiffinfo=tags)
                else:
                    tifffile.imwrite(output, pixels, compression=compression,
                                     compressionargs={"level": level} if level is not None else None,
                                     predictor=predictor, photometric="rgb" if pixels.ndim == 3 else "minisblack",
                                     description=description, metadata=None)
                t_encode, c_encode = time.perf_counter(), time.process_time()
                if pillow_lzw:
                    with Image.open(output) as image:
                        decoded = np.asarray(image)
                else:
                    decoded = read_image(output)
                if compression == "png":
                    with Image.open(output) as image:
                        recovered = json.loads(image.info["Description"])
                else:
                    with tifffile.TiffFile(output) as handle:
                        page = handle.pages[0]
                        recovered = json.loads(page.description)
                        if int(page.predictor) != (2 if predictor else 1):
                            raise RuntimeError(f"Unexpected TIFF predictor for {codec}")
                t_decode, c_decode = time.perf_counter(), time.process_time()
                if decoded.dtype != pixels.dtype or not np.array_equal(decoded, pixels) or recovered != metadata:
                    raise RuntimeError(f"Pixels or camera metadata changed with {codec}: {source}")
                complete_s, complete_cpu = time.perf_counter() - start, time.process_time() - cpu
                peak[0] = max(peak[0], process.memory_info().rss)
                size, original = output.stat().st_size, source.stat().st_size
                rows.append(dict(codec=codec, backend="pillow-libtiff" if pillow_lzw else
                                 "opencv" if compression == "png" else "tifffile", repeat=repeat+1,
                                 shape="x".join(map(str, pixels.shape)), dtype=str(pixels.dtype),
                                 pixel_bytes=pixels.nbytes, exposure_us=metadata.get("exposure_us"),
                                 original_bytes=original, encoded_bytes=size, compression_ratio=original/size,
                                 pixels_equal=True, metadata_equal=True, read_s=t_read-start,
                                 read_cpu_s=c_read-cpu, encode_s=t_encode-t_read, encode_cpu_s=c_encode-c_read,
                                 decode_s=t_decode-t_encode, decode_cpu_s=c_decode-c_encode,
                                 verify_s=complete_s-(t_decode-start), complete_s=complete_s,
                                 complete_cpu_s=complete_cpu, rss_start_bytes=rss_start,
                                 rss_peak_bytes=peak[0], rss_growth_bytes=peak[0]-rss_start))
                del pixels, decoded
            finally:
                stop.set()
                sampler.join()
                output.unlink(missing_ok=True)
    baseline = {r["repeat"]: r for r in rows if r["codec"] == "png-3"}
    for row in rows:
        ref = baseline[row["repeat"]]
        yield dict(row, size_vs_png=row["encoded_bytes"]/ref["encoded_bytes"],
                   encode_speedup=ref["encode_s"]/row["encode_s"],
                   decode_speedup=ref["decode_s"]/row["decode_s"],
                   complete_speedup=ref["complete_s"]/row["complete_s"])


def summarize(rows, cadence=None):
    result = []
    for codec, *_ in CODECS:
        samples = [row for row in rows if row["codec"] == codec]
        if not samples:
            continue
        median = lambda key: float(np.median([r[key] for r in samples]))
        full = [row for row in samples if row["shape"].startswith("2048x2880")]
        result.append(dict(codec=codec, backend=samples[0]["backend"], trials=len(samples),
            sources=len({r["source"] for r in samples}), size_vs_png=median("size_vs_png"),
            encode_speedup=median("encode_speedup"), decode_speedup=median("decode_speedup"),
            complete_speedup=median("complete_speedup"), encode_s=median("encode_s"), decode_s=median("decode_s"),
            complete_s=median("complete_s"), complete_cpu_s=median("complete_cpu_s"),
            sampled_peak_rss_mib=max(r["rss_peak_bytes"] for r in samples)/2**20,
            median_trial_rss_growth_mib=median("rss_growth_bytes")/2**20,
            pixels_equal=all(r["pixels_equal"] for r in samples), metadata_equal=all(r["metadata_equal"] for r in samples),
            full_frame_encode_fps=float(1/np.median([r["encode_s"] for r in full])) if full else None,
            full_frame_verified_fps=float(1/np.median([r["complete_s"] for r in full])) if full else None))
    count = max(r["trials"] for r in result)
    for row in result:
        x, y = row["size_vs_png"], row["complete_s"]
        row["pareto"] = row["trials"] == count and not any(
            other["trials"] == count and other["size_vs_png"] <= x and other["complete_s"] <= y
            and (other["size_vs_png"] < x or other["complete_s"] < y) for other in result)
        worker = row["full_frame_verified_fps"]
        row["verified_worker_load_at_route_cadence"] = cadence["route_fps"]/worker if cadence and worker else None
    return result


def observed_cadence(journal):
    tiles = read(journal)["tiles"]
    total_frames = sum(len(tile["frames"]) for tile in tiles)
    route_s = sum(tile["tile_s"] for tile in tiles)
    intervals = [b["received_monotonic_s"]-a["received_monotonic_s"] for tile in tiles
                 for a, b in zip(tile["frames"], tile["frames"][1:])]
    return dict(frames=total_frames, tiles=len(tiles), route_s=route_s, route_fps=total_frames/route_s,
                median_burst_interval_s=float(np.median(intervals)), burst_fps=float(1/np.median(intervals)))


def replay_raster(root, sources, journal, out, repeats):
    """Replay the raster's one-pending-tile writer with recorded field intervals."""
    from flakefinder.hardware.camera import Frame
    from flakefinder.workflows.predicted_raster import save_scan_tile

    frames = []
    for row in sources:
        path = root / row["source"]
        with tifffile.TiffFile(path) as tif:
            metadata = json.loads(tif.pages[0].description)
        frames.append(Frame(read_image(path), metadata))
    tiles = read(journal)["tiles"]
    cadence = observed_cadence(journal)
    modes = [("producer-only", None)] + [
        (f"{f'zstd-{level}' if level else 'uncompressed'}-{product}",
         dict(zstd_level=level, average=product == "mean"))
        for product in ("pair", "mean") for level in (None, 1, 5)
    ]
    process = psutil.Process()
    trials, fields = [], []
    for repeat in range(repeats):
        for mode, storage in modes[::(-1 if repeat % 2 else 1)]:
            with tempfile.TemporaryDirectory(dir=out) as location, ThreadPoolExecutor(max_workers=1) as writer:
                directory = Path(location)
                stop = Event()
                rss = process.memory_info().rss
                peak = [rss]

                def sample_rss():
                    while not stop.wait(.002):
                        peak[0] = max(peak[0], process.memory_info().rss)

                def store(path, pair):
                    start, cpu = time.perf_counter(), time.thread_time()
                    names, _, average = save_scan_tile(path, pair, storage)
                    end = time.perf_counter()
                    return dict(writer_s=end-start, writer_thread_cpu_s=time.thread_time()-cpu,
                                encoded_bytes=sum((path/n).stat().st_size for n in names),
                                saved_frames=len(names), averaged=average["status"] == "averaged", finished=end)

                sampler = Thread(target=sample_rss, daemon=True)
                sampler.start()
                pending = None
                run_fields = []
                route_start, process_cpu, producer_cpu = time.perf_counter(), time.process_time(), time.thread_time()
                schedule = capture_done = route_start

                def finish(item):
                    start = time.perf_counter()
                    future, field = item
                    field.update(future.result(), writer_wait_s=time.perf_counter()-start)
                    field["writer_result_age_s"] = max(0., start-field.pop("finished"))
                    write_json(directory/f"field-{field['field']}"/"tile.json", field)
                    write_json(directory/"run.json", run_fields)

                try:
                    for i, tile in enumerate(tiles):
                        timing = tile["timings_s"]
                        source = frames[i % len(frames)]
                        # The field budget excludes old uncompressed writes. Keep the
                        # recorded capture window and pair spacing inside that budget.
                        budget = tile["tile_s"] - timing["storage"]
                        deadline = capture_done + budget - timing["frames"]
                        busy = bool(pending and not pending[0].done())
                        if pending and not busy:
                            finish(pending)
                            pending = None
                        journal_started = time.perf_counter()
                        write_json(directory/"run.json", dict(operation=i+1, tiles=run_fields))
                        foreground_journal_s = time.perf_counter()-journal_started
                        time.sleep(max(0., deadline-time.perf_counter()))
                        blocked = bool(pending and not pending[0].done())
                        if pending:
                            finish(pending)
                            pending = None
                        ready = time.perf_counter()
                        burst = tile["frames"][1]["received_monotonic_s"]-tile["frames"][0]["received_monotonic_s"]
                        pair, copy_s = [], 0.
                        for n in (0, 1):
                            time.sleep(max(0., ready+n*burst-time.perf_counter()))
                            t0 = time.perf_counter()
                            pair.append(Frame(source.pixels.copy(), source.metadata))
                            copy_s += time.perf_counter()-t0
                        time.sleep(max(0., ready+timing["frames"]-time.perf_counter()))
                        capture_done = time.perf_counter()
                        field = dict(mode=mode, repeat=repeat+1, field=i+1,
                                     source=sources[i % len(sources)]["source"],
                                     capture_done_s=capture_done-route_start, capture_lateness_s=capture_done-(schedule+budget),
                                     previous_writer_busy=busy, blocked_before_capture=blocked, producer_copy_s=copy_s,
                                     producer_journal_s=foreground_journal_s,
                                     writer_s=0., writer_thread_cpu_s=0., writer_wait_s=0., writer_result_age_s=0.,
                                     encoded_bytes=0, saved_frames=0, averaged=False)
                        run_fields.append(field)
                        if storage:
                            pending = writer.submit(store, directory/f"field-{i+1}", pair), field
                        else:
                            write_json(directory/"run.json", run_fields)
                        del pair
                        schedule += budget
                    if pending:
                        finish(pending)
                    elapsed, total_cpu = time.perf_counter()-route_start, time.process_time()-process_cpu
                    foreground_cpu = time.thread_time()-producer_cpu
                    peak[0] = max(peak[0], process.memory_info().rss)
                finally:
                    stop.set()
                    sampler.join()
                fields.extend(run_fields)
                trials.append(dict(mode=mode, repeat=repeat+1, fields=len(tiles), route_s=elapsed,
                    fields_per_s=len(tiles)/elapsed, planned_fields_per_s=len(tiles)/(schedule-route_start),
                    final_drain_ms=1000*(elapsed-run_fields[-1]["capture_done_s"]),
                    busy_at_next_field=sum(f["previous_writer_busy"] for f in run_fields),
                    capture_barrier_blocks=sum(f["blocked_before_capture"] for f in run_fields),
                    max_pending_tiles=int(storage is not None),
                    p95_writer_ms=1000*float(np.percentile([f["writer_s"] for f in run_fields], 95)),
                    total_writer_wait_ms=1000*sum(f["writer_wait_s"] for f in run_fields),
                    p95_capture_lateness_ms=1000*float(np.percentile([f["capture_lateness_s"] for f in run_fields], 95)),
                    p95_producer_copy_ms=1000*float(np.percentile([f["producer_copy_s"] for f in run_fields], 95)),
                    p95_producer_journal_ms=1000*float(np.percentile([f["producer_journal_s"] for f in run_fields], 95)),
                    process_cpu_s=total_cpu, producer_thread_cpu_s=foreground_cpu,
                    writer_thread_cpu_s=sum(f["writer_thread_cpu_s"] for f in run_fields),
                    cpu_core_equivalents=total_cpu/elapsed, sampled_peak_mib=peak[0]/2**20,
                    sampled_growth_mib=(peak[0]-rss)/2**20,
                    files=sum(f["saved_frames"] for f in run_fields), averaged_fields=sum(f["averaged"] for f in run_fields),
                    encoded_bytes=sum(f["encoded_bytes"] for f in run_fields)))
    write_csv(out/"raster-replay.csv", trials)
    write_csv(out/"raster-replay-fields.csv", fields)
    write_json(out/"raster-replay-cadence.json", cadence)
    raster_replay_plot(out/"raster-replay.png", trials)


def raster_replay_plot(path, rows):
    from flakefinder.analysis.report import pyplot

    plt = pyplot()
    labels = list(dict.fromkeys(r["mode"] for r in rows))
    fig, axes = plt.subplots(2, 2, figsize=(10, 6), layout="constrained")
    for ax, metric, title in zip(axes.flat,
            ("fields_per_s", "p95_writer_ms", "cpu_core_equivalents", "sampled_growth_mib"),
            ("Completed fields/s", "95th percentile writer time (ms)", "Average CPU cores used",
             "Sampled RSS increase (MiB)"), strict=True):
        values = [np.median([r[metric] for r in rows if r["mode"] == label]) for label in labels]
        ax.bar(labels, values, color=["#83919d" if "zstd" not in label else "#147b79" for label in labels])
        ax.tick_params(axis="x", labelrotation=25, labelsize=8)
        ax.set_title(title)
    fig.suptitle("Offline replay of the saved 20× raster cadence")
    fig.savefig(path, dpi=145)
    plt.close(fig)


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def tradeoff_plot(path, rows):
    from flakefinder.analysis.report import pyplot

    plt = pyplot()
    fig, ax = plt.subplots(figsize=(8, 4.7), layout="constrained")
    frontier = sorted((r for r in rows if r["pareto"]), key=lambda r: r["complete_s"])
    ax.plot([1000*r["complete_s"] for r in frontier], [100*r["size_vs_png"] for r in frontier],
            color="#128473", linewidth=1.3, label="Pareto frontier")
    for row in rows:
        x, y = 1000*row["complete_s"], 100*row["size_vs_png"]
        png = row["codec"] == "png-3"
        ax.scatter(x, y, color="#b7471e" if png else "#128473" if row["pareto"] else "#8993a0",
                   marker="s" if png else "o", zorder=3)
        if png or row["pareto"]:
            ax.annotate(row["codec"].removeprefix("tiff-"), (x, y), xytext=(5, 5),
                        textcoords="offset points", fontsize=8)
    ax.axhline(100, color=".65", linestyle="--", linewidth=.8)
    ax.set(xscale="log", xlabel="Median verified conversion time (ms, log scale)",
           ylabel="Median paired file size (% of PNG 3)", title="Lossless storage trade-off on saved microscopy TIFFs")
    ax.legend(frameon=False)
    fig.savefig(path, dpi=145)
    plt.close(fig)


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
        time_between_frames = float(np.median([tile["elapsed_s"] / len(tile.get("settings", tile["images"]))
                                               for tile in run["tiles"]]))
        frame_count = 2 * tile_count
        for codec, *_ in CODECS:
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
    cli.add_argument("--source-root", type=Path, help="Root for source paths in --sources")
    cli.add_argument("--sources", type=Path, help="CSV with objective, experiment, aperture_mm, and source columns")
    cli.add_argument("--cadence-run", type=Path, help="Saved raster run.json for acquisition cadence")
    cli.add_argument("--output", type=Path, help="Benchmark report directory")
    cli.add_argument("--repeats", type=int, default=3)
    cli.add_argument("--raster-replay", action="store_true", help="Replay the recorded raster cadence through the existing tile writer")
    args = cli.parse_args(argv)
    if args.repeats < 1:
        cli.error("--repeats must be at least one")
    root = args.source_root or campaign_path(args.campaign)
    if args.dry_run:
        if args.raster_replay:
            print(f"Would replay the archived raster cadence against the native TIFFs under {root}.")
        else:
            print(f"Would benchmark native TIFFs under {root} using {len(CODECS)} codec settings.")
        return 0
    if args.sources:
        with args.sources.open(encoding="utf-8", newline="") as file:
            sources = list(csv.DictReader(file))
    else:
        sources = [dict(objective=objective, experiment=group, aperture_mm=None,
                        source=source.relative_to(root).as_posix()) for objective, group, source in sample_paths(root)]
    if not sources:
        cli.error("No completed TIFF sources were found")
    out = args.output or root / "storage-benchmarks" / uuid.uuid4().hex[:8]
    if args.raster_replay and args.cadence_run is None:
        cli.error("--raster-replay needs --cadence-run")
    out.mkdir(parents=True, exist_ok=True)
    if args.raster_replay:
        replay_raster(root, sources, args.cadence_run, out, args.repeats)
        print(out)
        return 0
    rows = []
    with tempfile.TemporaryDirectory(dir=out) as location:
        for source in sources:
            rows.extend(dict(source, objective=int(source["objective"])) | row
                        for row in measure(root/source["source"], Path(location), args.repeats))
    cadence = observed_cadence(args.cadence_run) if args.cadence_run else None
    summary = summarize(rows, cadence)
    write_csv(out/"benchmark.csv", rows)
    write_csv(out/"codec-summary.csv", summary)
    tradeoff_plot(out/"codec-tradeoff.png", summary)
    write_json(out/"summary.json", dict(codecs=summary, cadence=cadence, original_files_preserved=True,
                                       projections=route_projections(root, rows) if not args.sources else []))
    print(out)
    return 0
