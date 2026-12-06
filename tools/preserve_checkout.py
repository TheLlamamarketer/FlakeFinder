"""Copy the historical checkout corpus locally and verify it before any retirement.

Run as python -m tools.preserve_checkout. Reads the immutable baseline tree.
The inventory also supports restoring an individual historical relative path.
"""

import argparse
import csv
import hashlib
import os
import tempfile
import shutil
import subprocess
from pathlib import Path

from flakefinder.workspace import ROOT, roots


BASE = 'e0f5e44'
MANIFEST = ROOT / 'docs/inventory/archive.csv'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def collection(name):
    top = name.split('/')[0]
    if top in ('KsCamExample', 'hardware_reference'):
        return 'reference'
    if (top in ('results', 'data', 'FlakeFinder_presentation_revision_2026-12-01')
            or name.startswith(('cross_', '2d-finder/Dataset/'))):
        return 'archive'
    return None


def retire(name):
    p = Path(name)
    if name.startswith('results/'):
        return p.suffix.lower() not in ('.md', '.py', '.csv', '.json', '.txt', '.ps1')
    if name.startswith('data/'):
        return p.suffix != '.json'
    if name.startswith('hardware_reference/'):
        return p.suffix.lower() not in ('.xml', '.md', '.json', '.txt')
    return True


def copy_baseline():
    names = subprocess.check_output(['git', 'ls-tree', '-rz', '--name-only', BASE], cwd=ROOT)
    locations = roots()
    rows = []
    for name in sorted(names.decode().strip('\0').split('\0')):
        key = collection(name)
        if not key:
            continue
        src = ROOT / name
        dst = locations[key] / BASE / name
        if not src.is_file():
            raise FileNotFoundError(src)
        expected = digest(src)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            with src.open('rb') as a, dst.open('xb') as b:
                shutil.copyfileobj(a, b)
        if digest(dst) != expected:
            raise ValueError(f'Archive verification failed for {name}')
        rows.append((name, key, src.stat().st_size, expected, int(retire(name))))
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open('w', newline='', encoding='utf8') as stream:
        writer = csv.writer(stream)
        writer.writerow(('original_path', 'root', 'bytes', 'sha256', 'external_only'))
        writer.writerows(rows)
    print(len(rows), 'verified files,', sum(r[2] for r in rows), 'bytes')


def checked_files():
    locations = roots()
    with MANIFEST.open(encoding='utf8') as stream:
        for row in csv.DictReader(stream):
            name = Path(row['original_path'])
            if name.is_absolute() or '..' in name.parts or collection(name.as_posix()) != row['root']:
                raise ValueError(f'Invalid manifest path {name}')
            yield row, ROOT / name, locations[row['root']] / BASE / name


def recover_git(row, archived):
    """Populate an absent external snapshot file from existing local Git objects."""
    if archived.exists():
        return
    archived.parent.mkdir(parents=True,exist_ok=True)
    name = row['original_path']
    source = BASE + ':' + name
    with tempfile.NamedTemporaryFile(dir=archived.parent,delete=False) as stream:
        temp = Path(stream.name)
    try:
        # Windows checkouts can apply a text EOL filter. Accept only the manifest digest.
        for options in (['blob',source],['--filters','--path='+name,source]):
            with temp.open('wb') as stream:
                subprocess.run(['git','cat-file',*options],cwd=ROOT,stdout=stream,
                               env={**os.environ,'GIT_NO_LAZY_FETCH':'1'},check=True)
            if digest(temp)==row['sha256']:
                # Exclusive publication also protects preexisting archive copies.
                try:
                    os.link(temp,archived)
                except FileExistsError:
                    pass
                except OSError:
                    # Removable volumes may lack hard links.
                    try:
                        out=archived.open('xb')
                    except FileExistsError:
                        return
                    try:
                        with out, temp.open('rb') as src:
                            shutil.copyfileobj(src,out)
                    except BaseException:
                        archived.unlink(missing_ok=True)
                        raise
                return
        raise ValueError(f'Local Git bytes do not match the archive manifest for {name}')
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['copy', 'verify', 'restore', 'recover-git'])
    parser.add_argument('prefix', nargs='?', default='')
    args = parser.parse_args()
    if args.action == 'copy':
        return copy_baseline()
    count = 0
    for row, local, archived in checked_files():
        if not row['original_path'].startswith(args.prefix):
            continue
        if args.action == 'recover-git':
            recover_git(row, archived)
        if digest(archived) != row['sha256']:
            raise ValueError(f'Checksum failed for {archived}')
        if args.action == 'restore':
            if local.exists() and digest(local) != row['sha256']:
                raise ValueError(f'Local file differs: {local}')
            if not local.exists():
                local.parent.mkdir(parents=True, exist_ok=True)
                with archived.open('rb') as a, local.open('xb') as b:
                    shutil.copyfileobj(a, b)
                if digest(local) != row['sha256']:
                    raise ValueError(f'Copy verification failed: {local}')
        count += 1
    if not count:
        parser.error('No archive entries matched')
    print(count, 'files verified')


if __name__ == '__main__':
    main()
