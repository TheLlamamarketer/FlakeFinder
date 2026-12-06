#!/usr/bin/env python3
"""Convert single-image TIFFs to verified PNG copies. Keep originals by default.

Install: python -m pip install numpy tifffile imagecodecs opencv-python
Run:     python -m tools.tif_to_png_fast "path/to/folder"
         python -m tools.tif_to_png_fast "path/to/folder" --recursive
         python -m tools.tif_to_png_fast "path/to/folder" --keep-tif

Metadata: original TIFF tags plus all bytes outside the image-data strips/tiles
are embedded in a compressed PNG text chunk named TIFF_metadata. ICC profiles
are also copied into the standard PNG iCCP chunk. The archive is not a TIFF
reconstruction: original image compression and physical layout are not retained
as a working TIFF file. Private metadata may require custom interpretation.
"""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import json
import os
from pathlib import Path
import struct
import sys
import zlib

import cv2
import numpy as np
import tifffile

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
METADATA_KEY = b"TIFF_metadata"


def b64(data):
    return base64.b64encode(data).decode("ascii")


def json_value(value):
    if isinstance(value, bytes):
        return {"base64": b64(value)}
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def non_image_ranges(path, offsets, counts):
    """Archive the complement of the encoded image-data byte ranges."""
    size = path.stat().st_size
    if not offsets or len(offsets) != len(counts):
        raise ValueError("Missing or inconsistent TIFF image-data ranges")
    ranges = sorted((int(o), int(o) + int(n)) for o, n in zip(offsets, counts))
    result = []
    with path.open("rb") as f:
        cursor = 0
        for start, end in ranges + [(size, size)]:
            if start < 0 or end < start or end > size:
                raise ValueError("Invalid TIFF image-data range")
            if start > cursor:
                f.seek(cursor)
                data = f.read(start - cursor)
                if len(data) != start - cursor:
                    raise IOError("Could not read all TIFF metadata bytes")
                result.append({"offset": cursor, "base64": b64(data)})
            cursor = max(cursor, end)
    return result


def read_tiff(path):
    with tifffile.TiffFile(path) as tif:
        if len(tif.pages) != 1:
            raise ValueError("Multi-page TIFF: PNG cannot preserve all pages")
        page = tif.pages[0]
        if page.subifds:
            raise ValueError("TIFF has additional SubIFD images")
        pixels = page.asarray()
        if pixels.dtype.kind != "u" or pixels.dtype.itemsize not in (1, 2):
            raise ValueError(f"Unsupported pixel type: {pixels.dtype}")
        if page.photometric.name not in ("RGB", "MINISBLACK"):
            raise ValueError(f"Unsupported photometric mode: {page.photometric.name}")
        if page.axes == "SYX":
            pixels = np.moveaxis(pixels, 0, -1)
        elif page.axes not in ("YX", "YXS"):
            raise ValueError(f"Unsupported image axes: {page.axes}")
        # PNG stores straight (unassociated), not premultiplied, alpha.
        if page.photometric.name == "RGB":
            if pixels.ndim != 3 or pixels.shape[2] not in (3, 4):
                raise ValueError("Unsupported RGB channel layout")
            if pixels.shape[2] == 4 and tuple(int(x) for x in page.extrasamples) != (2,):
                raise ValueError("Fourth channel is not explicitly unassociated alpha")
        elif pixels.ndim != 2:
            raise ValueError("Unsupported grayscale channel layout")
        pixels = np.ascontiguousarray(pixels, dtype=np.uint8 if pixels.dtype.itemsize == 1 else np.uint16)
        tags = []
        for tag in page.tags.values():
            try:
                value = tag.value
            except Exception as exc:
                value = {"decode_error": str(exc)}
            tags.append({"code": tag.code, "name": tag.name, "type": int(tag.dtype),
                         "count": tag.count, "value": value})
        icc = page.tags.get(34675)
        icc = bytes(icc.value) if icc is not None else None
        metadata = {
            "format_version": 1,
            "source_filename": path.name,
            "original_file_size": path.stat().st_size,
            "byte_order": tif.byteorder,
            "image_data_offsets": list(page.dataoffsets),
            "image_data_byte_counts": list(page.databytecounts),
            "tags": tags,
            "non_image_byte_ranges": non_image_ranges(path, page.dataoffsets, page.databytecounts),
        }
        raw = json.dumps(metadata, ensure_ascii=True, default=json_value, separators=(",", ":")).encode("ascii")
    return pixels, raw, icc


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png_chunks(data):
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("Invalid PNG signature")
    pos = len(PNG_SIGNATURE)
    while pos < len(data):
        if pos + 12 > len(data):
            raise ValueError("Truncated PNG chunk")
        n, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + n
        if end > len(data):
            raise ValueError("Truncated PNG data")
        payload = data[pos + 8:pos + 8 + n]
        crc = struct.unpack_from(">I", data, pos + 8 + n)[0]
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != crc:
            raise ValueError("PNG chunk CRC mismatch")
        yield kind, payload
        pos = end
        if kind == b"IEND":
            if pos != len(data):
                raise ValueError("Unexpected trailing PNG data")
            return
    raise ValueError("PNG missing IEND")


def encode_png(pixels, metadata, icc, level=3):
    # OpenCV expects BGR/BGRA, TIFF stores RGB/RGBA.
    if pixels.ndim == 3:
        image = cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR if pixels.shape[2] == 3 else cv2.COLOR_RGBA2BGRA)
    else:
        image = pixels
    ok, encoded = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, level])
    if not ok:
        raise IOError("PNG encoding failed")
    data = encoded.tobytes()
    # Insert metadata before IDAT, and ICC immediately after IHDR.
    insertion = 8 + 12 + struct.unpack_from(">I", data, 8)[0]
    extra = b""
    if icc is not None:
        extra += png_chunk(b"iCCP", b"TIFF ICC\0\0" + zlib.compress(icc, 9))
    extra += png_chunk(b"zTXt", METADATA_KEY + b"\0\0" + zlib.compress(metadata, 9))
    return data[:insertion] + extra + data[insertion:]


def verify_png(data, pixels, metadata, icc):
    archive = []
    profiles = []
    for kind, payload in png_chunks(data):
        if kind == b"zTXt" and payload.startswith(METADATA_KEY + b"\0\0"):
            archive.append(zlib.decompress(payload[len(METADATA_KEY) + 2:]))
        elif kind == b"iCCP":
            _, rest = payload.split(b"\0", 1)
            if rest[:1] != b"\0":
                raise ValueError("Invalid PNG ICC compression method")
            profiles.append(zlib.decompress(rest[1:]))
    if archive != [metadata] or profiles != ([] if icc is None else [icc]):
        raise ValueError("Metadata verification failed")
    decoded = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if decoded is None:
        raise ValueError("Saved PNG could not be decoded")
    if pixels.ndim == 3:
        decoded = cv2.cvtColor(decoded, cv2.COLOR_BGR2RGB if pixels.shape[2] == 3 else cv2.COLOR_BGRA2RGBA)
    if decoded.dtype != pixels.dtype or decoded.shape != pixels.shape or not np.array_equal(decoded, pixels):
        raise ValueError("Pixel-by-pixel verification failed")


def fingerprint(path):
    s = path.stat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def convert(path, keep_tif, level=3):
    target = path.with_suffix(".png")
    if target.exists():
        raise FileExistsError(f"Output already exists: {target.name}")
    original = fingerprint(path)
    pixels, metadata, icc = read_tiff(path)
    data = encode_png(pixels, metadata, icc, level)
    created = False
    try:
        # Exclusive creation: never overwrite an existing PNG.
        with target.open("xb") as f:
            created = True
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # Verify the actual saved file, not just the encoder output.
        verify_png(target.read_bytes(), pixels, metadata, icc)
        if fingerprint(path) != original:
            raise RuntimeError("TIFF changed during conversion; source retained")
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        raise
    if not keep_tif:
        path.unlink()
    return original[2], len(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", nargs="?", type=Path, default=Path.cwd(), help="Folder to convert (default: current working directory)")
    parser.add_argument("--workers", type=int, default=min(8, max(1, (os.cpu_count() or 2) - 1)), help="Parallel image workers (default: logical CPU count minus one, capped at 8)")
    parser.add_argument("--level", type=int, choices=range(10), default=3, metavar="0-9", help="PNG compression level (default: 3)")
    parser.add_argument("--recursive", action="store_true", help="Include subfolders")
    retention = parser.add_mutually_exclusive_group()
    retention.add_argument("--keep-tif", dest="keep_tif", action="store_true", default=True,
                           help="Keep original TIFFs (default)")
    retention.add_argument("--reclaim-tif", dest="keep_tif", action="store_false",
                           help="Remove source TIFFs after pixel and retained-metadata verification")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if not args.folder.is_dir():
        parser.error(f"Not a folder: {args.folder}")
    entries = args.folder.rglob("*") if args.recursive else args.folder.iterdir()
    paths = sorted(p for p in entries if p.is_file() and not p.is_symlink() and p.suffix.lower() in (".tif", ".tiff"))
    before = after = converted = failed = 0
    start = time.perf_counter()
    workers = min(args.workers, max(1, len(paths)))
    cv2.setNumThreads(1)
    print(f"Found {len(paths)} TIFFs; {workers} workers; PNG compression level {args.level}.", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(convert, path, args.keep_tif, args.level): path for path in paths}
        for future in as_completed(futures):
            path = futures[future]
            try:
                old, new = future.result()
            except Exception as exc:
                failed += 1
                print(f"[{converted + failed}/{len(paths)}] SKIPPED/FAILED: {path}: {exc}", file=sys.stderr, flush=True)
                continue
            converted += 1
            before += old
            after += new
            print(f"[{converted + failed}/{len(paths)}] {path.name}: {old / 1e6:.2f} MB -> {new / 1e6:.2f} MB ({100 * (1 - new / old):+.1f}% reduction)", flush=True)
    elapsed = time.perf_counter() - start
    print(f"Elapsed: {elapsed:.2f} s; throughput: {converted / max(elapsed, 1e-9):.2f} images/s")
    print(f"\nConverted: {converted}; skipped/failed: {failed}; TIFFs found: {len(paths)}")
    if before:
        print(f"Converted image storage: {before / 1e6:.2f} MB -> {after / 1e6:.2f} MB ({100 * (1 - after / before):+.1f}% reduction)")
        if args.keep_tif:
            print("Original TIFFs retained; no space reclaimed yet.")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
