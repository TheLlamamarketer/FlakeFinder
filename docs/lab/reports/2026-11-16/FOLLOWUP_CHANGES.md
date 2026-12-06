# Follow-up implementation and evidence retention

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../../operation.md) and [scientific evidence](../../../scientific_evidence.md).

Use the current `docs/lab/LAB_WALKTHROUGH.md`, starting with
`python flakefinder/workflows/run_followup.py --only z`. The archived first-visit guide and
the original results report are historical evidence.

The follow-up runner creates local evidence directories automatically unless an
explicit output is supplied. Isolated workers diagnose generated NikonLv,
Dispatch and active-object paths, independent Tango readback, a five-minute camera
run, two short reopening checks, fresh-frame timing without writes and temporary
local/comparison storage tests. Workers have native-call deadlines, flushed event
logs and hang traces. Exact deployed source is archived with every suite.

Z diagnostics attempt every scalar readback independently of mount status, retain
full COM error fields, inspect 32/64-bit registration and enumerate Nikon devices.
Explicit options test documented Refresh/Connect and selection of a nonsimulator
device. Movement remains gated. The motion adapter now defaults to the generated
class used by the original 2d-finder wrapper and supports callable scalar getters.

Diagnostic camera acquisition logs bounded SDK event/error histories and allows
three bounded retries of access-denied errors. Such recovery produces a review
status, not a clean pass. Ordinary automated calibration retains zero retries.
Serial equality no longer rejects valid frames; both serials are recorded. Fi3
type, buffer, pixel format and dimension validation remain enforced.

The camera follow-up keeps one reference per session, at most two brightness-anomaly
pairs and one pre-error frame. Storage tests verify and remove each temporary TIFF.
The legacy large benchmark suite also discards successful bulk outputs by default.
`manual-stack` measures three frames per manually chosen position and saves only
one full image; it supports real focus experiments without a working COM link.

Authorized cleanup removed 364 completed benchmark TIFFs, 6,441,362,432 bytes.
Sixteen original TIFFs remain: the first frame, three references and twelve
stability samples. The raw first buffer, every original measurement/console log,
plots and the 380-image pixel-hash inventory remain. The cleanup manifest records
full-file SHA-256 hashes before deletion. Unrelated results were not pruned.

Offline validation: 82 tests under flakefinder/tests and 16 tests under tests pass.
These include transient/permanent SDK errors, serial-zero frames, unknown mount
with usable Position, detailed COM errors, failed device selection, independent
worker continuation, temporary-file cleanup, image caps, manual stacks and bundling.
No microscope connection or movement was executed during development. Physical
diagnostic results and any further hardware fixes remain for the laboratory visit.
