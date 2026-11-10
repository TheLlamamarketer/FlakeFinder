// -----------------------------------------------------------------------------
// DSCamCommand.h
// -----------------------------------------------------------------------------

#pragma once

//	OnePush function
#define CAM_CMD_ONEPUSH_AE				L"CAM_CMD_ONEPUSH_AE"
#define CAM_CMD_ONEPUSH_WHITEBALANCE	L"CAM_CMD_ONEPUSH_WHITEBALANCE"
#define CAM_CMD_ONEPUSH_SOFTTRIGGER		L"CAM_CMD_ONEPUSH_SOFTTRIGGER"
#define CAM_CMD_ONEPUSH_TRIGGERCANCEL	L"CAM_CMD_ONEPUSH_TRIGGERCANCEL"

//	Receive image
#define CAM_CMD_GET_FRAMESIZE			L"CAM_CMD_GET_FRAMESIZE"			//	Get frame size(include ImageInfo)
#define CAM_CMD_START_FRAMETRANSFER		L"CAM_CMD_START_FRAMETRANSFER"		//	Start frame transfer
#define CAM_CMD_STOP_FRAMETRANSFER		L"CAM_CMD_STOP_FRAMETRANSFER"		//	Stop frame transfer
#define CAM_CMD_IS_TRANSFER_STARTED		L"CAM_CMD_IS_TRANSFER_STARTED"		//	Check transfer started

//	FOV
#define CAM_CMD_FOV_SIZE				L"CAM_CMD_FOV_SIZE"					//	Set FOV, Get size information
#define CAM_CMD_FOV_ROI					L"CAM_CMD_FOV_ROI"					//	Set ROI in FOV

//	Frame dropless mode
#define CAM_CMD_FRAME_DROPLESS			L"CAM_CMD_FRAME_DROPLESS"			//	Frame dropless mode

//	Group camera
#define CAM_CMD_GROUPING				L"CAM_CMD_GROUPING"					//	Grouping settings

//	Another
#define CAM_CMD_GET_SDKVERSION			L"CAM_CMD_GET_SDKVERSION"			//	Get SDK's version
#define CAM_CMD_CONTROL_CIS				L"CAM_CMD_CONTROL_CIS"				//	Control CIS power
#define CAM_CMD_CHECK_FW_VERSION		L"CAM_CMD_CHECK_FW_VERSION"			//	Check valid FW version
#define CAM_CMD_GET_PHI_RESOLUTION		L"CAM_CMD_GET_PHI_RESOLUTION"		//	Get resolution each of phi(for Digital Sight 10)

#define TEST_CMD_GET_METERING_AIM		L"TEST_CMD_GET_METERING_AIM"
#define TEST_CAM_CMD_SHADING_DATA		L"TEST_CAM_CMD_SHADING_DATA"
#define TEST_CAM_CMD_SCENE_AUTO_MODE	L"TEST_CAM_CMD_SCENE_AUTO_MODE"

#define CAM_CMD_STRING_MAX				128


//-------------------------------------------------------
//	CAM_CMD_ONEPUSH_AE
//	CAM_CMD_ONEPUSH_WHITEBALANCE
//	CAM_CMD_ONEPUSH_SOFTTRIGGER
//	CAM_CMD_ONEPUSH_TRIGGERCANCEL
//
//		... no parameter


//-------------------------------------------------------
//	CAM_CMD_GET_FRAMESIZE
//
struct CAM_CMD_GetFrameSize
{
	lx_uint32		uiFrameSize;			//	[out]		frame buffer size (include ImageInfo)
	lx_uint32		uiFrameInterval;		//	[out]		frame interval
	lx_uint32		uiRShutterDelay;		//	[out]		RSutter delay (usec)
};


//-------------------------------------------------------
//	CAM_CMD_START_FRAMETRANSFER
//		this struct is INOUT. if return LX_ERR_OUTOFMEMORY then uiImageBufferNum was allocatable num. 
struct CAM_CMD_StartFrameTransfer
{
	lx_uint32		uiImageBufferNum;		//	[in]		Driver allocates memory by this parameter. (1 - 128)
};

//	CAM_CMD_STOP_FRAMETRANSFER
//
//		... no parameter

//-------------------------------------------------------
//	CAM_CMD_IS_TRANSFER_STARTED
struct CAM_CMD_IsTransferStarted
{
	bool			bStarted;				//	[out]		true:Started, false:Stopped
};

//-------------------------------------------------------
//	CAM_CMD_FOV_SIZE
struct CAM_CMD_FovSize
{
	lx_uint32				uiFovType;		//	[in]		Fov-Type
											// 					0:OFF
											// 					1:Full
											// 					2:HD
											// 					3:25Phi
											// 					4:22Phi
											// 					5:16Phi
	bool					bFreeRoi;		//	[in]		Is free setting
	CAM_Size				stFovSize;		//	[out]		FovSize-Value
	CAM_FeatureDescSize		stDeskSize;		//	[out]		RoiSize-Desk
	CAM_FeatureDescPosition	stDeskPosition;	//	[out]		RoiPosition-Desk
	CAM_FeatureDescArea		stDeskArea;		//	[out]		MeteringArea-Desk
};

#define CAM_CMD_FOV_TYPE_OFF		0
#define CAM_CMD_FOV_TYPE_FULL		1
#define CAM_CMD_FOV_TYPE_HD			2
#define CAM_CMD_FOV_TYPE_25PHI		3
#define CAM_CMD_FOV_TYPE_22PHI		4
#define CAM_CMD_FOV_TYPE_16PHI		5

//-------------------------------------------------------
//	CAM_CMD_FOV_ROI
struct CAM_CMD_FovRoi
{
	CAM_Size		stSize;					//	[in]		RoiSize-Value
	CAM_Position	stPosition;				//	[in]		RoiPosition-Value
	CAM_Area		stArea;					//	[in]		MeteringArea-Value
};

//-------------------------------------------------------
//	CAM_CMD_FRAME_DROPLESS
struct CAM_CMD_FrameDropless
{
	bool			bSet;					//	[in]		true:Set, false:Get
	bool			bOnOff;					//	[in/out]	true:ON, false:OFF
};

//-------------------------------------------------------
//	CAM_CMD_GROUPING
//
enum ECamGroupCaptureMode
{
	egcmNoGroup = 0x00,
	egcmSoftHard = 0x10,
	egcmSoftSoft = 0x20,
};

struct CAM_CMD_Grouping
{
	bool			bSet;									//	[in]		true:Set, false:Get
	lx_uchar8		ucGroup[CAM_DEVICE_MAX];				//	[in/out]
};

//-------------------------------------------------------
//	CAM_CMD_GET_SDKVERSION
//
struct CAM_CMD_GetSdkVersion
{
	lx_wchar		wszSdkVersion[CAM_VERSION_MAX];			//	[out]
};

//-------------------------------------------------------
//	CAM_CMD_CONTROL_CIS
struct CAM_CMD_ControlCis
{
	bool			bSet;									//	[in]		true:Set, false:Get
	lx_uchar8		ucState;								//	[in/out]	0:Down, 1:Run
};

//-------------------------------------------------------
//	CAM_CMD_CHECK_FW_VERSION
//
struct CAM_CMD_CheckFwVersion
{
	bool			bValid;									//	[out]		true:Valid, false:Invalid
	lx_wchar		wszInvalidReason[CAM_CMD_STRING_MAX];	//	[out]
};

//-------------------------------------------------------
//	CAM_CMD_GET_PHI_RESOLUTION
//
struct CAM_CMD_PhiResolution
{
	double			dPhi;									//	[in]		(Ex.) 16.8=16.8Phi
	lx_uint32		uiWidth;								//	[out]
	lx_uint32		uiHeight;								//	[out]
};

//-------------------------------------------------------
//	TEST_CMD_GET_METERING_AIM
struct TEST_CMD_GetMeteringAim
{
	lx_ushort16		usArrivalRate;							//	[out]
};

//-------------------------------------------------------
//	TEST_CAM_CMD_SHADING_DATA
struct TEST_CAM_CMD_ShadingData
{
	lx_uint32 uiMode;										// [in]			1:Get size, 2:Make, 3:Send, 4:Clear
	lx_uint32 uiDataSize;									// [in/out]		Shading data size
	lx_uchar8 *pucData;										// [in/out]		Shading data (Allocate memory by application) 
};

//-------------------------------------------------------
//	TEST_CAM_CMD_SCENE_AUTO_MODE
struct TEST_CAM_CMD_SceneAutoMode
{
	bool			bSet;									//	[in]		true:Set, false:Get
	bool			bMode;									//	[in/out]	true:ON, false:OFF
};
