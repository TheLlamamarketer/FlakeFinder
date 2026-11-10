// -----------------------------------------------------------------------------
// DSCamImage.h
// -----------------------------------------------------------------------------

#pragma once

// -----------------------------------------------------------------------------
struct CAM_Image
{
	void*				pDataBuffer;		//	set in driver (include image info)
	lx_uint32			uiDataBufferSize;	//	set by application. SDK checks whether m_uiDataBufferSize is the same as CAM_FrameSize::uiFrameSize.
	lx_uint32			uiImageSize;		//	set in SDK (from driver)
	lx_uint32			uiEndTime;			//	set in SDK (from driver)
	lx_uint64			uiEndTime64;		//	set in SDK (SDK adjust drivers value)
	lx_uint64			uiFrameCount;		//	Application use (SDK is no care)
	lx_uint32			uiRefCount;			//	Application use (SDK is no care)

public:
	CAM_Image() { memset(this, NULL, sizeof(CAM_Image)); }
};


// Image Info ====================================================================

#pragma pack(push,1)

typedef struct
{
	//	0
	lx_ushort16	usFrameNo;					//	0x0000 -> 0xFFFF
	lx_ushort16	usTrggerOptionNo;			//	0=not trigger mode 1 -> 65535 (TrggerOption max)
	lx_ushort16	usMultiExposureTimeNo;		//	0=not multi exposure time 1 -> 15 (MultiExposureTime max)
	lx_uchar8	ucReserve006[2];			//	
	//	8
	lx_uint32	uiExposureTime;				//	100 -> 120000000 (usec)
	lx_uint32	uiFocusLevelR;				//	
	//	16
	lx_uint32	uiFocusLevelGr;				//	
	lx_uint32	uiFocusLevelGb;				//	
	lx_uint32	uiFocusLevelB;				//	
	lx_uchar8	ucReserve028[36];			//	
	//	64
	lx_uchar8	ucCameraType;				//	1=Ri2, 2=Qi2, 3=Fi3, 4=Digital Sight 10
	lx_uchar8	ucImageMode;				//	1 -> n
	lx_uchar8	ucImageColor;				//	1=RGB24, 2=YUV444, 3=Mono16, 4=RGB48, 5=Y16, 6=Raw16
	lx_uchar8	ucTriggerMode;				//	0=OFF, 1=Hard, 2=Soft
	lx_uint32	uiSerialNo;					//	
	//	72
	lx_uint32	uiFwVersion;				//	
	lx_uint32	uiFpgaVersion;				//	
	//	80
	lx_ushort16	usUsbDcVersion;				//	
	lx_uchar8	ucReserve082[2];			//	
	lx_ushort16	usImageWidth;				//	
	lx_ushort16	usImageHeight;				//	
	//	88
	lx_ushort16	usRoiLeft;					//	
	lx_ushort16	usRoiTop;					//	
	lx_uint32	uiFrameSize;				//	ImageSize + 1Line(include image info)
	//	96
	lx_uchar8	ucExposureMode;				//	0=AE, 1=OnePushAE, 2=Manual, 3=MultiExposureTime
	lx_char8	cExposureBias;				//	-6 -> 6
	lx_uchar8	ucTone;						//		(...not supported)
	lx_uchar8	ucScene;					//	Scene mode code (ColorCamera only)
	lx_uchar8	ucReserve100[4];			//	
	//	104
	lx_ushort16	usGain;						//	100 -> 6400
	lx_short16	sBrightness;				//	-50 -> 50
	lx_char8	cSharpness;					//	-3 -> 5 (ColorCamera only)
	lx_uchar8	ucCaptureMode;				//	0=OFF, 1=ON
	lx_uchar8	ucAeStay;					//	0=Running, 1=Stay or Manual, 2=Disable
	lx_uchar8	ucMeteringMode;				//	0=Average, 1=Peak
	//	112
	lx_ushort16	usMeteringAreaLeft;			//	
	lx_ushort16	usMeteringAreaTop;			//	
	lx_ushort16	usMeteringAreaWidth;		//	
	lx_ushort16	usMeteringAreaHeight;		//	
	//	120
	lx_short16	sHue;						//	-50 -> 50 (ColorCamera only)
	lx_short16	sSaturation;				//	-50 -> 50 (ColorCamera only)
	lx_ushort16	usWhiteBalanceRed;			//	0 -> 799 (ColorCamera only)
	lx_ushort16	usWhiteBalanceBlue;			//	0 -> 799 (ColorCamera only)
	//	128
	lx_ushort16	usDefect;					//		(...not supported)
	lx_ushort16	usWhiteBalanceGreen;		//	0 -> 799 (ColorCamera only)
	lx_uchar8	ucReserve132[4];			//	
	//	136
	lx_uchar8	ucReserve136[4];			//	
	//	(140)
	lx_char8	cWhiteBalance;				//	0=Manual, 2=Auto (Digital Sight 10 only)
	lx_uchar8	ucReserve140[1];			//	
	lx_ushort16	usAutoWhiteBalanceRed;		//		(...not supported)
	//	144
	lx_ushort16	usAutoWhiteBalanceGreen;	//		(...not supported)
	lx_ushort16	usAutoWhiteBalanceBlue;		//		(...not supported)
	lx_ushort16	usAutoWhiteBalanceX;		//		(...not supported)
	lx_ushort16	usAutoWhiteBalanceY;		//		(...not supported)
	//	152
	lx_char8	ucReserve152[1];			//	
	lx_char8	cIrcfAdaptor;				//	0=Manual, 1=Unstable, 2=Plane, 3=Ircf (Digital Sight 10 only)
	lx_ushort16	usDefect2;					//		(...not supported)
	lx_uchar8	ucReserve156[4];			//	
	//	160
	lx_uchar8	ucReserve160[96];			//	
} CAM_ImageInfo;

#pragma pack(pop)

#define CAM_IMG_INFO_SIZE	sizeof(CAM_ImageInfo)

struct CAM_ImageInfoEx
{
	union {
		lx_uchar8			ucInfo[CAM_IMG_INFO_SIZE];
		CAM_ImageInfo		stInfo;
	};

public:
	CAM_ImageInfoEx()				{ memset(this, NULL, sizeof(CAM_ImageInfoEx)); }
	void CopyInto(lx_uchar8* pInfo)	{ memcpy(ucInfo, pInfo, CAM_IMG_INFO_SIZE); }
	CAM_ImageInfo* GetInfo(CAM_Image& stImage)
	{
		CopyInto(&((lx_uchar8*)stImage.pDataBuffer)[stImage.uiImageSize]);
		return &stInfo;
	}
};
