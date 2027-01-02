# Everyday microscope controls

Use the lab PC with the microscope attended. Close competing camera clients. Use one live owner at a time. In PowerShell replace all capitalized placeholders with current readings or cleared limits.

| Operation | Needs | Independent of |
|---|---|---|
| positions list, rename, delete, mount | Local account storage | Hardware and microscope service |
| manual preview and snapshot | Camera, exclusive access | Motion, calibration and sample history |
| position, move, move-relative | Controller identity, fresh feedback, objective interlocks and rotation. Z targets need a matching interval. | Camera, campaign, stage matrix |
| autofocus | Current XYZ and rotation, objective, brightfield camera, Z interval and visible texture | Saved positions, surface, stage matrix, research initialization |
| focus-stack | Existing diagnostic stack settings | Adaptive autofocus and scanning |
| live-scan | Current focus, scan region, travel, focus window and verified camera-to-stage matrix | Prior survey, registered sample and campaign when using explicit travel |
| Research mapping, spectra and revisits | Their own mounting, optical references or measured candidate identities | Everyday positioning and focus |
| Replay, analysis and simulation | Corresponding local files or synthetic fixture | Instrument service |

## First use

1. Run .\ff.cmd doctor offline. On the lab PC use .\ff.cmd manual to inspect the sample and approach approximate focus. Close the viewer before another CLI workflow. Use Go / save in the viewer or the commands below.
2. Run positions mount each time you physically remount a sample, even with the same label. The microscope cannot sense a remount. A fresh setup can run without an identity. Anonymous positions share that uncertainty.
3. Read position. Use the actual cleared Z interval in micrometres for this mounting and objective. Supply it once or pass --z-bounds to an individual command.

~~~powershell
.\ff.cmd positions mount slide01
.\ff.cmd position
.\ff.cmd position --remember-z --z-bounds LOW HIGH
.\ff.cmd autofocus --step 0.5 --frames 2 --recovery-steps 4
.\ff.cmd position --save cornerA
.\ff.cmd move --x-mm X --y-mm Y
.\ff.cmd move-relative --dz-um DZ
.\ff.cmd position --save cornerB
.\ff.cmd positions list
.\ff.cmd move --return-name cornerA --only xy --autofocus
~~~

Absolute XY is in mm. Relative offsets and Z are in micrometres. For saved returns choose xy, z or xyz (default). Saved Z requires matching objective, slot, mounting and rotation. Restore the original rotation for saved coordinates. Update with position --update NAME, rename with positions rename OLD NEW and remove with positions delete NAME. The local book survives restarts.

Autofocus defaults to log1, the existing LoG energy at sigma 1 pixel. The adaptive controller scores textured tiles, starting with five positions around feedback Z. It extends a rejected peak within the recovery interval. Use --metric tenengrad for comparison, --roi X Y WIDTH HEIGHT for native pixels, --diagnostic for the full local curve and --return-start to restore starting Z after assessment. The frame total includes the initial settings frame. Rejected curves return to start. Hardware or delivery faults interrupt movement. Inspect feedback before resuming. In the viewer, Autofocus uses the selected metric, temporarily releases preview and stage ownership, then reconnects. Return + autofocus requires successful arrival.

The Qt viewer starts with native camera RGB. WSe2 and loaded contrast presets affect the display only. Click the feature of interest before Autofocus to use the displayed ROI. Without a click the search scores the whole frame. For the standard stage connection, choose a measured iris opening from the optical controls at 20x or 50x in brightfield. The stage worker checks readback and logs the change in the viewer directory. Check exposure after changing the opening.

## Scan after positioning

~~~powershell
.\ff.cmd live-scan --mount slide01 --objective 20 --corners cornerA cornerB --travel XMIN XMAX YMIN YMAX --seed CURRENT_Z --window LOW HIGH --anchors 1 --metric log1 --frequency 1 --frames 2 --policy stop --profile generic
~~~

Use --area with an absolute JSON polygon instead of corners if preferred. Scan travel is in mm. The seed is measured Z at the current XY. The scan learns its own surface. Generic candidates require independent material validation.

The local instrument profile retains a qualified calibration file and digest by workstation, objective, slot, optics and native geometry. The scan checks camera identifiers and geometry and reuses the saved scene when no explicit or profile scene is selected. Exposure, gain, processing and white balance are recorded for comparison. Check them in preview. The scanner verifies delivered settings against the selected detector. Supply --calibration PATH for a replacement matrix. Focus limits are separate and selected by host, port, objective slot, mounting and rotation. Recheck clearance when replacing the lens in a slot.

Physical commissioning is pending. First verify a diagnostic return on a textured control, then compare repeated landings from both directions, check the preview handoff, return to a named XY landmark and verify a short scan against its recorded frames.
