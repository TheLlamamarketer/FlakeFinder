# December 11 experiment guide

Run the [command file](2026-12-11_COMMANDS.txt) from the repository root, one command at a time. Use the manual viewer to position the specimen and check the objective, mode and camera settings. Close the manual viewer to release the instrument before acquisition. The acquisition observer displays sampled frames and readbacks and provides pause and stop controls. A red or stopped condition retains its evidence. Review the observed pose and recorded recovery command before proceeding.

Start with `doctor` and check that the configured data directory is on the microscope acquisition drive and has enough free space. Retain the original TIFFs. The full scientific export includes all individual diffraction ROIs, so its size depends on the completed conditions and image entropy.

## Initialize each mounting

For normal scanning, use the [manually taught surface](../operation.md#boundaries-and-focus). The archived campaign commands select the automatic edge benchmark explicitly. The automatic procedure below describes that benchmark.

Start at 5× brightfield over an even area of the chip interior. Enter a 5× travel rectangle that includes the chip and its surroundings, both Z travel intervals and the measured 5× to 50× Nikon switch displacement. The runner finds the four chip edges from the overview images. XY moves take place at 5× and the 50× visits stay at fixed XY. The runner saves the generated outline and continues within the recorded travel, skipping perimeter candidates outside it. Each side tries separated supported candidates and alternatives. If a side has no available candidate, inspect the saved outline and skipped coordinates. Resume with `--review-xy` to update the perimeter travel rectangle. The mounting record stores the raw overview, rejected sites, robust fit, inlier coverage and timing.

Use the same physical mounting and rotation until the chip is finished. A new physical mounting needs a fresh initialization with `--remount` if its name was used already. Perimeter visits try the nine-height bracket first and keep the original paired bracket for optical recovery. A side with no plane inliers is revisited at supported unused targets before initialization can complete. At a separate 50× brightfield interior field, run `surface-verify`. A strictly in-hull focus measurement within 0.50 µm of the frozen edge plane qualifies it for mosaic and dither scans. The verification records the error without updating the plane. Other science conditions still measure their own focus and recheck position, objective, mode and travel limits.

If initialization stops, return to a cleared 5× pose on the same mounting, inspect the saved attempt, and repeat the same command. It resumes the saved overview and accepted perimeter sites. Use `--remount` only after a physical mounting change or when intentionally restarting an invalid initialization. Objective transfer asks you to change the objective with the interlocked microscope controls and center the same identifiable feature. The software measures the focus and XY displacement and records the return to 50×. It only promotes an offset for automatic reuse when repeated visits agree.

## Protect the time on both chips

Complete the interior checks and the matched spectral cross comparisons, then retain time for the annotated WSe₂ reference, its independent monolayer check and the primary broadband and 560 nm boundary stacks. Run the longer aperture ladders on the other objectives and the optional wide and darkfield stacks when time permits. The wide run needs a separately checked Z interval, entered once for the site or supplied with `--verified-z-range`. Historical ±10 µm autofocus images already show rejection at the extremes. Those isolated images do not constitute a matched, nonuniform broadband stack at both requested apertures.

At the qualified 50× brightfield setting, the software controls the iris. At 20× and 100×, move the iris using the Nikon controls when prompted. The runner verifies the measured aperture and unchanged pose. Set conservative exposure in the manual viewer before broad aperture changes. The runner verifies delivered scene 80 and exposure and records individual frame settings and clipping. Aperture sequence limits come from the mounted iris readback and are saved with the manifest. The darkfield preset uses the qualified 100× BD path. Verify that the physical filter matches the nominal wavelength in the prompt. Attach measured response curves to export with the existing spectral-response option if available.

For mosaics and the flat-field dither, use the measured pixel-to-stage matrix for the selected objective and camera format. The observer requests the four coefficients if the route has no saved geometry. The observer shows the route's XY extent. Check clearance for the entire route at that objective, including between tiles, and enter the checked Z range to start. The runner keeps native tile frames and creates a registered preview. Use the original tiles for quantitative analysis. Flat-field review stores a separate candidate and leaves existing profiles intact. The monolayer-2 label identifies a candidate pending independent confirmation.

If a back-focal-plane accessory is present and documented for this configuration, use its normal manual observation path. Record the objective, aperture and observed image plane at each setting, including the measured maximum. The campaign has no automatic pupil-accessory writes.

## Closeout

`research-storage-benchmark` samples completed native TIFFs and measures verified lossless PNG, Deflate TIFF and NPZ. It preserves original files. The benchmark measures sequential encoding and decoding on the current machine. It does not measure asynchronous acquisition backlog.

`research-export --campaign 2026-12-11 --full-rois` reads completed products and retains failed attempt metadata. Verify the registration and material labels in the analysis output. Repeat the export after later experiments if needed. The physical estimator remains an offline comparison and is excluded from automatic Z corrections.
