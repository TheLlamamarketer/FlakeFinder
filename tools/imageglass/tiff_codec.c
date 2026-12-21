/* ImageGlass read-only TIFF codec. The TIFF parser and compression codecs come from LibTIFF. */
#include "ig_plugin_abi.h"
#include <tiffio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#define SLICE(s) {u##s, (int32_t)(sizeof(u##s) / sizeof(char16_t) - 1)}
#define MAX_RASTER_BYTES (512u * 1024u * 1024u)

static const IGStringRef extensions[] = {SLICE(".tif"), SLICE(".tiff")};
static const IGHostCoreApi *host_core;
static IGCodecCapability capability = {
    .StructSize = sizeof(IGCodecCapability),
    .CodecId = SLICE("flakefinder.tiff"),
    .CodecName = SLICE("FlakeFinder TIFF (Zstandard)"),
    .MetadataPriority = 300,
    .DecodePriority = 300,
    .SupportsMetadata = 1,
    .SupportsStaticRasterDecoding = 1,
    .DecodeExtensionCount = 2,
    .DecodeExtensions = extensions,
};

static IGStatus get_capability(IGCodecCapability **out) {
    if (!out) return IGStatus_InvalidArg;
    *out = &capability;
    return IGStatus_OK;
}

static int32_t can_handle_extension(IGStringRef extension) {
    if (!extension.Data) return 0;
    for (size_t i = 0; i < sizeof extensions / sizeof extensions[0]; ++i) {
        if (extension.Length == extensions[i].Length &&
            !_wcsnicmp((const wchar_t *)extension.Data, (const wchar_t *)extensions[i].Data,
                       (size_t)extension.Length)) return 1;
    }
    return 0;
}

static TIFF *open_tiff(IGStringRef path) {
    if (!path.Data || path.Length < 1 || path.Length > 32767) return NULL;
    wchar_t *filename = malloc(((size_t)path.Length + 1) * sizeof *filename);
    if (!filename) return NULL;
    memcpy(filename, path.Data, (size_t)path.Length * sizeof *filename);
    filename[path.Length] = L'\0';
    TIFFOpenOptions *options = TIFFOpenOptionsAlloc();
    TIFF *tiff = NULL;
    if (options) {
        TIFFOpenOptionsSetMaxSingleMemAlloc(options, MAX_RASTER_BYTES);
        TIFFOpenOptionsSetMaxCumulatedMemAlloc(options, MAX_RASTER_BYTES);
        tiff = TIFFOpenWExt(filename, "r", options);
        TIFFOpenOptionsFree(options);
    }
    free(filename);
    return tiff;
}

static int canceled(void *token) {
    return token && host_core->IsCancellationRequested && host_core->IsCancellationRequested(token);
}

static IGStatus load_metadata(IGStringRef path, IGImageInfo *out, void *token) {
    if (!out) return IGStatus_InvalidArg;
    *out = (IGImageInfo){0};
    if (canceled(token)) return IGStatus_Canceled;
    TIFF *tiff = open_tiff(path);
    if (!tiff) return IGStatus_IoError;
    uint32_t width = 0, height = 0;
    uint16_t extras = 0, *types = NULL;
    TIFFGetField(tiff, TIFFTAG_IMAGEWIDTH, &width);
    TIFFGetField(tiff, TIFFTAG_IMAGELENGTH, &height);
    TIFFGetField(tiff, TIFFTAG_EXTRASAMPLES, &extras, &types);
    if (width > INT32_MAX || height > INT32_MAX || !width || !height) {
        TIFFClose(tiff);
        return IGStatus_DecodeFailed;
    }
    out->Width = (int32_t)width;
    out->Height = (int32_t)height;
    out->PixelFormat = IGPixelFormat_Rgba8Unorm;
    out->HasAlpha = extras > 0;
    out->Orientation = ORIENTATION_TOPLEFT;
    out->ColorSpace = IGColorSpace_Srgb;
    out->FrameCount = (int32_t)TIFFNumberOfDirectories(tiff);
    out->FileSizeBytes = -1;
    TIFFClose(tiff);
    return IGStatus_OK;
}

static IGStatus decode(IGStringRef path, int32_t page, IGPixelBuffer *out, void *token) {
    if (!out || page < 0) return IGStatus_InvalidArg;
    *out = (IGPixelBuffer){0};
    if (canceled(token)) return IGStatus_Canceled;
    TIFF *tiff = open_tiff(path);
    if (!tiff) return IGStatus_IoError;
    uint32_t width = 0, height = 0;
    if (!TIFFSetDirectory(tiff, (tdir_t)page) ||
        !TIFFGetField(tiff, TIFFTAG_IMAGEWIDTH, &width) ||
        !TIFFGetField(tiff, TIFFTAG_IMAGELENGTH, &height) ||
        !width || !height || width > MAX_RASTER_BYTES / 4 ||
        height > MAX_RASTER_BYTES / 4 / width) {
        TIFFClose(tiff);
        return IGStatus_Unsupported;
    }
    size_t count = (size_t)width * height;
    uint32_t *raster = malloc(count * sizeof *raster);
    if (!raster) {
        TIFFClose(tiff);
        return IGStatus_OutOfMemory;
    }
    int decoded = TIFFReadRGBAImageOriented(tiff, width, height, raster, ORIENTATION_TOPLEFT, 1);
    TIFFClose(tiff);
    if (!decoded || canceled(token)) {
        free(raster);
        return decoded ? IGStatus_Canceled : IGStatus_DecodeFailed;
    }
    /* LibTIFF packs an RGBA word with red in its low byte, which is RGBA
       byte order in memory on the x64 Windows target. */
    *out = (IGPixelBuffer){.Data = (uint8_t *)raster, .Width = (int32_t)width,
        .Height = (int32_t)height, .Stride = (int32_t)(width * 4),
        .PixelFormat = IGPixelFormat_Rgba8Unorm};
    return IGStatus_OK;
}

static void free_pixels(IGPixelBuffer *buffer) {
    if (!buffer) return;
    free(buffer->Data);
    *buffer = (IGPixelBuffer){0};
}

static IGCodecApi codec = {
    .StructSize = sizeof(IGCodecApi), .GetCapability = get_capability,
    .CanHandleExtension = can_handle_extension, .LoadMetadata = load_metadata,
    .DecodeStaticRaster = decode, .FreePixelBuffer = free_pixels,
};

static IGStatus get_codec(int32_t index, IGCodecApi **out) {
    if (index != 0 || !out) return IGStatus_InvalidArg;
    *out = &codec;
    return IGStatus_OK;
}

static IGStatus self_test(void) {
    return TIFFIsCODECConfigured(COMPRESSION_ZSTD) ? IGStatus_OK : IGStatus_Internal;
}

static const IGPluginApi plugin = {
    .StructSize = sizeof(IGPluginApi), .AbiVersion = IG_PLUGIN_ABI_VERSION,
    .Info = {.PluginId = SLICE("Plugin_FlakeFinderTiff"), .Name = SLICE("FlakeFinder TIFF"),
             .Version = SLICE("1.0.0"), .AbiVersion = IG_PLUGIN_ABI_VERSION, .CodecCount = 1},
    .GetCodec = get_codec, .SelfTest = self_test,
};

__declspec(dllexport) const IGPluginApi *ig_plugin_get_api(int32_t version, const IGHostApi *host) {
    if (version / 1000000 != IG_PLUGIN_ABI_MAJOR || !host || !host->Core) return NULL;
    host_core = host->Core;
    return &plugin;
}
