# BOLOTIN18 qualification sequence

The [7 December offline review](lab/reports/2026-12-07_OFFLINE_REVIEW.md) records how this sequence ran. Each step uses a new output directory. Record the mounting, optics, camera settings, controller identity, clearance and candidate limits before motion. Use the same acquisition launcher throughout.

| Step | Run and review | Acceptance evidence |
|---|---|---|
| Stationary Linear | `ff.cmd capture`, then an attended `capture --frames 12` burst with a pause and reconnect | Native TIFF and frame metadata agree. Linear is code 80. The observer displays matching settings and timestamps. Verify clean release after completion. A resumed burst records a new segment. The first run from another configured scene also exercises the SDK preset write. |
| Fixed patterned-chip stack | `stack` at a freshly recorded `point` within the reviewed local envelope. Use two frames per height. The stack selects its acquisition timing from the verified camera profile and motion. | Both directions bracket the same feature. The default paired stack saves the pixel average and records both source frame IDs. Check initial and returned Z, controller readbacks, and stable camera and XY profiles. |
| Bounded adaptive stack | On that same known feature, deliberately choose an initial window that reaches the boundary while the reviewed envelope covers the known peak. Run with `--adaptive`. | One bounded recovery at most, accepted brackets only if the images support them, and original and follow-up journals retained. An exhausted bound or contradictory curve stops the attempt. |
| BF/DF readback | Compare `optics-status` under independently confirmed stable BF and DF. Keep objective clearance and interlocks in effect. Where practical, obtain stationary images with matched pose, exposure, gain and WB. | Record the declared preset separately from the independently observed light path. Check Z readback before and after the supervised transition. Store unmatched profiles as separate observations. |
| Surface initialization pilot | Use an existing overview with `chip-init-plan`, confirm the perimeter geometry, then acquire assessed edge and independent interior stacks. Run `surface MOUNT --evidence-dir ROOT --max-holdout-error-um VALUE`. Repeat the qualification on ordinary oxide after the patterned chip. | Prespecified in-hull holdout tolerance, spatially distributed perimeter inliers, bounded conditional uncertainty, recorded rejected and replacement sites. Compare the edge feature with the upper surface before using the model. A provisional edge-only estimate remains in review. |
| Surface-guided raster and 20x to 50x revisit | Use `raster-plan` and `route-plan` with reviewed mounting-specific evidence, verified cross-objective calibration and an approved route. Run a small attended pilot first. | Compare predicted and refocused heights with held-out targets, check physically reacquired landing and report overlap registration. Record the full timing and profile. |

Stop on unexpected movement, stale or absent position feedback, a profile mismatch, or loss of exclusive ownership. A pause in a motion workflow still requires a new start with fresh preflight. Runtime-mediated manual intervention and automatic BF/DF actuation remain separate qualification work. [Hardware evidence](hardware_capabilities.md) ? [Operating procedure](operation.md)


## Aperture and illumination readback

Run `optics-status` in the same session before and after each operator change. Save the before, changed and returned run directories. The observer's **Review saved files** opens each `optics.json`. Compare the saved surveys on either workstation with this command.

```powershell
.\ff.cmd optics-compare BEFORE AFTER --restored RETURNED
```

- **Epi aperture.** In confirmed brightfield, check that `EpiApertureStop.IsMounted` reads true and that `Value`, `ApertureStop`, their reported unit and limits are available. At a cleared stationary pose, use the microscope's A.S. control for one small change and return to the original setting. Compare aperture readbacks, lamp, objective and Z. Record the observed pupil or image change at fixed camera settings.
- **Darkfield.** Record a fresh BF baseline. With clearance verified and the focus interlock in effect, use the established attended microscope control to select DF. Verify the optical state independently, then take another survey. Return to BF under the approved procedure if the instrument state and clearance still permit it. Compare `Presets.ObservationMode`, aperture, cassette, lamp, shutter, objective and Z. A preset code can change while the reported hardware stays unchanged. Stop the sequence if Z or the objective changes unexpectedly.
- **Other accessories.** A mounted lamp, ND filter, cassette, shutter or DIC prism can report state through the existing survey. Record unavailable and unchanged fields. Qualify an accessory individually before enabling software writes.

The Nikon type information declares a writable `IEpiApertureStop.ApertureStop` and a writable `IPresets.ObservationMode`. It also declares `ApplyPresets` as a separate method. These checks qualify the physical hardware and report effects of the operator change. Use `ff.cmd aperture MM` for the attended 50x brightfield aperture control. It verifies the current pose, Nikon limits, and the final aperture reading. The detached attended BF/DF sequence passed on 7 December with the compatible 100x BD objective. Keep new routes inside individually approved clearance. [Nikon and LabVIEW evidence](labview_analysis/OFFLINE_VENDOR_AUDIT.md)
