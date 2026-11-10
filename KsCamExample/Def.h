#pragma once

#define	WM_USER_RECEIVEIMAGE		(WM_USER + 1)
#define	WM_USER_FEATURECHANGED		(WM_USER + 2)
#define	WM_USER_TRIGGERREADY		(WM_USER + 3)
#define	WM_USER_BUSRESET			(WM_USER + 4)
#define	WM_USER_CLOSEDLGCAMERA		(WM_USER + 10)
#define	WM_USER_CHANGEMODE			(WM_USER + 11)
#define	WM_USER_LIVE				(WM_USER + 12)
#define	WM_USER_CAPTURE				(WM_USER + 13)
#define	WM_USER_FIRETRIGGER			(WM_USER + 14)

#define DEF_GOSA					0.0000001
#define DEF_UNIT					1000000.0

#define	DEF_LOG_MAX					1000
#define	DEF_DRIVER_BUFFER_NUM		3
#define	DEF_IMAGE_MAX				2
#define	DEF_IMAGE_RGBQUAD_NUM		256
#define	DEF_IMG_YUV444_A			359
#define	DEF_IMG_YUV444_B			183
#define	DEF_IMG_YUV444_C			88
#define	DEF_IMG_YUV444_D			454

#define	COLOR_BLACK					RGB(  0,  0,  0)
#define	COLOR_WHITE					RGB(255,255,255)
#define	COLOR_RED					RGB(255,  0,  0)
#define	COLOR_GREEN					RGB(  0,255,  0)
#define	COLOR_BLUE					RGB(  0,  0,255)
#define	COLOR_YELLOW				RGB(255,255,  0)
#define	COLOR_VIOLET				RGB(255,  0,255)
#define	COLOR_AQUA					RGB(  0,255,255)
#define	COLOR_SEA					RGB( 30,128,255)
#define	COLOR_SKY					RGB(144,215,236)
#define	COLOR_HISUI					RGB(  0,179,121)

#define	DEF_FONT_PAINT_HEIGHT		14
#define	DEF_FONT_PAINT_NAME			L"Consolas"
#define	DEF_FOV_CONTROL_LEFT		158
#define	DEF_FOV_CONTROL_TOP			34

typedef struct
{
	BOOL			bCreated;
	lx_uchar8*		pImage;
	lx_uint32		uiOrginalSize;
	lx_uint32		uiOrginalWidth;
	lx_uint32		uiOrginalHeight;
	CAM_ImageInfo	stInfo;
	BITMAPINFO		bmi;
	LPBITMAPINFO	pBmiPaint;
} IMAGE_TABLE;
