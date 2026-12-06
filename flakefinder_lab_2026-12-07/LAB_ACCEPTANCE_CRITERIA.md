# Acceptance gates — 7 December 2026

Use status PASS, FAIL, BLOCKED, NOT ATTEMPTED or PARTIAL. A completed command or an offline test is not a physical pass. Numerical focus tolerance must be set from intended objective/feature and existing measured evidence before evaluating holdouts; no universal Z value is assumed. The operator must authorize physical motion within a verified envelope.

| Gate | Required evidence | Failure action |
|---|---|---|
| A1 runtime | Native TIFF/JSON, delivered settings, recent preview, unique reservation, clean subsequent acquisition | Inspect service log and ownership; stop on uncertain native cleanup |
| A2 Linear | Frame metadata code 80; recorded exposure/gain/WB/profile and no unexpected preset changes | Inspect settings; record failure; do not use as quantitative data |
| A3 stationary pause | Actual PAUSED checkpoint, no new acquisitions while paused, reconnect, segment metadata on resume; completed files retained | Do not generalize to motion resume; preserve logs |
| B1 fixed focus | Fresh point, same profile and XY, both directions bracket feature, uncertainty and repeatability recorded, returned Z verified | Reassess geometry, profile and safe range; no blind retry |
| B2 adaptive | Original intentional boundary rejection, decision, at most one follow-up inside envelope, accepted bracket if reachable; raw journals retained | Distinguish budget/geometry/ambiguity; failure is valid data |
| C optics | BF and DF physically corroborated, native readback and pre/post Z/XY, no unplanned motion; profile documented | Stop uncertain transitions; report read-only capability if write unqualified |
| D geometry | Current mount and verified image-to-stage transform, outline reviewed, candidate and reserve locations | Manual seeded geometry if automatic overview blocked; retain provenance |
| D fit | Distributed accepted perimeter measurements, no duplicate sites, inlier coverage across chip, uncertainty reported; rejected sites retained | Reposition on clean reserve locations within approval; limit attempts |
| D verification | Ideally 3–5 independent interior points spanning hull; all in-hull errors within frozen application-specific tolerance; edge-to-surface bias considered | Provisional or failed, restrict scope; no dependent motion solely on fit |
| E second chip | New mounting, same explicit validity criteria, no reuse of prior absolute plane | Mark provisional if blank interior cannot verify; no downstream automatic scan |
| F raster | Reviewed compatible surface and plan, no silent fixed-Z substitution, independent focus checks, fresh frames and actual overlap result | Stop pilot, diagnose; report acquisition vs registration separately |
| F revisit | Qualified objective switch, distinctive target physically reacquired, stage-only and corrected error, focus evidence | Record failed landing/correction; don't expand to more objectives |

Report fit status, accepted and rejected counts by side, candidate replacements, hull area vs intended scan coverage, predicted vs measured Z, signed bias, RMS and maximum absolute error, repeatability, acquisition counts and elapsed time. Keep actual hardware readbacks distinct from requested values and optical labels. A conditional covariance estimate excludes unknown systematics; do not treat it as full absolute uncertainty. Do not call an edge-only fit independently verified. Do not call a raster qualified based solely on TIFF count.

Minimum successful day: current runtime/observer and stationary acquisition physically qualified; at least one reproducible bracketed stack and bounded recovery attempt with interpretable result. Target: patterned chip plane with independent checks, second chip attempted with honest status. Stretch: small compatible surface-following raster and 20x/50x revisit. Manual intervention during paused motion and fully autonomous initialization remain development work unless specifically implemented and separately qualified today.
