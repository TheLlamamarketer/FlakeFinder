# Nikon camera diagnostic and capture

`probing.py` is a small Windows test for the Nikon DSCam SDK. It uses the
64-bit `DSCam.dll` in this folder and requires 64-bit Python plus the Nikon
camera driver on the microscope PC. The SDK declarations and original C++
example are in `../KsCamExample/`. It does not move the microscope or stage,
and it does not change camera settings.

From the repository root:

```powershell
python Nikon_test/probing.py
python Nikon_test/probing.py --open --index 0
python Nikon_test/probing.py --capture results/nikon/frame1 --index 0 --timeout 15
```

The first command lists cameras, including simulator devices. The second opens
and closes the selected camera. The third starts live frame transfer and saves
one frame. It writes:

- `frame1.bin`: original pixel bytes followed by the SDK's 256-byte image
  information block.
- `frame1.json`: dimensions, pixel format, exposure, gain, frame number and
  transfer information.
- `frame1.png`: when Pillow is installed and the returned format is RGB24,
  Mono16 or Y16 with tightly packed pixels.

Install Pillow with `python -m pip install Pillow` if a PNG is wanted. The
binary and JSON files are saved without it. RGB48, YUV444 and Raw16 currently
remain in the original binary form because their display conversion needs
validation against actual camera frames. A missing image event may mean the
camera is in trigger mode, another program owns it, or the camera/driver is
not transferring frames. The script reports SDK return codes and transfer
errors to help distinguish these cases.

The camera and driver must be tested on the microscope PC. Start with device
listing, then open/close, then capture. Keep the console output and the
`.json` file if capture fails or the PNG does not match Nikon's software.
