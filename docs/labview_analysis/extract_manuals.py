"""Extract preserved manuals for searching; never starts vendor programs."""
import argparse
import csv
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pdftotext', required=True, help='Existing PDF text utility')
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    root = here.parents[1]
    source = root/'hardware_reference/glovebox'
    output = here/'manual_text'
    output.mkdir(exist_ok=True)
    rows = []
    for index, pdf in enumerate(sorted(source.rglob('*.pdf')), 1):
        name = f'{index:02d}_{pdf.stem}.txt'
        # The bundled utility neither accepts stdin nor opens long Windows paths.
        with tempfile.TemporaryDirectory(prefix='pdf_extract_', dir=root) as scratch:
            assert Path(scratch).resolve().is_relative_to(root.resolve())
            short = Path(scratch)/'manual.pdf'
            short.write_bytes(pdf.read_bytes())
            result = subprocess.run([args.pdftotext, '-enc', 'UTF-8', '-layout', str(short), '-'],
                                    capture_output=True, check=True, timeout=60)
        (output/name).write_bytes(result.stdout)
        rows.append({'source_pdf':pdf.relative_to(root).as_posix(), 'text_file':name,
                     'physical_pages':result.stdout.count(b'\x0c')})
    with (output/'index.csv').open('w',newline='',encoding='utf8') as stream:
        writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f'Extracted {len(rows)} manuals. Original PDFs remain authoritative; page breaks are form-feed characters.')


if __name__ == '__main__':
    main()
