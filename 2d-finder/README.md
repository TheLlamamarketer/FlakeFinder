# 2D Finder

Train classifiers to detect 2D materials and scan samples using a Nikon
microscope and Tango motorized stage.

| Folder | Entry point | Purpose |
| --- | --- | --- |
| `Analize_Sample/` | `main.py` | Train a classifier and detect flakes in saved images. |
| `Sample_Autoscanning_Tool/` | `Main.py` | Scan a sample and save microscopy images. |
| `Sample_SimultaneousScan+Detection/` | `main.py` | Train a classifier and detect flakes while scanning. |
| `shared/` | Detection and scanning modules | Common implementation used by all workflows. |
| `shared/hardware/` | Hardware modules | Shared Nikon and Tango implementations. |
| `Dataset/` | Training and test images | Example datasets for PDMS and SiO2 substrates. |

## Running

Install the image-processing dependencies with
`python -m pip install -r requirements-analysis.txt`.

Edit the settings at the top of the chosen entry point, then run it with Python.
For example, from this folder:

```powershell
python Analize_Sample/main.py
```

Paths are relative to each script. Analysis needs training JPGs, matching PNG
masks, and test JPGs. Supported classifiers are XGBoost (`XGB`), CatBoost (`CAT`),
and AdaBoost (`ADA`). Predictions can be displayed and saved by the analysis
entry point.

Scanning additionally requires `keyboard`, `pyserial`, `pywin32`, the Nikon COM
software, and connected hardware. Configure the initial position, focus,
objective, and aperture in the entry point. Set the stage port in
`shared/hardware/TangoStage.py` and the screenshot region in the scanning module.
The workflow prompts for keyboard input to record sample boundaries and focus.
Automatic scanning saves to `scan_output/` by default.

## Code layout

`shared/detection.py` implements image features, training, and detection.
`shared/scanning.py` implements sample measurements, focus fitting, and both
scanning modes. Hardware drivers live in `shared/hardware/`. The entry points
import these modules directly; each implementation exists in one place.
Keep the project folders together. Run notebooks from their workflow folder.

The original notebooks remain available. Detection accuracy depends on training
data and calibration; the supplied SiO2 examples showed substantial missed
positives during offline checks.
