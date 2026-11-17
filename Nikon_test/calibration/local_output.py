"""Local destinations shared by acquisition tools."""

from datetime import datetime
import os
from pathlib import Path
import tempfile
import uuid


def local_run_path(prefix, root=None):
    if root is None:
        root = Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()) / 'FlakeFinder'
    name = f'{prefix}_{datetime.now():%Y%m%d_%H%M%S_%f}_{uuid.uuid4().hex[:6]}'
    return Path(root) / name
