"""Local destinations shared by acquisition tools."""

from datetime import datetime
from pathlib import Path
import uuid
from flakefinder.workspace import roots


def local_run_path(prefix, root=None):
    if root is None:
        root = roots()['data']
    name = f'{prefix}_{datetime.now():%Y%m%d_%H%M%S_%f}_{uuid.uuid4().hex[:6]}'
    return Path(root) / name
