# Nikon Z frame-to-frame timing, 23 November 2026

BOLOTIN18, DS-Fi3 2880 × 2048 RGB24, manual exposure 40 ms, gain 100, trigger off. Fixed 50× cross at X 39.5909 mm, Y 23.4109 mm and Z 628.70 µm. All completed routes returned to Z 628.70 µm.

## Measurements

| Test | Measured result |
| --- | --- |
| Stationary Nikon COM position reads | 87.5–87.8 ms median for the supported getter variants. Raw typed dispatch returned a COM object and was recorded as unavailable. |
| Settled-first, 24 moves of 0.10, 0.20 and 0.30 µm in both directions | Nikon command call 182.3 ms median. Pre-command Z read through first in-range readback 355.1–376.1 ms. Full verified two-frame cycle 1220.7 ms median. |
| Interleaved first-in-range comparison | Full two-frame cycle 822.6 ms median, versus 1218.3 ms for contemporaneous settled-first blocks. Largest same-height pair score difference 0.67%. Both profiles used the same checked route and retained settled references. |
| Continuous single frame, two repeated trials | All 20 within-block frame intervals under 400 ms, 328.8–339.0 ms. Largest same-height single-frame LoG differences 2.51% and 2.07% in the two trials. |
| Continuous single frame with inline tracking, LoG and lossless crop write | All 10 within-block frame intervals under 400 ms, 333.0–334.6 ms. Scoring and writing took 35.9 ms median. The largest same-height single-frame LoG difference was 1.62%. The settled-reference interval in that run was 934.2 ms median. |

The single-frame experiment used the existing Nikon relative command and waited for a fresh in-range readback after every move. It reused that just-verified value before the next move, with a 140 ms maximum age. It retained controller, interlock and independent XY checks at both ends of each six-move block. The reported frame intervals include the previous frame's inline processing and write where applicable. They exclude time between blocks, full-frame archival saves and final reporting. Trial coverage was one cross and a short movement range. Individual same-height sharpness differences exceeded the 2% comparison criterion in two trials. The scanner's normal verification policy remains in use.

## Local evidence

- COM: `C:\src\flakefinder\com_20261123_153542_198166_a7fd4e`
- Motion: `C:\src\flakefinder\motion_20261123_155106_039609_901bb4`
- First-in-range profiles: `C:\src\flakefinder\motion_20261123_155254_726978_05487d`
- Single-frame repeats: `C:\src\flakefinder\single_frame_timing_20261123_155423_105389` and `C:\src\flakefinder\single_frame_timing_20261123_155538_030041`
- Storage-inclusive run: `C:\src\flakefinder\single_frame_with_storage_20261123_155624_274945`
