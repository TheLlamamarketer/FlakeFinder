"""Compact contiguous, uncompressed RGB24 TIFFs into reversible lossless PNGs."""

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import zipfile
import zlib

import cv2
import numpy as np
import tifffile


SIGNATURE = b"\x89PNG\r\n\x1a\n"
RECOVERY_CHUNK = b"ffTF"
AUDIT_NAME = "PNG_CONVERSION"
CHECKSUM_MANIFESTS = {"TRANSFER_VERIFICATION.json", "full-export-manifest.json", "export.json"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind+data))


def recovery(data):
    if not data.startswith(SIGNATURE):
        return None
    offset = 8
    while offset+12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        if kind == RECOVERY_CHUNK:
            content = data[offset+8:offset+8+length]
            if struct.unpack_from(">I", data, offset+8+length)[0] != zlib.crc32(kind+content):
                raise ValueError("Invalid TIFF recovery chunk checksum")
            return json.loads(zlib.decompress(content))
        if kind in (b"IDAT", b"IEND"):
            return None
        offset += 12+length
    return None


def reconstruct(png, info):
    bgr = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
    if bgr is None or bgr.dtype != np.uint8 or tuple(bgr.shape) != tuple(info["shape"]):
        raise ValueError("PNG shape or bit depth differs from archived TIFF")
    pixels = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()
    original = bytes.fromhex(info["prefix"]) + pixels + bytes.fromhex(info["suffix"])
    if digest(original) != info["sha256"]:
        raise ValueError("Reconstructed TIFF differs from original SHA-256")
    return original


def png_parameters(level, *, fast=False):
    parameters = [cv2.IMWRITE_PNG_COMPRESSION, level]
    if fast and hasattr(cv2, "IMWRITE_PNG_FILTER"):
        parameters.extend((cv2.IMWRITE_PNG_STRATEGY, cv2.IMWRITE_PNG_STRATEGY_HUFFMAN_ONLY,
                           cv2.IMWRITE_PNG_FILTER, cv2.IMWRITE_PNG_FILTER_SUB))
    return parameters


def pack(source, root, level, *, fast=False):
    source_bytes = source.read_bytes()
    with tifffile.TiffFile(source) as tif:
        if len(tif.pages) != 1:
            raise ValueError(f"Multiple TIFF pages at {source}")
        page = tif.pages[0]
        layout = (int(page.compression), int(page.photometric), page.dtype, page.ndim)
        orientation = page.tags.get("Orientation")
        if (layout != (1, 2, np.dtype("uint8"), 3) or page.shape[-1] != 3
                or int(page.planarconfig) != 1 or (orientation and int(orientation.value) != 1)):
            raise ValueError(f"Unsupported TIFF layout at {source}")
        start = page.dataoffsets[0]
        end = start
        for offset, size in zip(page.dataoffsets, page.databytecounts, strict=True):
            if offset != end:
                raise ValueError(f"Noncontiguous TIFF pixels at {source}")
            end += size
        if end > len(source_bytes) or end-start != int(np.prod(page.shape)):
            raise ValueError(f"Unexpected TIFF RGB byte count at {source}")
        shape = page.shape
        description = page.description
    rgb = np.frombuffer(source_bytes, np.uint8, end-start, start).reshape(shape)
    ok, encoded = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                              png_parameters(level, fast=fast))
    if not ok:
        raise ValueError(f"PNG encoding failed for {source}")
    info = {"path": source.relative_to(root).as_posix(), "shape": shape,
            "sha256": digest(source_bytes), "bytes": len(source_bytes),
            "prefix": source_bytes[:start].hex(), "suffix": source_bytes[end:].hex()}
    png = encoded.tobytes()
    # TIFF's JSON ImageDescription stays readable in a normal PNG metadata viewer.
    text_chunk = chunk(b"iTXt", b"Description\x00\x01\x00\x00\x00" +
                       zlib.compress(description.encode("utf-8")))
    return png[:33]+text_chunk+chunk(RECOVERY_CHUNK,zlib.compress(json.dumps(info).encode()))+png[33:], info


def durable_write(path, data, check=None, *, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".compact-", delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            if check:
                check(temp.read_bytes())
            if path.exists() and not replace:
                raise FileExistsError(path)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def within(root, path):
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"Path leaves archive: {path}")
    return path


def operational_edits(root, mapping):
    names = {}
    for previous, replacement in mapping:
        key, value = previous.name.encode(), replacement.name.encode()
        if names.setdefault(key, value) != value:
            raise ValueError(f"Image name requires different replacements across subfolders: {previous.name}")
    token = re.compile(rb"(?<![A-Za-z0-9_.-])(" +
                       b"|".join(re.escape(k) for k in sorted(names, key=len, reverse=True)) +
                       rb")(?![A-Za-z0-9_.-])")
    for path in sorted(root.rglob("*")):
        if (path.suffix.lower() not in {".json", ".jsonl", ".csv"} or AUDIT_NAME in path.parts
                or path.name in CHECKSUM_MANIFESTS):
            continue
        original = within(root,path).read_bytes()
        changed = token.sub(lambda m: names[m[0]],original)
        if original != changed:
            yield path,original,changed


def archived_pngs(root):
    for p in sorted(root.rglob("*.png")):
        with within(root,p).open("rb") as stream:
            if stream.read(8) != SIGNATURE:
                continue
            # The recovery chunk precedes the first IDAT chunk.
            while header := stream.read(8):
                length, kind = struct.unpack(">I4s", header)
                if kind == RECOVERY_CHUNK:
                    yield p,recovery(SIGNATURE + header + stream.read(length+4))
                    break
                if kind in (b"IDAT", b"IEND"):
                    break
                stream.seek(length+4,os.SEEK_CUR)


def convert_frame(root, old, level, *, fast=False):
    """Write and verify one reversible PNG while the TIFF remains available."""
    old = within(root, old)
    new = within(root, old.with_suffix(".png"))
    if new.exists() and recovery(new.read_bytes()) is None:
        new = within(root, old.with_suffix(".source.png"))
    if new.exists():
        png = new.read_bytes()
        info = recovery(png)
        if info is None or info["path"] != old.relative_to(root).as_posix():
            raise FileExistsError(new)
        reconstruct(png,info)
        if info["sha256"] != digest(old.read_bytes()):
            raise ValueError(f"Existing PNG belongs to different TIFF bytes: {new}")
    else:
        png,info = pack(old,root,level,fast=fast)

        def verify_saved(saved):
            if recovery(saved) != json.loads(json.dumps(info)):
                raise ValueError(f"Saved PNG recovery metadata differs at {new}")
            reconstruct(saved,info)

        durable_write(new,png,verify_saved)
    return {"tiff":info["path"], "png":new.relative_to(root).as_posix(),
            "tiff_sha256":info["sha256"], "png_sha256":digest(png),
            "tiff_bytes":info["bytes"],"png_bytes":len(png)}


def finalize(root, converted, keep):
    mapping = [(within(root,root/r["tiff"]), within(root,root/r["png"])) for r in converted]
    if not keep:
        for (old,new),entry in zip(mapping,converted,strict=True):
            if digest(old.read_bytes()) != entry["tiff_sha256"] or digest(new.read_bytes()) != entry["png_sha256"]:
                raise ValueError(f"Image changed after verification: {old}")
    edits = list(operational_edits(root,mapping))
    audit = root / AUDIT_NAME
    within(root,audit).mkdir(exist_ok=True)

    if edits:
        # Always keep the pre-conversion versions of operational manifests.
        backup = audit / "original_manifests.zip"
        mode = "a" if backup.exists() else "x"
        with zipfile.ZipFile(backup,mode,compression=zipfile.ZIP_DEFLATED) as archive:
            have = set(archive.namelist())
            for path,original,_ in edits:
                rel = path.relative_to(root).as_posix()
                if rel not in have:
                    archive.writestr(rel,original)
        with zipfile.ZipFile(backup) as archive:
            if archive.testzip() is not None:
                raise ValueError("Manifest backup failed validation")
    index = audit / "images.json"
    entries = {r["tiff"]:r for r in json.loads(index.read_text())} if index.exists() else {}
    entries.update((r["tiff"],r) for r in converted)
    durable_write(index,(json.dumps(list(entries.values()),indent=2)+"\n").encode(),replace=True)
    if not keep:
        for path,original,changed in edits:
            if path.read_bytes() != original:
                raise ValueError(f"Manifest changed concurrently: {path}")
            durable_write(path,changed,replace=True)
        for old,_ in mapping:
            old.unlink()
    total = sum(r["tiff_bytes"] for r in converted)
    png_total = sum(r["png_bytes"] for r in converted)
    print(f"{len(converted)} verified replacements: {total:,} TIFF bytes -> {png_total:,} PNG bytes. "
          f"TIFFs {'retained' if keep else 'removed after verification'}.")


def compact(root, sources, jobs, level, keep):
    if len({path.with_suffix(".png") for path in sources}) != len(sources):
        raise ValueError("Multiple TIFFs map to the same PNG filename")
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        converted = []
        for entry in pool.map(lambda path: convert_frame(root, path, level), sources):
            converted.append(entry)
            if len(converted) % 50 == 0:
                print(f"Verified {len(converted)}/{len(sources)} PNGs", flush=True)
    finalize(root, converted, keep)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--apply",action="store_true",help="write verified PNGs, migrate references and reclaim the TIFF space")
    modes.add_argument("--keep-tiff",action="store_true",help="write and verify PNG copies without migrating references")
    modes.add_argument("--verify",action="store_true",help="verify original TIFF hashes by reconstructing in memory")
    modes.add_argument("--restore",type=Path,metavar="DESTINATION",help="reconstruct TIFF copies at a separate destination")
    parser.add_argument("--jobs",type=int,default=3)
    parser.add_argument("--level",type=int,choices=range(1,10),default=3)
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    root = args.archive.resolve(strict=True)
    if args.verify or args.restore:
        count = 0
        for path,info in archived_pngs(root):
            original = reconstruct(path.read_bytes(),info)
            if args.restore:
                dest_root = args.restore.resolve()
                dest = within(dest_root,dest_root/info["path"])
                dest.parent.mkdir(parents=True,exist_ok=True)
                durable_write(dest,original)
            count += 1
        print(f"Verified byte-for-byte TIFF reconstruction for {count} PNGs.")
        if not count:
            raise ValueError("No reversible PNGs found")
        return
    sources = sorted(within(root,p) for p in root.rglob("*")
                     if p.is_file() and p.suffix.lower() in {".tif",".tiff"})
    print(f"{len(sources)} TIFFs, {sum(p.stat().st_size for p in sources):,} bytes.",flush=True)
    if sources and (args.apply or args.keep_tiff):
        compact(root,sources,args.jobs,args.level,args.keep_tiff)


if __name__ == "__main__":
    main()
