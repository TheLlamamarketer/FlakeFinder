"""Use the installed Nikon COM object through IDispatch."""

PROGID = "Nikon.LvMic.NikonLv.1"


def open_nikon(active=False):
    import pythoncom
    from pywintypes import IID
    from win32com.client.dynamic import DumbDispatch
    from flakefinder.ownership import join
    join()

    clsid = IID(PROGID)
    if active:
        obj = pythoncom.GetActiveObject(clsid).QueryInterface(pythoncom.IID_IDispatch)
    else:
        context = pythoncom.CLSCTX_INPROC_SERVER | pythoncom.CLSCTX_LOCAL_SERVER
        obj = pythoncom.CoCreateInstance(clsid, None, context, pythoncom.IID_IDispatch)
    return DumbDispatch(obj, PROGID)


class FocusDispatch:
    """Resolve member IDs from this installed server once per session."""

    def __init__(self, drive):
        import pythoncom

        self.drive = drive
        self.dispatch = drive._oleobj_
        self.call = pythoncom.DISPATCH_METHOD
        self.position_id = self.dispatch.GetIDsOfNames("Position")
        self.relative_id = self.dispatch.GetIDsOfNames("MoveRelative")
        self.abort_id = self.dispatch.GetIDsOfNames("AbortZ")

    def position(self):
        # Nikon returns a scalar wrapper for Position on the physical LV controller.
        value = self.drive.Position
        return value() if callable(value) else value

    def move_relative(self, counts):
        self.dispatch.Invoke(self.relative_id, 0, self.call, False, counts)

    def abort(self):
        self.dispatch.Invoke(self.abort_id, 0, self.call, False)
