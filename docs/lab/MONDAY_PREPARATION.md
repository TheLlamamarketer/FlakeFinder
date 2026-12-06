# Monday preparation and offline verification

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

[Runbook and experiment queue](MONDAY_LAB_RUNBOOK.md) · [PowerShell acquisition commands](../../tools/lab/monday_lab.ps1)

## Complete paths exercised

| Experiments | Evidence |
| --- | --- |
| E01, E12 | The mocked CLI wrote two original RGB frames per raster tile, committed a supervised pilot, computed a lunch budget at a simulated 3.00 s/tile, and resumed. Permission, low-disk, camera fault and deadline cases preserved the committed prefix. A separate exact-field matched camera-guard trial produced a timing and image comparison. The 50× focus-validation route also completed through the pilot and lunch resume interface. |
| E02 | Friday’s 48 original 5× fields produced a registered overview, four fitted sides, 12 edge sites, 12 alternatives and 16 distributed cross candidates. A real Cross B landing still needs optical inspection. |
| E03, E04, E05 | Replayed all 18 archived edge stacks with RGB and grayscale, three profile windows, all three width estimators, alignment and competing-transition diagnostics. Reconstructed the archived 33-cross comparison. The mocked target route acquired 50× edge stacks, froze a plane, validated a separate cross with that frozen plane, and wrote a 3D plot and actual predicted-versus-refocused image report. |
| E06 | Mocked six distributed target visits acquired ordinary and controlled-arrival pairs, repeated upward and reverse stacks, and a numerical correction scored on three separate held-out sites. |
| E07, E08 | A four-objective mocked sequence executed exposure setting and delivery confirmation, recorded raw poses, acquired compensated fields and independent stacks, and produced registered neutral-patch RGB and residual figures. Turret changes were represented by fixture state changes. |
| E09, E10, E11, E13 | Archived Cross A generated original, registered and illumination-corrected mosaics. The held-out seam discrepancy went from 2.73% to 0.45% in this replay. Mocked output consumers generated nested views, independent sample-focus evidence, flake RGB curves and flake-versus-substrate contrast/CNR. Flake ROI selections were supplied by the test fixture. |
| E14 | The detector’s boundary coordinates support independent registration. An A→B→A observation/review test used separate mock mount IDs and verified the measured-return report. |

The complete offline suite finished with **199 tests and 35 subtests passing**. The PowerShell helper parsed and its documented commands resolved. `Start-Monday` and `Open-Monday` created and restored a test session using the actual Friday optics archive. Direct script loading on the preparation workstation was blocked by its PowerShell execution policy. The runbook’s session-local form was exercised successfully and changes no system settings. An initial matched-target integration run exposed a missing image-reader import. The import was fixed and the full path rechecked.

## Frozen decisions and physical checks

Upward grayscale LoG σ=1 remains the operational edge estimator. Across the same 33 archived validation crosses it gave 0.106 µm MAE with 12 fitted training edges. Blue direct 20–80% width at ±32 px with a local quadratic gave 0.149 µm MAE with ten edges across all four sides. Blue error-function at ±32 px gave 0.175 µm with eleven. Both blue recipes remain independent comparisons on Cross B. Keep the visually assessed manual plane as a fallback. Similar slopes across methods leave their absolute offsets to be judged on independent crosses and physical image pairs.

The E01 speed change under test shortens the camera guard by one publication wait while retaining its explicit exposure delay and post-guard discards. The microscope still needs to demonstrate whether it improves sustained throughput and preserves images on the matched fields. The time estimate for lunch uses the qualified mode, measured variability and the remaining storage. A slower qualified route can proceed if it fits.

All E01–E14 commands are present. Physical Cross B targets, real flakes, actual camera timing and safe turret/transit paths remain laboratory measurements. The numerical direction correction is evaluated as an offline candidate. Turret motion and inter-chip transfers remain supervised manual operations. Unattended work requires an exact-mode supervised pilot, physical clearance, facility approval and independent stopping provisions.
