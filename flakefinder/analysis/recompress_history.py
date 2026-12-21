"""Verify and compact original FlakeFinder RGB TIFFs in their existing paths."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import tempfile

import numpy as np
import tifffile

from flakefinder.history import history_path
from flakefinder.imaging.images import require_scan_tiff


AUDIT = Path("_Browse/tiff-recompression.jsonl")
FRAME_TAGS = {256, 257, 258, 259, 262, 270, 273, 277, 278, 279, 282, 283, 284, 296, 305}
STORAGE_TAGS = {259, 273, 278, 279, 317}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def image_tags(page):
    return {tag.code: tag.value for tag in page.tags.values() if tag.code not in STORAGE_TAGS}


def reconstruct(path, entry):
    with tifffile.TiffFile(path) as tif:
        pixels = tif.pages[0].asarray()
    original = bytes.fromhex(entry["original_prefix"]) + pixels.tobytes() + bytes.fromhex(entry["original_suffix"])
    if sha256(original) != entry["original_sha256"]:
        raise ValueError(f"Original TIFF reconstruction failed: {path}")
    return original


def prepare(root, path):
    """Return a verified temporary TIFF and audit record, or a skip reason."""
    stat = path.stat()
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        if int(page.compression) != 1:
            return None, page.compression.name
        if (len(tif.pages) != 1 or page.subifds or not page.is_contiguous
                or page.dtype != np.dtype("uint8") or int(page.photometric) != 2
                or len(page.shape) != 3 or page.shape[2] != 3 or int(page.planarconfig) != 1
                or set(page.tags.keys()) != FRAME_TAGS):
            return None, "unsupported TIFF"
        tags = image_tags(page)
        shape = page.shape
        start = end = page.dataoffsets[0]
        for offset, size in zip(page.dataoffsets, page.databytecounts, strict=True):
            if offset != end:
                raise ValueError(f"Noncontiguous TIFF pixel range: {path}")
            end += size
        length = end - start
        if length != int(np.prod(shape)) or end > stat.st_size:
            raise ValueError(f"Unexpected TIFF pixel range: {path}")
    raw = path.read_bytes()
    pixels = np.frombuffer(raw, np.uint8, count=length, offset=start).reshape(shape)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".recompress-", suffix=".tmp", delete=False) as stream:
        temp = Path(stream.name)
        try:
            tifffile.imwrite(
                stream, pixels, photometric="rgb", planarconfig="contig", metadata=None,
                description=tags[270], resolution=(tags[282], tags[283]),
                resolutionunit=tags[296], software=tags[305],
                compression="zstd", compressionargs={"level": 5}, predictor=2, maxworkers=1,
            )
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            if temp.stat().st_size >= stat.st_size:
                temp.unlink()
                return None, "no size reduction"
            entry = {
                "path": path.relative_to(root).as_posix(), "original_bytes": stat.st_size,
                "compressed_bytes": temp.stat().st_size, "original_sha256": sha256(raw),
                "compressed_sha256": sha256(temp.read_bytes()), "original_prefix": raw[:start].hex(),
                "original_suffix": raw[start + length:].hex(),
            }
            with tifffile.TiffFile(temp) as tif:
                if (len(tif.pages) != 1 or image_tags(tif.pages[0]) != tags
                        or tif.pages[0].shape != shape or tif.pages[0].dtype != pixels.dtype):
                    raise ValueError(f"TIFF tags, shape or dtype changed: {path}")
            reconstruct(temp, entry)
            os.utime(temp, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            return temp, entry
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise


def apply(root, paths, jobs):
    require_scan_tiff(5)
    audit = root / AUDIT
    audit.parent.mkdir(exist_ok=True)
    if audit.parent.resolve() != audit.parent or audit.resolve() != audit:
        raise ValueError("Audit path resolves outside its expected location")
    count = saved = 0
    skipped = {}
    with audit.open("a", encoding="utf-8") as log, ThreadPoolExecutor(max_workers=jobs) as pool:
        # Bound the number of temporary files even if encoding gets ahead of installation.
        for offset in range(0, len(paths), jobs * 2):
            batch = paths[offset:offset + jobs * 2]
            futures = [pool.submit(prepare, root, path) for path in batch]
            try:
                for path, future in zip(batch, futures, strict=True):
                    temp, entry = future.result()
                    if temp is None:
                        skipped[entry] = skipped.get(entry, 0) + 1
                        continue
                    if sha256(path.read_bytes()) != entry["original_sha256"]:
                        raise ValueError(f"Original changed before replacement: {path}")
                    log.write(json.dumps(entry) + "\n")
                    log.flush()
                    os.fsync(log.fileno())
                    temp.replace(path)
                    count += 1
                    saved += entry["original_bytes"] - entry["compressed_bytes"]
                    if count % 100 == 0:
                        print(f"{count:,} replacements; {saved / 2**30:.2f} GiB saved", flush=True)
            finally:
                for future in futures:
                    if future.exception() is None:
                        temp, _ = future.result()
                        if temp is not None:
                            temp.unlink(missing_ok=True)
    print(f"{count:,} verified replacements; {saved:,} bytes saved. Skipped: {skipped}", flush=True)


def audited_paths(root):
    with (root / AUDIT).open(encoding="utf-8") as log:
        entries = {item["path"]: item for item in map(json.loads, log)}
    for relative, entry in entries.items():
        path = history_path(root, relative)
        if path.resolve(strict=True) != path or not path.is_relative_to(root):
            raise ValueError(f"Invalid audit path: {relative}")
        yield path, entry


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--apply", action="store_true")
    actions.add_argument("--verify", action="store_true")
    actions.add_argument("--restore", nargs=2, metavar=("ARCHIVE_RELATIVE_TIFF", "DESTINATION"))
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    root = args.archive.resolve(strict=True)
    if args.restore:
        relative, destination = args.restore
        for path, entry in audited_paths(root):
            if Path(relative).as_posix() in {entry["path"], path.relative_to(root).as_posix()}:
                original = reconstruct(path, entry)
                with Path(destination).open("xb") as stream:
                    stream.write(original)
                return
        parser.error(f"No audit entry for {relative}")
    if args.verify:
        count = pending = saved = 0
        for path, entry in audited_paths(root):
            actual = sha256(path.read_bytes())
            if actual == entry["original_sha256"]:
                pending += 1
                continue
            if actual != entry["compressed_sha256"]:
                raise ValueError(f"Compressed TIFF hash differs: {path}")
            reconstruct(path, entry)
            count += 1
            saved += entry["original_bytes"] - entry["compressed_bytes"]
        print(f"{count:,} original TIFFs reconstructed; {pending:,} originals already present; {saved:,} bytes saved.")
        return
    paths = sorted(path for path in root.rglob("*")
                   if path.suffix.lower() in {".tif", ".tiff"} and path.is_file()
                   and path.resolve() == path)
    print(f"Found {len(paths):,} TIFFs.", flush=True)
    if args.apply:
        apply(root, paths, args.jobs)


if __name__ == "__main__":
    main()
