# WSe₂ interior prediction with edge pixels removed

At 2.4 mm, the nominal planar Fresnel calculation misses archived WSe₂ interior means by 45–49 percentage points RMS. Reusing the prior narrowband-fitted oxide-thickness and additive-pedestal adjustments reduces the error to roughly 9–10 points. The resulting sign pattern is still incorrect. Hence a revised diffraction calculation cannot by itself solve the interior color discrepancy.

| 2.4 mm measurement | Nominal | 110 nm from prior spectra | 110 nm + fitted pedestal | Measured-spectrum transfer | Held-aperture terrace color |
| --- | ---: | ---: | ---: | ---: | ---: |
| 50× provisional 1L and 2L · six means | 49.05 | 11.62 | 10.01 | — | 0.92 |
| 20× verified 1L · three means | 44.76 | 10.19 | 8.62 | 2.53 | 0.53 |

Errors are RMS percentage points of contrast relative to oxide. The **50×** comparison uses a registered native average under the same camera conditions at the controlled iris settings. The primary 24 px mask excludes about 2.45 µm from each provisional terrace boundary. Increasing erosion from 12 to 36 px changes the provisional 1L RGB means by less than 0.5 pp each at 2.4 mm. The tested 2L masks retain sufficient pixels through 30 px. Switching from an oxide-only illumination surface to a nearby-oxide median changes the adjusted model's 50× RMS from 10.01 to 10.00 pp. At that aperture the provisional 2L red mean is −8.02 pp, while the adjusted calculation gives +11.22 pp.

The **20× verified monolayer** uses the published native-frame medians from the archived independent mask. Its RGB means are −7.80, +3.07 and +3.75 pp. The 110 nm and pedestal calculation gives −2.97, −10.62 and +0.27 pp. Integrating the eight qualified local-oxide-referenced narrowband measurements with archived RGB proxies gives −10.49, −0.38 and +3.41 pp. This uses linear interpolation within 440–620 nm and nominal oxide reflectance to weight the measured spectral contrasts. It tests transfer from a measured spectrum to a broadband image. The green discrepancy remains, and the proxy spectral weights and unmeasured passbands limit its interpretation. The narrowband measurements have no matched darks.

Every Fresnel variant uses the same archived product weights at a given objective and aperture, and no fit to these broadband means. The effective 50× pupil was selected on gold cross data. The 20× pupil is a prior. The thickness adjustment reached the prior 110 nm fit bound and is not local thickness metrology. The empirical plateau baseline omits the entire 2.4 mm aperture. It predicts the known region averages and transfers to the separately masked verified field retrospectively. Neither test establishes performance on a new chip or a new camera profile.

The map supplies the measured oxide background and existing masks. Within each material region the model predicts one contrast per channel. Spatial structure in the residual records film or background variation, noise, and mask uncertainty; the map makes no claim to predict those variations or the absolute camera DN.

[RGB comparisons](interior-comparison.png) · [Interior-only residual map](interior-map.png) · [All measured and predicted means, residuals and spatial spread](interior.csv)

Reproduce from the repository root with `python -m tools.lab.wse2_interior --history ../lab-data`.
