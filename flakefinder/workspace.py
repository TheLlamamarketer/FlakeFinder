"""Discover local acquisition, historical evidence and reference locations."""

import json
import os
import socket
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {'data': 'flakefinder-data', 'archive': 'flakefinder-archive',
            'reference': 'hardware-reference', 'history': 'flakefinder-archive'}


def roots():
    local = ROOT / '.local'
    host_config = local / f'workspace.{socket.gethostname().casefold()}.json'
    default_config = host_config if host_config.is_file() else local / 'workspace.json'
    config = Path(os.environ.get('FLAKEFINDER_CONFIG', default_config))
    values = json.loads(config.read_text(encoding='utf-8-sig')) if config.exists() else {}
    result = {}
    for key, default in DEFAULTS.items():
        value = os.environ.get('FLAKEFINDER_' + key.upper()) or values.get(key)
        path = Path(value).expanduser() if value else ROOT.parent / default
        result[key] = (config.parent / path).resolve()
    return result


def evidence(relative):
    """Resolve legacy corpus names in the checkout or versioned external snapshot."""
    relative = Path(relative)
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Expected a repository-relative evidence path')
    local = ROOT / relative
    if local.is_file():
        return local
    key = 'reference' if relative.parts[0] in ('hardware_reference', 'KsCamExample') else 'archive'
    return roots()[key] / 'e0f5e44' / relative
