# Reconstruction checkpoint · 6 December 2026

The [acceptance check against both briefs](brief_acceptance.md) records remaining requirements alongside the delivered work.

The hardware-reference follow-up added original Nikon header fields to the searchable catalogue and a read-only Tango controller survey. The clean-checkout Windows launcher independently completed Doctor, catalogue generation and the Friday replay. The full offline suite passed 224 tests and 35 subtests. [Standalone quickstart](quickstart.md)

The current checkout uses one FlakeFinder package. The old prototype, duplicate acquisition paths and obsolete throughput suite were retired in the second consolidation pass. The active viewer now supports manual gain and red/blue white-balance requests with confirmation from delivered frames. The experiment observer displays frame freshness and the run directory. The regression suite passed 222 tests and 35 subtests after removal of tests for retired code. A clean checkout passed 219 tests and 35 subtests with three external-data tests explicitly skipped. [Repository layout](repository_layout.md) · [Offline vendor audit](labview_analysis/OFFLINE_VENDOR_AUDIT.md)

The original state is local tag `reconstruction-baseline-e0f5e44`. Branch `reorganized` started clean at that commit, which was also the local main tip. The configured remote is origin. No fetch, push, dependency download, upload of microscopy data or history rewrite was used during this work.

## Preservation and migration

The original tracked tree contained 1,012,391,721 bytes. The local Git directory measured about 4.69 GB, including 3.08 GiB of loose objects and a 1.28 GiB pack. A historical 323.7 MB edge archive and a 111.2 MB candidate table explain part of that size. The externalization removed 917,067,910 bytes of tracked baseline content from the active checkout. Git history continues to contain its original objects. External archives occupy local storage; directory reorganization provides no corresponding reduction in total scientific storage.

All 1,826 files selected for preservation were copied locally and independently rehashed. The snapshot contains 1,002,019,778 bytes. The manifest marks 1,348 files external-only and retains distinct original paths including 112 repeated content hashes beyond their first occurrence. Source code, human-readable reports, numerical tables and small calibration records remain available. flakefinder/hardware/DSCam.dll remains the runtime copy. The external NIS-Elements ZIP was inspected in place. [Archive manifest](inventory/archive.csv) · [Baseline source and caller inventory](inventory/source.csv)

The application now has shared hardware, imaging, calibration, session and runtime modules. Old import paths resolve to their migrated implementations. Historical lab plans moved into `docs/lab`. The user’s Learning tree was preserved. The source inventory records static imports and obvious module names in launcher strings. Runtime dispatch and proprietary binary call graphs have partial coverage. [Architecture](architecture.md)

## Validation and decisions

The original offline suite had 232 passing tests and one failing synthetic end-to-end workflow. Its multi-objective fixture expected stationary frames at 20× while requesting mandatory fast mode. It now requests the stationary mode explicitly. The initial pytest run also hit a host temporary-directory permission error; a workspace-local test directory resolved that infrastructure issue. The corrected original suite passed all 233 tests. The integrated acceptance run then passed 240 tests and 35 subtests, including a separate-process service submission and the physical Friday archive replay. New coverage checks physical archive replay, session identity, independent holdouts, runtime controls, exclusive ownership, the optical survey and service dispatch.

Real evidence drove three decisions. The new surface fit requires independent interior verification. The existing focus metric remains the default. December’s raster remains a fixed-height control with unqualified registration. The declared brightfield/darkfield COM enum justifies a read-only comparison on the lab PC. The two supplied briefs end mid-sentence in the mounting and hardware-qualification sections respectively. The implementation uses their available text. [Scientific evidence](scientific_evidence.md) · [Operator guide](operation.md)

## Network accounting

The physical Wi-Fi and Ethernet counters on Hematite were sampled with psutil. Initial Wi-Fi counters were 213,500,379 received and 22,864,789 transmitted bytes, with Ethernet at zero. The machine-local ledger is `.local/transfer.json`. The monitor detects decreasing counters, records reset events and excludes the VPN and loopback interfaces. Host traffic includes other processes, LAN traffic and locally measurable client traffic. It cannot attribute usage to Codex, measure server-side traffic, recover every byte across resets or enforce a carrier cap. At resumption the monitor had counted 26,753,741 bytes and recorded three Wi-Fi resets. The briefs' thresholds are 1.5 GB for a warning, 1.8 GB for checkpointing and 2.0 GB for the ceiling.

## Next physical milestone

On BOLOTIN18, qualify a single stationary capture through the new service and observer. Verify original pixels, metadata, clean shutdown and reservation behavior before exercising the new pause and reconnect path. Physical accessory readback and fresh mounting calibration can then be checked independently. The development host has supplied no new hardware qualification. [Attended qualification procedures](hardware_capabilities.md)

## Status against the two reconstruction briefs

The final offline suite passed 241 tests and 35 subtests on Hematite. This includes a real hidden observer window using a synthetic journal and separate-process service dispatch including session attachment. The last archive verification matched all 1,826 hashes. At the final review the host counter had measured about 50 MB, with five reset events recorded across the work and interruptions.

| Requirement | Delivered or remaining |
|---|---|
| Preservation, repository inventory and local archive | Verified archive copies, baseline Git tag, migration map and restored-data tooling. The active tracked tree is about 96 MB. The Git object history remains local. |
| Evidence review and scientific defaults | Nine dates indexed, Friday replay and optical comparisons reproduced. The repository records invalid fits and registration outcomes alongside successful measurements. |
| Hardware ownership and attended workflow visibility | Allowlisted service, isolated worker, observer, preview, pause, cancellation and operator prompts exercised offline. The established interactive controls remain a separate service job. NIS and LabVIEW ownership still depend on operator coordination. |
| Session and mounting initialization | Persistent chip identity, measured boundary tools, surface holdouts and session-linked experiment history. Historical optics values remain separate from current readback. |
| Physical qualification and deployment | The local host is Hematite. BOLOTIN18 access is needed for new service/observer qualification, physical illumination identification, and any newly approved movements. Automatic BF/DF writes remain unqualified. |
