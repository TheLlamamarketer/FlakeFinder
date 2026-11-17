"""Read-only source inventory; never loads a VI, DLL, driver, or controller.

Run from any directory with Python. Writes evidence beside this script.
Binary strings are clues, NOT a LabVIEW block-diagram disassembly.
"""
from pathlib import Path
import csv
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = ROOT / "hardware_reference/glovebox"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdftotext", help="Optional path to an existing pdftotext executable")
    args = parser.parse_args()
    # Preserve the original 17 November inventory as historical evidence.
    evidence = HERE / "evidence_current"
    evidence.mkdir(exist_ok=True)
    rows, strings, compressed_strings, archives = [], {}, {}, {}
    pattern = re.compile(
        r"\.vi|\.ctl|\.dll|\.exe|\.tlb|\.ocx|\.llb|\.txt|\.mac|\.vbs|"
        r"\.lvlib|\.xml|COM\d|ASRL|VISA|Nikon|NIS|Tango|Marz|Patch|"
        r"LinLab|Scientifica|DAQ|Thermo|TTi|EL302|Shuttle|USB|Serial|"
        r"Focus|Connect|Disconnect|Initialize|Close|Error|Limit|Position|"
        r"Baud|Parity|Stop|Timeout|Trigger|Capture|Camera|TCP|ActiveX|"
        r"Temperature|Voltage|Current|National Instruments|ZDrive|INikon|"
        r"Baud|Serial|Error|\.ini|ASRL|Speed|Calibr|Reset|Shutdown|Disconn",
        re.I,
    )
    for path in sorted(SOURCE.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(SOURCE).as_posix()
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        rows.append({"path": rel, "bytes": path.stat().st_size,
                     "extension": path.suffix.lower(), "sha256": digest})
        if path.suffix.lower() in {".vi", ".ctl", ".lnk"}:
            data = path.read_bytes()
            hits = []
            for regex, encoding in [(rb"[\x20-\x7e]{4,}", "ascii"),
                                    (rb"(?:[\x20-\x7e]\x00){4,}", "utf-16-le")]:
                for match in re.finditer(regex, data):
                    value = match.group().decode(encoding)
                    if pattern.search(value):
                        hits.append({"offset": match.start(), "encoding": encoding,
                                     "text": value})
            strings[rel] = sorted(hits, key=lambda h: h["offset"])
            compressed = []
            for match in re.finditer(rb"\x78[\x01\x5e\x9c\xda]", data):
                try:
                    decoder = zlib.decompressobj()
                    decoded = decoder.decompress(data[match.start():], 8_000_000)
                    if not decoder.eof:
                        continue
                except zlib.error:
                    continue
                for token in re.finditer(rb"[\x20-\x7e]{4,}", decoded):
                    value = token.group().decode("ascii")
                    if pattern.search(value):
                        compressed.append({"stream_file_offset": match.start(),
                                           "decoded_offset": token.start(), "text": value})
            compressed_strings[rel] = compressed
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                archives[rel] = [{"path": i.filename, "bytes": i.file_size,
                                  "compressed_bytes": i.compress_size}
                                 for i in archive.infolist()]
    with (evidence / "files.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["path", "bytes", "extension", "sha256"])
        writer.writeheader()
        writer.writerows(rows)
    for name, data in [("binary_strings.json", strings),
                       ("compressed_strings.json", compressed_strings),
                       ("archives.json", archives)]:
        (evidence / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
    if args.pdftotext:
        pdfs = []
        for path in sorted(SOURCE.rglob("*.pdf")):
            with tempfile.TemporaryDirectory(prefix="pdf_inventory_", dir=ROOT) as scratch:
                assert Path(scratch).resolve().is_relative_to(ROOT.resolve())
                short = Path(scratch)/"manual.pdf"
                short.write_bytes(path.read_bytes())
                result = subprocess.run([args.pdftotext, "-enc", "UTF-8", "-layout", str(short), "-"],
                                        capture_output=True, timeout=45)
            pages = result.stdout.decode("utf-8", errors="replace").split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            excerpts = []
            for page_number, page in enumerate(pages, 1):
                lines = page.splitlines()
                for i, line in enumerate(lines):
                    if re.search(r"RS.?232|USB interface|serial interface|USB port|"
                                 r"NikonLV|ActiveX|Ethernet|COM port", line, re.I):
                        excerpts.append({"pdf_page": page_number,
                                         "text": "\n".join(lines[max(0, i-1):i+3])})
            pdfs.append({"path": path.relative_to(SOURCE).as_posix(),
                         "exit_code": result.returncode, "pages": len(pages),
                         "first_page": pages[0] if pages else "",
                         "interface_excerpts": excerpts[:12]})
        (evidence / "pdf_index.json").write_text(json.dumps(pdfs, indent=2), encoding="utf-8")
    print(f"Inventoried {len(rows)} files, {sum(r['bytes'] for r in rows):,} bytes; "
          f"scanned {len(strings)} VI/control/shortcut files; listed {len(archives)} ZIPs.")


if __name__ == "__main__":
    main()
