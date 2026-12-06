"""Cross-reference local LabVIEW, Nikon manuals, package binaries and observed COM types."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from flakefinder.workspace import ROOT, evidence, roots


def labview():
    root = roots()['reference'] / 'e0f5e44/hardware_reference/glovebox'
    entries = sorted(root.rglob('*'))
    vis = [p for p in entries if p.suffix.lower() in ('.vi', '.ctl')]
    names = defaultdict(list)
    for path in vis:
        names[path.name.casefold()].append(path.relative_to(root).as_posix())
    archived = ROOT / 'docs/labview_analysis/evidence_current'
    graph = {}
    groups = {
        'motion': r'VISA|ASRL|TANGO|\b(?:mor|moa)\b',
        'optics': r'NIKONLV|Nosepiece|(?:Bright|Dark)\s*Field|ObservationMode|Preset|FilterBlock|EpiLamp|EpiShutter|ZDrive',
        'camera': r'CAM_(?:Open|GetImage|Command)|\.mac\b|nis_ar|AutoCapture|CameraSet',
        'temperature': r'DAQmx|Thermocouple|EL302|EX355|\bVSET\b',
        'interlock': r'Interlock|SoftwareLowerLimit|SoftwareUpperLimit|Emergency|LimitSwitch|AbortZ',
    }
    sources = [json.loads((archived/f).read_bytes()) for f in ('binary_strings.json','compressed_strings.json')]
    matched = set()
    for path in vis:
        rel = path.relative_to(root).as_posix()
        references = {}
        candidates = defaultdict(set)
        tokens = [hit['text'] for source in sources for hit in source.get(rel, [])]
        for token in tokens:
            for name in names:
                if name in token.casefold() and name != path.name.casefold():
                    references[name] = names[name]
            for group, pattern in groups.items():
                if len(token) < 280 and re.search(pattern,token,re.I):
                    candidates[group].add(token)
        if tokens:
            matched.add(rel)
        graph[rel] = dict(sha256=sha256(path.read_bytes()).hexdigest(), references=references,
                          embedded_labels={k:sorted(v)[:16] for k,v in candidates.items()})
    macros = {}
    for path in entries:
        if path.suffix.lower() not in ('.mac','.bat'):
            continue
        text = path.read_text(encoding='latin1')
        macros[path.relative_to(root).as_posix()] = sorted(set(re.findall(r'\b([\w]+)\s*\(', text)))
    xml = ET.fromstring(evidence('hardware_reference/glovebox/ECON.xml').read_text(encoding='shift_jis'))
    presets = {mode: [r.attrib for r in xml.iter('VALUE') if r.get('OBSERVATION')==mode]
               for mode in ('BF','DF')}
    return dict(binary_components=len(vis), indexed_components=len(matched), graph=graph,
                duplicate_binary_names={name:paths for name,paths in names.items() if len(paths)>1},
                macro_calls=macros, archived_presets=presets)


def export_info(objdump, blob, name, scratch):
    target = scratch / PurePosixPath(name).name
    target.write_bytes(blob)
    proc = subprocess.run([objdump,'-p',str(target)],capture_output=True,check=True,text=True,timeout=20)
    report = proc.stdout
    lines = report.splitlines()
    exports = []
    active = False
    for line in lines:
        if '[Ordinal/Name Pointer]' in line or '[Ordinal/Name Pointer] Table' in line:
            active = True
            continue
        if active:
            match = re.match(r'^\s*\[\s*\d+\]\s+([\w?@.$]+)\s*$',line)
            if match:
                exports.append(match[1])
            elif line.strip():
                break
    return dict(sha256=sha256(blob).hexdigest(),
                format=next((x.split('file format')[-1].strip() for x in lines if 'file format' in x),None),
                dependencies=re.findall(r'DLL Name:\s*(\S+)',report), exports=exports)


def nikon(path,objdump,out):
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory(dir=out) as folder:
        names = archive.namelist()
        target_names = [p for p in names if PurePosixPath(p).name.casefold() in
                        {'nikonlv.dll','mipdevicemsg.dll','mipparam2.dll','v6_w32_grabber_nikon_ds-fi3.dll'}]
        results = {name:export_info(objdump,archive.read(name),name,Path(folder)) for name in target_names}
        sdk = evidence('KsCamExample/SDK/DSCam.dll')
        results['SDK sample/DSCam.dll']=export_info(objdump,sdk.read_bytes(),sdk.name,Path(folder))
        dll=ROOT/'flakefinder/hardware/DSCam.dll'
        results['FlakeFinder runtime/DSCam.dll']=export_info(objdump,dll.read_bytes(),dll.name,Path(folder))
        helpers = []
        for name in names:
            if name.lower().endswith('.chm'):
                (out/PurePosixPath(name).name).write_bytes(archive.read(name))
                helpers.append(PurePosixPath(name).name)
        definitions={}
        for name in names:
            if '/Catalog/NikonLV' in name and name.endswith('/Definition.xml'):
                root=ET.fromstring(archive.read(name))
                definitions[name]=sorted({value for obj in root.iter() for value in obj.attrib.values()
                                           if re.search(r'illum|nosepiece|shutter|aperture|filter|dark|bright|field stop',value,re.I)})
        return dict(zip_entries=len(names), suffix_counts=dict(Counter(PurePosixPath(n).suffix.lower() for n in names)),
                    driver_binaries=results, help_files=helpers, catalog_definitions=definitions)


def com(path):
    raw=path.read_bytes()
    data=json.loads(raw)
    result={}
    for library in data['libraries']:
        for interface in library['types']:
            if not interface['name'].startswith(('I','Enum')):
                continue
            members=[]
            for member in interface.get('members',[]):
                names=member.get('names',[])
                if names and not names[0].startswith('_') and 'memid=' in member.get('descriptor',''):
                    signature=member['descriptor']
                    match=re.search(r'memid=(-?\d+).*?invkind=(\d+)', signature)
                    if match:
                        members.append(dict(name=names[0],args=names[1:],dispid=int(match[1]),invkind=int(match[2])))
            if members or interface.get('variables'):
                result[interface['name']]=dict(members=members,enum=interface.get('variables',[]))
    return dict(sha256=sha256(raw).hexdigest(), interfaces=result)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('nis_zip',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--objdump',default='objdump')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    com_record,=sorted((roots()['history']/'2026-12-04').rglob('darkfield-interface.json'))
    result=dict(labview=labview(), nikon=nikon(args.nis_zip,args.objdump,args.output), installed_com=com(com_record))
    (args.output/'audit.json').write_text(json.dumps(result,indent=2,ensure_ascii=True),encoding='utf8')
    print({k:len(v) for k,v in result.items()})


if __name__=='__main__':
    main()
