#   

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).
**DS-Fi3 quantitative color calibration**  
  
White balance and internal camera processing remain unresolved and may invalidate comparisons between flake images, objectives and acquisition sessions.  
  
Resolve this before establishing permanent flat-field profiles or acquiring the next large spectral datasets.  
  
**1. Inspect camera capabilities**  
  
Inspect the existing DSCam SDK, headers, documentation and camera-control implementation.  
  
Determine whether the following can be set and read back:  
  
* Red and blue white-balance controls.  
* One-push or continuous automatic white balance, where supported.  
* Scene mode.  
* Gamma or tone-response controls.  
* Sharpness.  
* Saturation.  
* Hue.  
* Offset.  
* Analog and digital gain.  
* Live Acceleration.  
* Available raw, Bayer, RGB and higher-bit-depth acquisition modes.  
  
Nikon’s DS-Fi3 documentation explicitly lists a Linear Scene Mode intended to preserve intensity linearity:  
  
https://www.nisoftware.net/NikonSaleApplication/Help/Docs-D/eng_d/Mod_Cameras.html  
  
Determine whether this mode is exposed through DSCam.dll.  
  
Do not assume RGB24 images are unprocessed sensor data. Do not spend excessive time searching for undocumented raw modes if the supported SDK does not expose them.  
  
**2. Prepare a stationary white-balance experiment**  
  
Use the known monolayer and surrounding terraces and bare SiO2 at 50×.  
  
Keep XY, Z and illumination fixed.  
  
Acquire approximately 16 stationary frames at each setting.  
  
Perform:  
  
* Red WB sweep with blue fixed.  
* Blue WB sweep with red fixed.  
* Five exposure levels with WB and gain fixed.  
* Comparison between the current, Neutral and Linear scene modes, where available.  
* Return to the original configuration to measure repeatability.  
  
Use five valid WB settings around the existing reference values, avoiding saturation and unsupported ranges.  
  
Record all actual camera-setting readbacks and original RGB frames.  
  
Allow camera settings to settle and discard transitional frames.  
  
**3. Analyze camera processing**  
  
For corresponding physical pixels and fixed layer/substrate masks, determine:  
  
* Whether changing red WB affects green and blue.  
* Whether changing blue WB affects red and green.  
* Whether channel response is multiplicative.  
* Whether additive offsets are present.  
* Whether exposure response becomes more linear in Linear Scene Mode.  
* Whether substrate-relative contrast remains invariant under WB changes.  
* Whether WB affects temporal noise and layer separability.  
  
Compare diagonal gain, affine RGB and nonlinear response models.  
  
Validate transformations using held-out regions and frames.  
  
Do not assume camera WB control values correspond directly to physical gains.  
  
**4. Establish a reproducible acquisition profile**  
  
Select settings based on measured linearity, usable dynamic range, temporal noise and layer distinguishability.  
  
Do not select settings merely because the image looks aesthetically neutral.  
  
Disable automatic adjustments during quantitative acquisition.  
  
Verify that settings remain unchanged after:  
  
* Objective switching.  
* Camera reopening.  
* Exposure changes.  
* Reinitialization of the acquisition software.  
  
Integrate the resulting profile with existing acquisition and metadata handling.  
  
**5. Spectral measurements**  
  
Keep white balance fixed when changing optical filters.  
  
Adjust exposure individually while avoiding clipping.  
  
Preserve all RGB channels.  
  
Only use compatible flat-field calibration profiles.  
  
**6. Deliverables**  
  
Prepare executable acquisition commands before microscope access.  
  
Provide plots of RGB response versus WB setting, exposure response, cross-channel coupling, contrast invariance and layer distinguishability.  
  
Recommend a specific experimentally justified camera configuration for future mosaics and wavelength-dependent flake measurements.  
  
Do not run new hardware tests without operator authorization. Do not construct another acquisition framework.  
