# Direct Nikon objective switch, 18 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

On BOLOTIN18, the operator approved one adjacent switch with the sample
loaded and sufficient clearance for the existing Nikon interlock. The
baseline was slot 1 (5x) and Z 677.10 um. The direct Nikon LV COM route
connected to the physical controller and verified the mounted nosepiece,
the slot mapping, and the enabled interlock before commanding motion.

One write to Nosepiece.Position selected slot 2 (10x). The call returned in
0.557 s. The first post-command read at 0.732 s already showed slot 2 and
Z 667.10 um. Both readings remained unchanged through the last observation
at 1.246 s, and the controller reported no nosepiece error. The command
therefore changed the objective and the Z readback by -10.00 um. Sampling
began after the COM call returned, so intermediate motion was unobserved.

The command left the interlock enabled. No separate Z command, reverse
switch, or 20x switch was sent. This validates the direct 5x-to-10x route
under the tested configuration. Further objective changes need their own
clearance and verification of the resulting Z behavior.

Local log:
`C:\src\flakefinder\objective_switch_20261118_174654_927969\result.json`.
