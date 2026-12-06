"""Acquire a read-only Tango controller and axis evidence record."""
from datetime import datetime, timezone
import json

from flakefinder.calibration.config import MotionSettings
from flakefinder.hardware.motion import TangoXY, verify_tango_port
from flakefinder.runtime import event


def survey(directory, port, baud):
    verify_tango_port(port)
    with TangoXY(MotionSettings(xy_port=port, xy_baud=baud)) as stage:
        reading = stage.status_snapshot()
    result = dict(schema_version=1, utc=datetime.now(timezone.utc).isoformat(),
                  port=port, baud=baud, **reading)
    output = directory/"tango-status.json"
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
    event("tango_readback",readback=result)
    print(output,flush=True)
