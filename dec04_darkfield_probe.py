"""Read Nikon COM interface declarations only. No setters, motion or camera access."""
import json
from datetime import datetime
from pathlib import Path
import socket


def describe(info):
    attr = info.GetTypeAttr()
    name = info.GetDocumentation(-1)[0]
    result = {"name": name, "type_attributes": repr(attr), "members": [], "variables": []}
    for i in range(attr[8]):
        try:
            desc = info.GetFuncDesc(i)
            result["members"].append({"names": list(info.GetNames(desc[0])),
                                      "documentation": repr(info.GetDocumentation(desc[0])),
                                      "descriptor": repr(desc)})
        except Exception as exc:
            result["members"].append({"index": i, "error": repr(exc)})
    for i in range(attr[9]):
        try:
            desc = info.GetVarDesc(i)
            result["variables"].append({"names": list(info.GetNames(desc[0])),
                                        "documentation": repr(info.GetDocumentation(desc[0])),
                                        "descriptor": repr(desc)})
        except Exception as exc:
            result["variables"].append({"index": i, "error": repr(exc)})
    return result


def main():
    if socket.gethostname().casefold() != 'bolotin18':
        raise RuntimeError('Run on BOLOTIN18, the microscope PC.')
    import pythoncom
    from Nikon_test.calibration.nikon_dispatch import open_nikon
    root = Path(r'C:\src\flakefinder\dec04-candidate')
    out = root / ('darkfield-interface-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.json')
    out.parent.mkdir(parents=True, exist_ok=True)
    results = {'host': socket.gethostname(), 'interfaces': [], 'libraries': [], 'errors': []}
    pythoncom.CoInitialize()
    owner = device = None
    try:
        owner = open_nikon()
        objects = [('NikonLv', owner)]
        try:
            device = owner.Device  # existing read-only object getter
            objects.append(('Device', device))
        except Exception as exc:
            results['errors'].append(['Device getter', repr(exc)])
        seen = set()
        for label, obj in objects:
            try:
                info = obj._oleobj_.GetTypeInfo()
                results['interfaces'].append({'object': label, **describe(info)})
                lib, _ = info.GetContainingTypeLib()
                libattr = repr(lib.GetLibAttr())
                if libattr in seen:
                    continue
                seen.add(libattr)
                entry = {'attributes': libattr, 'name': repr(lib.GetDocumentation(-1)), 'types': []}
                results['libraries'].append(entry)
                for i in range(lib.GetTypeInfoCount()):
                    try:
                        entry['types'].append(describe(lib.GetTypeInfo(i)))
                    except Exception as exc:
                        entry['types'].append({'index': i, 'error': repr(exc)})
            except Exception as exc:
                results['errors'].append([label, repr(exc)])
    except Exception as exc:
        results['errors'].append(['open Nikon COM', repr(exc)])
    finally:
        objects = []
        owner = device = None
        pythoncom.CoUninitialize()
        with out.open('x', encoding='utf-8') as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
    print(out)
    print('Interfaces:', len(results['interfaces']), 'Libraries:', len(results['libraries']))
    if results['errors']:
        print('Some declarations unavailable; send the JSON anyway.')
    return 0 if results['interfaces'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
