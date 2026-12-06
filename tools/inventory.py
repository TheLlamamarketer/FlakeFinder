"""Produce a local baseline source inventory and identify static and script callers."""
import ast
import csv
from collections import defaultdict
from pathlib import Path
import subprocess

from flakefinder.workspace import ROOT

BASE = 'e0f5e44'
GROUPS = {
    'Nikon_test': ('acquisition, calibration and offline replay', 'mixed; inspect procedure qualification', 'retain qualified paths and migrate tested units'),
    'optical_model': ('optical modelling and evaluation', 'experimental', 'retain independent model comparisons'),
    'new_functions': ('color analysis and visualization', 'experimental', 'flakefinder/detection'),
    'Learning': ('education', 'learning', 'preserve'),
    '2d-finder': ('prior scanning and hardware reference', 'historical', 'reference only'),
    'KsCamExample': ('Nikon SDK reference', 'vendor reference', 'external reference snapshot'),
    'results': ('historical experiment-specific replay', 'historical', 'preserve with matching corpus'),
    'tests': ('offline regression', 'active', 'retain'),
}


def main():
    names = subprocess.check_output(['git', 'ls-tree', '-r', '--name-only', BASE], cwd=ROOT).decode().splitlines()
    sources = [p for p in names if Path(p).suffix.lower() in {'.py','.ps1','.bat','.cpp','.h'}]
    modules = {p[:-3].replace('/', '.').removesuffix('.__init__'): p for p in sources if p.endswith('.py')}
    callers = defaultdict(set)
    for p in sources:
        text = subprocess.check_output(['git','show',BASE+':'+p], cwd=ROOT).decode('utf-8-sig',errors='replace')
        if p.endswith('.py'):
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    refs = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    prefix = p.split('/')[:-node.level] if node.level else []
                    mod = '.'.join([*prefix, node.module] if node.module else prefix)
                    refs = [mod, *[mod+'.'+a.name for a in node.names]]
                else:
                    continue
                for ref in refs:
                    if ref in modules:
                        callers[modules[ref]].add(p)
        if p.endswith(('.ps1','.bat','.py')):
            for mod, candidate in modules.items():
                if mod in text or candidate in text.replace(chr(92), '/'):
                    callers[candidate].add(p)
    out = ROOT/'docs/inventory/source.csv'
    with out.open('w',newline='',encoding='utf8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['baseline_path','purpose','status','action_or_destination','detected_callers'])
        for p in sources:
            group = GROUPS.get(p.split('/')[0], ('repository tooling or historical script','review individually','retain'))
            writer.writerow([p,*group,'|'.join(sorted(callers[p]-{p}))])


if __name__ == '__main__':
    main()
