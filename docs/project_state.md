# FlakeFinder status - 29 December 2026

[Offline audit](offline_audit.md) - Saved stack replay and held-out height prediction are available. PDMS interface selection, adaptive scan safety and hBN identification remain open. The December 15-17 WSe2 data support offline controls. [Mosaic replay](../results/offline-mosaic-replay/README.md) | [Interior measurements](../results/wse2-interior/README.md)

The current checkout uses one FlakeFinder package. On an analysis computer you can browse saved images, mosaics, focus plots and journals, regenerate the catalogue and replay the final 4 December and small 7 December acquisitions. Use the launcher and the configured history directory described in the [quickstart](quickstart.md).

On BOLOTIN18 the service owns attended experiments, the observer displays reported progress and a reduced camera preview, and the manual viewer provides interactive controls. Read-only Nikon and Tango surveys write their own measurement records. The observer can open a run's files in the saved-data viewer. The 7 December run verified stationary native capture and a segmented pause/resume on BOLOTIN18. Viewer disconnect/reconnect remains untested on the instrument. [Operating procedure](operation.md) · [Hardware qualification](hardware_capabilities.md)

Initialization planning can read a saved overview for a registered mounting. A stack can acquire one bounded follow-up in an independently approved envelope. Surface fitting retains optical rejections and marks edge-only fits as provisional. The 7 December pilot exercised bounded motion and candidate replacement in a detached script. Integration into the service and manual intervention within a paused reservation remain open. [Operating procedure](operation.md) [Physical qualification](qualification.md)

## Historical checks through 7 December

- The 7 December Windows offline suite passed 238 tests and 35 subtests, including real Tk widget tests, isolated service dispatch with fixtures and replay against local physical measurements.
- The Friday replay reproduced individual focus scores and darkfield frame statistics. Both 20× brightfield directions failed the focus fit. The 50× bottom-site stack yielded two valid local peaks. The final rasters acquired at fixed height with zero locked overlap test pairs. Independent Linear flat-field grids improved median overlap agreement at all five tested objectives. [Scientific evidence](scientific_evidence.md)
- The 7 December review verified the flake mosaic repair against twelve held-out overlap pairs. The median error fell from 39.1 to 3.2 native pixels. Read the acquisition findings and recorded issues in the [7 December offline review](lab/reports/2026-12-07_OFFLINE_REVIEW.md).
- The published pre-7 December catalogue contains 540 journals, including 358 with an original decodable DS-Fi3 header. Camera quantities are scoped to the source observation, initial camera setting or reference frame. [Dataset catalogue](inventory/datasets.csv)

## Repository and data

Active hardware, viewer, science and workflow modules are under `flakefinder/`. Historical `Nikon_test`, `2d-finder`, `new_functions` and `optical_model` paths are retired. The baseline tag is `reconstruction-baseline-e0f5e44`. The external preservation snapshot contains 1,826 files verified against their original hashes. BOLOTIN18 writes new acquisitions to its lab-local `data` root. Hematite holds the date-organized copies for offline analysis and the larger preserved files and references. [Workstation storage](operation.md#storage-by-workstation) · [Archive manifest](inventory/archive.csv)

The physical Wi-Fi and Ethernet transfer ledger lives at `.local/transfer.json`. Its sample includes other host applications. Counter resets leave gaps, and the ledger does not enforce a carrier limit.

See the [acceptance check](brief_acceptance.md) for what both supplied briefs cover and which tasks remain.
