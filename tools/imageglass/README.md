# FlakeFinder TIFF codec for ImageGlass 10 on Windows x64

The read-only codec uses LibTIFF with Zstandard and Deflate enabled. It opens the original TIFF and returns an 8-bit RGBA image to ImageGlass. On ImageGlass 10.0, enabling the codec gives it priority for both TIFF extensions. For formats outside this build, such as JPEG-compressed TIFF or full-size rasters over 512 MiB, turn off its TIFF decoder in ImageGlass. The multi-gigabyte OME-TIFF mosaics exceed this display limit.

Install the `.igplugin.zip` from **Settings → Plugins → Add**, then enable **FlakeFinder TIFF**. ImageGlass asks you to trust the native DLL.

The Windows build links static LibTIFF 4.7.2, Zstandard 1.5.7 and zlib 1.3.1. Use the [ImageGlass SDK C header](https://github.com/ImageGlass/SDK/blob/main/docs/ig_plugin_abi.h) and an x64 MinGW GCC. Build LibTIFF with Windows I/O, Zstandard and zlib enabled, and JPEG, WebP, LERC, LZMA and JBIG disabled. Link the three static libraries in TIFF, Zstandard, zlib order. Export only `ig_plugin_get_api`. Package the resulting `FlakeFinderTiff.dll`, `igplugin.json` and upstream license notices at the ZIP root.
