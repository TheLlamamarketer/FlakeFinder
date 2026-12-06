# DS-Fi3 native crash investigation, 18 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

Host BOLOTIN18. Stationary DS-Fi3 at 2880 × 2048 RGB24, 40 ms exposure,
gain code 200, manual exposure and trigger off. The test question was whether
the process would crash in a ten-minute run and whether removing the lab
harness's 30-second traceback sampler affected sustained acquisition.
The camera code, SDK DLL and settings were the same for both runs.

## Crash evidence

Windows Application Error events recorded `0xC0000005` in the same
`python311.dll` build (3.11.5). The official matching PDB resolved these RVAs.
For the split functions, Windows unwind records linked the faulting code
ranges to the named functions.

| Local time | Run | RVA | Symbol and source |
| --- | --- | --- | --- |
| 17 Nov 14:53:17 | Camera soak | `0x1C19AE` | `PyCode_Addr2Line`, `Objects/codeobject.c:773` |
| 17 Nov 15:17:18 | Z-only watch | `0x252ACF` | `dump_frame`, `Python/traceback.c:1190` |
| 18 Nov 12:50:45 | Camera soak | `0x1C801B` | `dump_traceback`, `Python/traceback.c:1243` |

The two 17 Nov traces stop during their first scheduled stack dump. The 18 Nov
trace prints three scheduled dumps and faults as the fourth begins. The camera
was not opened by the Z-only worker. Together, the interrupted dumps and native
symbols identify traceback sampling as the immediate failure path. The earlier
Nikon SDK `-10` is a separate symptom and was not reproduced by these crashes.

Removed periodic stack dumping from the lab worker. Fatal exception logging
and the parent process timeout remain active. No installed Nikon or Python
software was modified.

Sources: [official Python 3.11.5 symbols](https://www.python.org/ftp/python/3.11.5/amd64/),
[CPython 3.11.5 traceback code](https://github.com/python/cpython/blob/v3.11.5/Python/traceback.c#L1180-L1260),
and [CPython 3.11.5 periodic dump implementation](https://github.com/python/cpython/blob/v3.11.5/Modules/faulthandler.c).

## Ten-minute trials

- Sampler enabled: 8,991 frames in 600 seconds (14.985 fps), zero skipped
  frame numbers, zero recovered SDK access errors, zero camera-setting
  changes. Both short reopen checks, the freshness check and local TIFF
  readback passed. Data folder `C:\src\flakefinder\camera_10min_20261118_130910_482`.

- Sampler removed: 8,991 frames in 600 seconds (14.985 fps), zero skipped
  frame numbers, zero recovered SDK access errors, zero camera-setting
  changes. All follow-up camera phases passed. Data folder
  `C:\src\flakefinder\camera_10min_crash_only_20261118_132007_543`.

The archived Python sources differ only in the removal of periodic sampling.
Both trials passed, so the two trial outcomes alone do not establish a causal
difference. The recorded faulting symbols and interrupted dumps identify the
failure path. The earlier SDK `-10` remains an independent reliability issue.
The 31 camera and follow-up offline tests passed after the change.
