"""Small, flushed evidence logs shared by commissioning commands."""

from datetime import datetime, timezone
import json
from pathlib import Path
import time
import traceback


def error_detail(exc):
    result = {"type": type(exc).__name__, "message": str(exc),
              "args": repr(exc.args), "traceback": traceback.format_exc()}
    for name in ("hresult", "excepinfo", "argerror", "winerror", "errno"):
        value = getattr(exc, name, None)
        if value is not None:
            result[name] = value
    if isinstance(result.get("hresult"), int):
        result["hresult_hex"] = f"0x{result['hresult'] & 0xffffffff:08X}"
    return result


class Evidence:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.start = time.monotonic()

    def log(self, action, **data):
        row = {"utc": datetime.now(timezone.utc).isoformat(),
               "elapsed_s": time.monotonic() - self.start, "action": action, **data}
        line = json.dumps(row, default=str, allow_nan=False)
        print(line, flush=True)
        with (self.directory / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
        return row

    def attempt(self, label, function):
        self.log(label + " START")
        try:
            value = function()
            # Do not stringify COM objects: __str__ can invoke their default property.
            if not isinstance(value, (str, int, float, bool, list, dict, tuple, type(None))):
                value = {"python_type": type(value).__name__}
            self.log(label + " OK", value=value)
            return {"ok": True, "value": value}
        except Exception as exc:
            result = {"ok": False, "error": error_detail(exc)}
            self.log(label + " FAILED", **result)
            return result
