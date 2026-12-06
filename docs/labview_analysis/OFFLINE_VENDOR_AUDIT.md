# Nikon and LabVIEW offline interface audit

This pass inspected the local archive, the Nikon help files inside it, the extracted LV-ECON-E operating manual, and the type information saved from BOLOTIN18 on 4 December. It examined exported symbols without loading vendor binaries. [Machine-readable evidence](../inventory/vendor-audit.json)

## Nikon packages and camera

- The NIS-Elements ZIP contains 4,548 entries. All three CHM files were extracted locally. The relevant topics include `CAM_DSFi3.html`, `Dev_LV.html`, `FR_AutoCapture.html` and `FR_Stg_SetLightPathPosition.html`.
- The DS-Fi3 camera topic describes scene presets and Linear mode, WB, exposure metering and gain. It also distinguishes NIS Live Acceleration from Capture. The former can shorten exposure and compensate in software; numerical measurements need the actual delivered exposure and settings.
- Both copies of `DSCam.dll` are x64, have the same SHA-256 and export the same 13 functions. The NIS DS-Fi3 grabber is also x64 and exposes 29 named symbols, including its C++ grabber interface. That evidence supports continuing to use the standalone DSCam interface for acquisition.
- The x64 `NikonLV.dll` exports the standard COM server entry points. The microscope automation properties come from COM type information, including Friday's recorded installed interface, rather than similarly named native DLL exports.

## Brightfield, darkfield, and interlock

| Source | Finding | Consequence |
|---|---|---|
| Installed `IPresets` type information | `ObservationMode` has property get/put at DISPID 202. `ApplyPresets` is a distinct method. The type library names BrightField=1 and DarkField=2. | Read the preset property and record accessory state. A setter and an apply method need separate qualification. |
| Installed accessory types | The cassette has its own mounted status and position. Epi lamp voltage, aperture, shutter state, and Z are separately readable when their accessories are installed. | Compare independent fields before drawing conclusions about the actual optical configuration. The same DISPID on different interfaces has separate meaning. |
| Preserved `ECON.xml` | All seven paired BF/DF `VALUE` records are identical after omitting the observation name. The cassette field is 0 for both. | The archived preset XML gives no BF-to-DF position mapping. |
| LV-ECON-E manual, interlock section | Changing microscopy method with interlock can change lamp, aperture, focus height and DIC. The specification distinguishes the BF aperture range from the full-open DF aperture. | Treat a mode change as capable of moving Z. Record initial height and clearance before any approved test. |
| NIS macro function reference | `Stg_SetLightPathPosition` selects a port. | A light-path port setting has no demonstrated BF/DF mapping here. |

## LabVIEW

The index cross-checked all **41 VIs and one control binary** against available binary and compressed-string evidence. It found **63 distinct source-to-reference-name pairs**. The XYR v05 program names the nested Nikon Main v5 and the joystick main. The separately preserved root Nikon Main v5-3 names the initial setup and shared-state VIs. Both refer to QuickPosAB-G, for which two differently located copies exist. The readable macro files link legacy capture and camera averaging to NIS-Elements. No LabVIEW project source or editable block-diagram export was present in the archive. Embedded references establish names and candidate dependencies. Actual wiring, call order and conditional branches remain unknown.

The repeatable audit uses `python -m tools.vendor_audit NIS_ARCHIVE.zip OUTPUT_DIR` with local GNU objdump. It writes the extended symbol and component index and extracts the packaged CHM files for offline reading. [Earlier LabVIEW reference and limitations](COMMUNICATION_REFERENCE.md)

## Translate the references into dataset fields

The DS-Fi3 branch of `DSCamFeature.h` distinguishes 2880 × 2048 full-frame mode, 1440 × 1024 ROI, and 1440 × 1024 half-average. The equal output dimensions of the latter two cannot distinguish their sampling. Modes four and five are explicitly debug entries. The SDK's `Raw16` enumeration is shared across models and does not establish a public raw mode on the DS-Fi3. The acquisition catalogue uses the recorded mode code and original SDK header, including scene, trigger, metering, capture mode, RGB white balance and ROI origin.

The Tango native manual sections 6.1, 10.2, 11.1 and 14.12 describe the read-only forms used by `tango-status`. The survey checks controller identity, uses CR-terminated replies, and preserves the axis state response and numeric unit codes. The manual assigns degree units to dim 3. Dim 2 is a linear controller unit, with speed settings generally expressed in motor revolutions per second. Dim 9 has millimetre speed settings. The historical rotary installation used native dim 2. That controller code alone provides no angular conversion for its fitted actuator. The new catalogue therefore preserves the recorded numbers and unit code for future reconstruction. [Tango manual text](manual_text/19_TANGO_Instruction_Set_141020.txt)
