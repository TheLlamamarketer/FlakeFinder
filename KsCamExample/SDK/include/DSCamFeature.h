// -----------------------------------------------------------------------------
// DSCamFeature.h
// -----------------------------------------------------------------------------

#pragma once

#ifndef max
#define max(a,b)            (((a) > (b)) ? (a) : (b))
#endif

#ifndef min
#define min(a,b)            (((a) < (b)) ? (a) : (b))
#endif

#define CAM_FEA_CAPACITY				64
#define CAM_FEA_VARIANT_MAX				256
#define CAM_FEA_COMMENT_MAX				64
#define CAM_FEA_DESC_LIST_MAX			256
#define CAM_FEA_MULTIEXPOSURETIME_MAX	15
#define CAM_FEA_FRAME_SIZE_MAX			143460000	//	((6000 * 6) * (3984 + 1))


enum ECamFormatMode
{
	ecfmUnknown					= 0,
	ecfmMax						= 15,

	//	Ri2/Qi2
	ecfm4908x3264				= 1,		//	Full-16M
	ecfm2454x1632				= 2,		//		ROI
	ecfm1636x1088				= 3,		//		1/3 Average
	ecfm818x544					= 4,		//		1/3 Average and ROI
	ecfm1608x1608				= 5,		//	Full
	ecfm804x804					= 6,		//		ROI
	ecfm536x536					= 7,		//		1/3 Average
	ecfm22p2136x2136			= 8,		//	ROI-22phi of Full-16M
	ecfm22p712x712				= 9,		//			  of Full-16M 1/3 Average
	ecfm25p2424x2424			= 10,		//	ROI-25phi of Full-16M
	ecfm25p808x808				= 11,		//			  of Full-16M 1/3 Average
	ecfm17p1608x1608			= 12,		//	ROI-17phi of Full-16M
	ecfm17p536x536				= 13,		//			  of Full-16M 1/3 Average
	//	Fi3
	ecfmH2880x2048				= 1,		//	Full
	ecfmH1440x1024Roi			= 2,		//		ROI
	ecfmH1440x1024				= 3,		//		1/2 Average
	ecfmH3096x2088				= 4,		//	Raw-Full			-> Application can't use.(for Debug)
	ecfmH1548x1044				= 5,		//		1/2 Average		-> Application can't use.(for Debug)
	//	Digital Sight 10
	ecfmA6000x3984				= 1,		//	Full
	ecfmA3000x1992				= 2,		//		2x2 Average
	ecfmA2000x1328				= 3,		//		3x3 Average
	ecfmA6104x4086				= 4,		//	Raw-Full			-> Application can't use.(for Debug)
	ecfmA6104x2040				= 5,		//		1x2 Average		-> Application can't use.(for Debug)
	ecfmA3052x2040				= 6,		//		2x2 Average		-> Application can't use.(for Debug)
	ecfmA2040x1360				= 7,		//		3x3 Average		-> Application can't use.(for Debug)
};

enum ECamFormatColor
{
	ecfcUnknown					= 0,
	ecfcMax						= 6,

	ecfcRgb24					= 1,
	ecfcYuv444					= 2,
	ecfcMono16					= 3,
	ecfcRgb48					= 4,
	ecfcY16						= 5,
	ecfcRaw16					= 6,
};

enum ECamFeatureId
{
	eUnknown				= 0,

	//	Normal features
	eExposureMode			= 1,
	eExposureBias			= 2,
	eExposureTime			= 3,
	eGain					= 4,
	eMeteringMode			= 5,
	eMeteringArea			= 6,
	eExposureTimeLimit		= 7,
	eGainLimit				= 8,
	eCaptureMode			= 9,

	eBrightness				= 13,
	eSharpness				= 14,
	eHue					= 15,
	eSaturation				= 16,
	eTone					= 17,	//	Application can't use.(for Debug)
	eWhiteBalanceRed		= 18,
	eWhiteBalanceBlue		= 19,
	eWhiteBalanceGreen		= 20,	//	Application can't use.(for Debug)

	eWhiteBalance			= 25,	//	Used by Digital Sight 10 only.(Ri2/Qi2/Fi3 are used by Command)
	ePresets				= 26,
	eMeteringAim			= 27,	//	Application can't use.(Used by Command)

	eTriggerOption			= 33,
	eOnePushSoftTrigger		= 34,	//	Application can't use.(Used by Command)
	eMultiExposureTime		= 35,
	eSignalExposureEnd		= 36,
	eSignalTriggerReady		= 37,
	eSignalDeviceCapture	= 38,
	eExposureOutput			= 39,	//	TTL
	eOnePushTriggerCancel	= 40,	//	Application can't use.(Used by Command)
	eCisPower				= 41,	//	Application can't use.(Used by Command)
	eIrcfAdaptor			= 42,

	eDefectBlackShading		= 48,	//	Application can't use.(for Debug)
	eDefectPixel			= 49,	//	Application can't use.(for Debug)
	eDefectClump			= 50,	//	Application can't use.(for Debug)
	eDefectFillGamma		= 51,	//	Application can't use.(for Debug)
	eDefectGain				= 52,	//	Application can't use.(for Debug)
	eDefectShading			= 53,	//	Application can't use.(for Debug)
	eDefectMaxMin			= 54,	//	Application can't use.(for Debug)
	eDefectEdge				= 55,	//	Application can't use.(for Debug)
	eDefectVertGainFpn		= 56,	//	Application can't use.(for Debug)
	eDefectImitation		= 57,	//	Application can't use.(for Debug)
	eDefectUserGamma		= 58,	//	Application can't use.(for Debug)
	eDefectAxis				= 59,	//	Application can't use.(for Debug)
	eDefectRgb				= 60,	//	Application can't use.(for Debug)

	eVersion				= 61,	//	Application can't use.(for Debug)
	eStandbyMode			= 62,	//	Application can't use.(for Debug)
	eTemperature			= 63,	//	Application can't use.(Used by Command)

	eDefectJaggy			= 73,	//	Application can't use.(for Debug)
	eDefectFillGammaRev		= 74,	//	Application can't use.(for Debug)
	eDefect3x3				= 75,	//	Application can't use.(for Debug)
	eDefectRgbToYCbCr		= 76,	//	Application can't use.(for Debug)
	eDefectYCbCrToRGB		= 77,	//	Application can't use.(for Debug)
	eDefectColorToMono		= 78,	//	Application can't use.(for Debug)

	//	Additional features
	eFormat					= 80,
	eRoiPosition			= 81,
	eTriggerMode			= 82,
	eRoiSize				= 83,

	eFeatureIdMax,
};

typedef struct
{
	lx_uint32		uiFeatureId;
	lx_wchar		wszName[CAM_FEA_COMMENT_MAX];
} CAM_FeatureNameRef;

const CAM_FeatureNameRef stFeatureNameRef[] =
{
	{	eExposureMode,			L"ExposureMode"			},
	{	eExposureBias,			L"ExposureBias"			},
	{	eExposureTime,			L"ExposureTime"			},
	{	eGain,					L"Gain"					},
	{	eMeteringMode,			L"MeteringMode"			},
	{	eMeteringArea,			L"MeteringArea"			},
	{	eExposureTimeLimit,		L"ExposureTimeLimit"	},
	{	eGainLimit,				L"GainLimit"			},
	{	eCaptureMode,			L"CaptureMode"			},

	{	eBrightness,			L"Brightness"			},
	{	eSharpness,				L"Sharpness"			},
	{	eHue,					L"Hue"					},
	{	eSaturation,			L"Saturation"			},
	{	eTone,					L"Tone"					},
	{	eWhiteBalanceRed,		L"WhiteBalanceRed"		},
	{	eWhiteBalanceBlue,		L"WhiteBalanceBlue"		},
	{	eWhiteBalanceGreen,		L"WhiteBalanceGreen"	},

	{	eWhiteBalance,			L"WhiteBalance"			},
	{	ePresets,				L"Presets"				},
	{	eMeteringAim,			L"MeteringAim"			},

	{	eTriggerOption,			L"TriggerOption"		},
	{	eOnePushSoftTrigger,	L"OnePushSoftTrigger"	},
	{	eMultiExposureTime,		L"MultiExposureTime"	},
	{	eSignalExposureEnd,		L"SignalExposureEnd"	},
	{	eSignalTriggerReady,	L"SignalTriggerReady"	},
	{	eSignalDeviceCapture,	L"SignalDeviceCapture"	},
	{	eExposureOutput,		L"ExposureOutput"		},
	{	eOnePushTriggerCancel,	L"OnePushTriggerCancel"	},
	{	eCisPower,				L"CisPower"				},
	{	eIrcfAdaptor,			L"IrcfAdaptor"			},

	{	eDefectBlackShading,	L"DefectBlackShading"	},
	{	eDefectPixel,			L"DefectPixel"			},
	{	eDefectClump,			L"DefectClump"			},
	{	eDefectFillGamma,		L"DefectFillGamma"		},
	{	eDefectGain,			L"DefectGain"			},
	{	eDefectShading,			L"DefectShading"		},
	{	eDefectMaxMin,			L"DefectMaxMin"			},
	{	eDefectEdge,			L"DefectEdge"			},
	{	eDefectVertGainFpn,		L"DefectVertGainFpn"	},
	{	eDefectImitation,		L"DefectImitation"		},
	{	eDefectUserGamma,		L"DefectUserGamma"		},
	{	eDefectAxis,			L"DefectAxis"			},
	{	eDefectRgb,				L"DefectRgb"			},

	{	eVersion,				L"Version"				},
	{	eStandbyMode,			L"StandbyMode"			},
	{	eTemperature,			L"Temperature"			},

	{	eDefectJaggy,			L"DefectJaggy"			},
	{	eDefectFillGammaRev,	L"DefectFillGammaRev"	},
	{	eDefect3x3,				L"Defect3x3"			},
	{	eDefectRgbToYCbCr,		L"DefectRgbToYCbCr"		},
	{	eDefectYCbCrToRGB,		L"DefectYCbCrToRGB"		},
	{	eDefectColorToMono,		L"DefectColorToMono"	},

	{	eFormat,				L"Format"				},
	{	eRoiPosition,			L"RoiPosition"			},
	{	eTriggerMode,			L"TriggerMode"			},
	{	eRoiSize,				L"RoiSize"				},

	{	eUnknown,				L"Unknown"				}
};

enum ECamExposureMode
{
	ecemContinuousAE			= 0,
	ecemOnePushAE				= 1,	//	Exclude from select list.  Application run OnePushAE by command[CAM_CMD_ONEPUSH_AE].
	ecemManual					= 2,
	ecemMultiExposureTime		= 3,
};

enum ECamMeteringMode
{
	ecmmAverage					= 0,
	ecmmPeak					= 1,
};

enum ECamTone
{
	ectUnknown					= 0,
	ectWideDinamicRange			= 1,
	ectContrastWeak				= 2,
	ectContrastNomal			= 3,
	ectContrastStrong			= 4,
	ectLinear					= 5,
	ectMetalOrganization		= 6,
	ectContrastEmphasis			= 7,
};

enum ECamWhiteBalance
{
	ecwbManual					= 0,
	ecwbOnePush					= 1,
	ecwbAuto					= 2,
};

enum ECamPresetsId
{
	ecpiDefault					= 0,
	ecpiIndustry_WaferIc		= 16,
	ecpiIndustry_Metal			= 17,
	ecpiIndustry_CircuitBoard	= 18,
	ecpiIndustry_Fpd			= 19,
	ecpiBio_BrightField			= 32,
	ecpiBio_He					= 33,
	ecpiBio_Ela					= 34,
	ecpiBioLed_BrightField		= 48,
	ecpiBioHighLed_BrightField	= 49,
	ecpiBioHighLed_He			= 50,
	ecpiBioHighLed_Ela			= 51,
	ecpiOther_Asbestos			= 64,
	ecpiOther_Linear			= 80,
};

enum ECamSignalOutput
{
	ecsoOff						= 0,
	ecsoOutput					= 1,
	ecsoLast					= 2,
};

enum ECamIrcfAdaptor
{
	eciaManual					= 0,
	eciaUnstable				= 1,
	eciaPlane					= 2,
	eciaIrcf					= 3,
};

enum ECamTriggerMode
{
	ectmOff						= 0,
	ectmHard					= 1,
	ectmSoft					= 2,
	ectmBoth					= 3,		//	Application can't use.
	ectmTriggerMax				= 3,
};


// ---- Vector_CAM_FeatureValue -----------------------------------------------------------------------------

enum ECamVariantRunType
{
	evrt_unknown = 0,
	evrt_int32,
	evrt_uint32,
	evrt_int64,
	evrt_uint64,
	evrt_double,
	evrt_bool,
	evrt_voidptr,
	evrt_wstr,
	evrt_Area,
	evrt_Position,
	evrt_TriggerOption,
	evrt_MultiExposureTime,
	evrt_Format,
	evrt_Size,
};

struct CAM_Area
{
	lx_uint32	uiLeft;
	lx_uint32	uiTop;
	lx_uint32	uiWidth;		//	4x step
	lx_uint32	uiHeight;

public:
	bool operator == (CAM_Area& var)
	{
		return (uiLeft == var.uiLeft &&
				uiTop == var.uiTop &&
				uiWidth == var.uiWidth &&
				uiHeight == var.uiHeight);
	}
	bool operator != (CAM_Area& var)
	{
		return (uiLeft != var.uiLeft ||
				uiTop != var.uiTop ||
				uiWidth != var.uiWidth ||
				uiHeight != var.uiHeight);
	}
};

struct CAM_Position
{
	lx_uint32	uiX;
	lx_uint32	uiY;

public:
	bool operator == (CAM_Position& var)
	{
		return (uiX == var.uiX &&
				uiY == var.uiY);
	}
	bool operator != (CAM_Position& var)
	{
		return (uiX != var.uiX ||
				uiY != var.uiY);
	}
};

struct CAM_Size
{
	lx_uint32	uiWidth;
	lx_uint32	uiHeight;

public:
	bool operator == (CAM_Size& var)
	{
		return (uiWidth == var.uiWidth &&
				uiHeight == var.uiHeight);
	}
	bool operator != (CAM_Size& var)
	{
		return (uiWidth != var.uiWidth ||
				uiHeight != var.uiHeight);
	}
};

struct CAM_TriggerOption
{
	lx_uint32	uiFrameCount;
	lx_int32	iDelayTime;		//	(usec)

public:
	bool operator == (CAM_TriggerOption& var)
	{
		return (uiFrameCount == var.uiFrameCount && iDelayTime == var.iDelayTime);
	}
	bool operator != (CAM_TriggerOption& var)
	{
		return (uiFrameCount != var.uiFrameCount || iDelayTime != var.iDelayTime);
	}
};

struct CAM_MultiExposureTime
{
	lx_uint32	uiNum;
	lx_uint32	uiExposureTime[CAM_FEA_MULTIEXPOSURETIME_MAX];

public:
	bool operator == (CAM_MultiExposureTime& var)
	{
		if (uiNum != var.uiNum)
			return false;
		lx_uint32 i;
		for (i = 0; i < uiNum; i++)
			if (uiExposureTime[i] != var.uiExposureTime[i])
				return false;
		return true;
	}
	bool operator != (CAM_MultiExposureTime& var)
	{
		if (uiNum != var.uiNum)
			return true;
		lx_uint32 i;
		for (i = 0; i < uiNum; i++)
			if (uiExposureTime[i] != var.uiExposureTime[i])
				return true;
		return false;
	}
};

struct CAM_Format
{
	ECamFormatColor		eColor;
	ECamFormatMode		eMode;

public:
	bool operator == (CAM_Format& var)
	{
		return (eColor == var.eColor &&
				eMode == var.eMode);
	}
	bool operator != (CAM_Format& var)
	{
		return (eColor != var.eColor ||
				eMode != var.eMode);
	}
};

struct CAM_Variant
{
	ECamVariantRunType	eVarType;
	union
	{
		lx_int32				i32Value;
		lx_uint32				ui32Value;
		lx_int64				i64Value;
		lx_uint64				ui64Value;
		double					dValue;
		bool					bValue;
		void*					pValue;
		lx_wchar				wszValue[CAM_FEA_VARIANT_MAX];
		CAM_Area				stArea;
		CAM_Position			stPosition;
		CAM_Size				stSize;
		CAM_TriggerOption		stTriggerOption;
		CAM_MultiExposureTime	stMultiExposureTime;
		CAM_Format				stFormat;
	};

public:
	bool operator == (CAM_Variant& var)
	{
		switch (eVarType) {
		case evrt_int32:				return (i32Value == var.i32Value); break;
		case evrt_uint32:				return (ui32Value == var.ui32Value); break;
		case evrt_int64:				return (i64Value == var.i64Value); break;
		case evrt_uint64:				return (ui64Value == var.ui64Value); break;
		case evrt_double:				return (dValue == var.dValue); break;
		case evrt_bool:					return (bValue == var.bValue); break;
		case evrt_voidptr:				return (pValue == var.pValue); break;
		case evrt_wstr:					return (wcscmp(wszValue, var.wszValue) == 0) ? true : false; break;
		case evrt_Area:					return (stArea == var.stArea); break;
		case evrt_Position:				return (stPosition == var.stPosition); break;
		case evrt_Size:					return (stSize == var.stSize); break;
		case evrt_TriggerOption:		return (stTriggerOption == var.stTriggerOption); break;
		case evrt_MultiExposureTime:	return (stMultiExposureTime == var.stMultiExposureTime); break;
		case evrt_Format:				return (stFormat == var.stFormat); break;
		default:						return false; break;
		}
	}
	bool operator != (CAM_Variant& var)
	{
		switch (eVarType) {
		case evrt_int32:				return (i32Value != var.i32Value); break;
		case evrt_uint32:				return (ui32Value != var.ui32Value); break;
		case evrt_int64:				return (i64Value != var.i64Value); break;
		case evrt_uint64:				return (ui64Value != var.ui64Value); break;
		case evrt_double:				return (dValue != var.dValue); break;
		case evrt_bool:					return (bValue != var.bValue); break;
		case evrt_voidptr:				return (pValue != var.pValue); break;
		case evrt_wstr:					return (wcscmp(wszValue, var.wszValue) != 0) ? true : false; break;
		case evrt_Area:					return (stArea != var.stArea); break;
		case evrt_Position:				return (stPosition != var.stPosition); break;
		case evrt_Size:					return (stSize != var.stSize); break;
		case evrt_TriggerOption:		return (stTriggerOption != var.stTriggerOption); break;
		case evrt_MultiExposureTime:	return (stMultiExposureTime != var.stMultiExposureTime); break;
		case evrt_Format:				return (stFormat != var.stFormat); break;
		default:						return false; break;
		}
	}
};

struct CAM_FeatureValue
{
	lx_uint32			uiFeatureId;
	CAM_Variant			stVariant;
	lx_uchar8			ucTransSize;		//	Application don't use.

public:
	CAM_FeatureValue() { uiFeatureId = 0; memset(&stVariant, 0x00, sizeof(CAM_Variant)); ucTransSize = 0; }
};

struct Vector_CAM_FeatureValue
{
	lx_uint32			uiCountUsed;		//	used count
	lx_uint32			uiCapacity;			//	allocated pstFeatureValue num --> max is CAM_FEA_CAPACITY
	lx_uint32			uiPauseTransfer;	//	used by SetFeatures (0=not pause, 1=pause)
	CAM_FeatureValue*	pstFeatureValue;	//	allocated by application (sizeof(CAM_FeatureValue) * uiCapacity);

public:
	Vector_CAM_FeatureValue()	{ uiCountUsed = 0; uiCapacity = 0; uiPauseTransfer=0; pstFeatureValue = NULL; };
	Vector_CAM_FeatureValue& operator = (Vector_CAM_FeatureValue& vec)
	{
		uiCountUsed = vec.uiCountUsed;
		uiCapacity = vec.uiCapacity;
		uiPauseTransfer = vec.uiPauseTransfer;
		memcpy(pstFeatureValue, vec.pstFeatureValue, sizeof(CAM_FeatureValue) * uiCountUsed);
		return *this;
	}
};


// ---- CAM_FeatureDesc -----------------------------------------------------------------------------

//	for...
//		eExposureMode
//		ePresets
struct CAM_FeatureDescElement
{
	CAM_Variant				varValue;							//	enumeration
	lx_wchar				wszComment[CAM_FEA_COMMENT_MAX];
public:
	bool operator == (CAM_FeatureDescElement& var)
	{
		return (varValue == var.varValue &&
				wcscmp(wszComment, var.wszComment) == 0);
	}
	bool operator != (CAM_FeatureDescElement& var)
	{
		return (varValue != var.varValue ||
				wcscmp(wszComment, var.wszComment) != 0);
	}
};

struct CAM_FeatureDescRange
{
	CAM_Variant				stMin;
	CAM_Variant				stMax;
	CAM_Variant				stRes;
	CAM_Variant				stDef;
public:
	bool operator == (CAM_FeatureDescRange& var)
	{
		return (stMin == var.stMin &&
				stMax == var.stMax &&
				stRes == var.stRes &&
				stDef == var.stDef);
	}
	bool operator != (CAM_FeatureDescRange& var)
	{
		return (stMin != var.stMin ||
				stMax != var.stMax ||
				stRes != var.stRes ||
				stDef != var.stDef);
	}
};

struct CAM_FeatureDescArea
{
	CAM_Area				stMin;
	CAM_Area				stMax;
	CAM_Area				stRes;
	CAM_Area				stDef;
public:
	bool operator == (CAM_FeatureDescArea& var)
	{
		return (stMin == var.stMin &&
				stMax == var.stMax &&
				stRes == var.stRes &&
				stDef == var.stDef);
	}
	bool operator != (CAM_FeatureDescArea& var)
	{
		return (stMin != var.stMin ||
				stMax != var.stMax ||
				stRes != var.stRes ||
				stDef != var.stDef);
	}
};

struct CAM_FeatureDescPosition
{
	CAM_Position			stMin;
	CAM_Position			stMax;
	CAM_Position			stRes;
	CAM_Position			stDef;
public:
	bool operator == (CAM_FeatureDescPosition& var)
	{
		return (stMin == var.stMin &&
				stMax == var.stMax &&
				stRes == var.stRes &&
				stDef == var.stDef);
	}
	bool operator != (CAM_FeatureDescPosition& var)
	{
		return (stMin != var.stMin ||
				stMax != var.stMax ||
				stRes != var.stRes ||
				stDef != var.stDef);
	}
};

struct CAM_FeatureDescSize
{
	CAM_Size				stMin;
	CAM_Size				stMax;
	CAM_Size				stRes;
	CAM_Size				stDef;
public:
	bool operator == (CAM_FeatureDescSize& var)
	{
		return (stMin == var.stMin &&
				stMax == var.stMax &&
				stRes == var.stRes &&
				stDef == var.stDef);
	}
	bool operator != (CAM_FeatureDescSize& var)
	{
		return (stMin != var.stMin ||
				stMax != var.stMax ||
				stRes != var.stRes ||
				stDef != var.stDef);
	}
};

struct CAM_FeatureDescTriggerOption
{
	CAM_FeatureDescRange	stRangeFrameCount;
	CAM_FeatureDescRange	stRangeDelayTime;
public:
	bool operator == (CAM_FeatureDescTriggerOption& var)
	{
		return (stRangeFrameCount == var.stRangeFrameCount &&
				stRangeDelayTime  == var.stRangeDelayTime);
	}
	bool operator != (CAM_FeatureDescTriggerOption& var)
	{
		return (stRangeFrameCount != var.stRangeFrameCount ||
				stRangeDelayTime  != var.stRangeDelayTime);
	}
};

struct CAM_FeatureDescFormat
{
	CAM_Format				stFormat;							//	CAM_Format
	lx_uint32				uiImageWidth;
	lx_uint32				uiImageHeight;						//	Not include line of footer
	lx_uint32				uiImageWidthMin;					//	ROI Min
	lx_uint32				uiImageHeightMin;					//	ROI Min
	lx_uint32				uiImageWidthRes;					//	ROI Pitch
	lx_uint32				uiImageHeightRes;					//	ROI Pitch
	lx_uint32				uiBitPerPixel;
	lx_wchar				wszComment[CAM_FEA_COMMENT_MAX];	//	Ex. "4908x3264 RGB 24"

	//	These have a different attribute every each format.
	lx_uint32				uiTriggerListCount;					//	for stTriggerList num
	CAM_FeatureDescElement	stTriggerList[ectmTriggerMax];
	CAM_FeatureDescArea		stDescArea;
	CAM_FeatureDescPosition	stDescPosition;
	CAM_FeatureDescSize		stDescSize;
};

enum ECamFeatureDescType
{
	edesc_unknown = 0,
	edesc_ElementList,
	edesc_Range,
	edesc_Area,
	edesc_Position,
	edesc_TriggerOption,
	edesc_FormatList,
	edesc_Size,
};

struct CAM_FeatureDesc
{
	lx_uint32							uiFeatureId;
	lx_uint32							uiListCount;		//	for xxxList num

	ECamFeatureDescType					eFeatureDescType;
	union
	{
		CAM_FeatureDescElement			stElementList[CAM_FEA_DESC_LIST_MAX];
		CAM_FeatureDescRange			stRange;
		CAM_FeatureDescArea				stArea;
		CAM_FeatureDescPosition			stPosition;
		CAM_FeatureDescSize				stSize;
		CAM_FeatureDescTriggerOption	stTriggerOption;
		CAM_FeatureDescFormat			stFormatList[CAM_FEA_DESC_LIST_MAX];
	};
public:
	CAM_FeatureDesc() { uiFeatureId = -1; uiListCount = 0; eFeatureDescType = edesc_unknown; }
};
