import argparse
import ctypes as C
import platform
from pathlib import Path
import threading
from PIL import Image


# Define the Other Definition code
CAM_VERSION_MAX = 16  
CAM_NAME_MAX = 32
CAM_ERRMSG_MAX = 256
# Define the success code
LX_OK = 0

CAM_TYPES = {
    0: "Unknown", 1:"DS-Ri2", 2:"DS-Ri2 simulator",
    3:"DS-Qi2", 4:"DS-Qi2 simulator",
    5:"DS-Fi2", 6:"DS-Fi2 simulator", 7: "Digital Sight 10",
    8: "Digital Sight 10 simulator"
}

class CAM_Device(C.Structure):
    _fields_ = [
        ("eCamDeviceType", C.c_uint),
        ("uiSerialNo", C.c_uint32),
        ("wszFwVersion", C.c_wchar * CAM_VERSION_MAX),
        ("wszFpgaVersion", C.c_wchar * CAM_VERSION_MAX),
        ("wszUsbDcVersion", C.c_wchar * CAM_VERSION_MAX),
        ("wszUsbVersion", C.c_wchar * CAM_VERSION_MAX),
        ("wszDriverVersion", C.c_wchar * CAM_VERSION_MAX),
        ("wszCameraName", C.c_wchar * CAM_NAME_MAX),
    ]

class cCAM_Image(C.Structure):
    _fields_ = [
        ("buffer", C.c_void_p)
        ("capacity", C.c_uint32)
        ("image_size", C.c_uint32)
        ("end_time", C.c_uint32)
        ("end_time64", C.c_uint64)
        ("frame_count", C.c_uint64)
        ("ref_count", C.c_uint32)
    ]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open", action="store_true", help="Also test opening/closing a camera handle")
    parser.add_argument("--index", type=int, default=0, help="Device index for --open (default 0)")
    args = parser.parse_args()

    dll_path = Path(__file__).resolve().with_name("DSCam.dll")
    print("Platform:", platform.platform())
    print("Expected DLL:", dll_path)

    print("python bits", C.sizeof(C.c_void_p)*8)
    sdk = C.CDLL(str(dll_path))
    print("Nikon SDK loaded succesfully")

    sdk.CAM_OpenDevices.argtypes = [C.POINTER(C.c_uint32), C.POINTER(C.POINTER(CAM_Device))]
    sdk.CAM_OpenDevices.restype = C.c_int32
    sdk.CAM_CloseDevices.restype = C.c_int32

    count = C.c_uint32()
    devices = C.POINTER(CAM_Device)()

    result = sdk.CAM_OpenDevices(C.byref(count), C.byref(devices))
    print("Results:", result)
    print("Cameras Found:", count.value)

    if result == 0:
        if 0 < count.value <= 32:
            print("Camera:", devices[0].wszCameraName)
            print("Camera Type:", devices[0].eCamDeviceType)
            print("hi")
        print("bze")

        if args.open:
            sdk.CAM_Open.argtypes = [
                C.c_uint32, C.POINTER(C.c_uint32),
                C.c_uint32, C.POINTER(C.c_wchar)
            ]
            sdk.CAM_Open.restype = C.c_uint32

            sdk.CAM_Close.argtypes = [C.c_uint32]
            sdk.CAM_Close.restype = C.c_uint32

            handle = C.c_uint32()
            error = C.create_unicode_buffer(256)

            rc = sdk.CAM_Open(0, C.byref(handle), 256, error)
            print("Cam_Open result:", rc)
            print("Message:", error.value)

            if rc == 0:
                print("Camera opened successfully!")

                sdk.CAM_Command.argtypes= [C.c_uint32, C.c_wchar_p, C.c_void_p]
                sdk.CAM_Command.restype= C.c_uint32

                info = (C.c_uint32 *3)()
                command = C.c_wchar_p("CAM_CMD_GET_FRAMESIZE")
                rc2 = sdk.CAM_Command(handle.value, command, C.byref(info))

                print("Frame size result", rc2)
                print("buffer size (bytes)", info[0])
                print("Frame interval", info[1])

                if rc2 == 0:
                    buffers = C.c_uint32(3)
                    start = sdk.CAM_Command(handle)



                received = threading.Event()

                CALLBACK = C.CFUNCTYPE


        sdk.CAM_CloseDevices()

if __name__ == "__main__":
    main()