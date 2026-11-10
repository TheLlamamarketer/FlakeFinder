// DlgCamera.cpp
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgCamera.h"
#include "DlgEditRange.h"
#include "DlgEditArea.h"
#include "DlgEditPosition.h"
#include "DlgEditSize.h"
#include "DlgEditMulti.h"
#include "DlgEditTriggerOption.h"
#include "DlgSelectList.h"

//#define	DEBUG_REVERSE_IMAGE
//#define	DEBUG_HIGH_QUALITY

#define CAPTURE_STATE_OFF				0
#define CAPTURE_STATE_WAIT_READY		1
#define CAPTURE_STATE_WAIT_IMAGE		2
#define CAPTURE_STATE_RECEIVED_IMAGE	3

// CDlgCamera dialog

//	Callback ---------------------------------------------

CDlgCamera* g_pDlg = NULL;

FCAM_EventCallback fCAM_EventCallback(const lx_uint32 uiCameraHandle, CAM_Event* pstEvent, void* pTransData)
{
	g_pDlg->DoEvent(uiCameraHandle, pstEvent, pTransData);
	return 0;
}

//	<< public method >>
void CDlgCamera::SetDeviceInfo(lx_uint32 uiDeviceIndex, CAM_Device& stDevice)
{
	m_uiDeviceIndex = uiDeviceIndex;
	m_stDevice = stDevice;
}

void CDlgCamera::DoEvent(const lx_uint32 uiCameraHandle, CAM_Event* pstEvent, void* pTransData)
{
	if ( uiCameraHandle != m_uiCameraHandle ) {
		DispLog(L"  Event Handle=%d Error.", uiCameraHandle);
		return;
	}

	lx_int32	iIndex;

	switch(pstEvent->eEventType) {
		case	ecetImageReceived:
			DispLog(L"  Event ImageReceived T%I64u", pstEvent->stImageReceived.uiTick64);
			PostMessage(WM_USER_RECEIVEIMAGE, (WPARAM)pstEvent->stImageReceived.uiFrameNo, (LPARAM)pstEvent->stImageReceived.uiRemained);
			break;
		case	ecetFeatureChanged:
			DispLog(L"  Event FeatureChanged T%I64u", pstEvent->stFeatureChanged.uiTick64);
			iIndex = m_mapFeatureIndexPlus[pstEvent->stFeatureChanged.uiFeatureId] - 1;
			if (iIndex < 0) {
				break;
			}
			m_vectFeatureValue.pstFeatureValue[iIndex].stVariant = pstEvent->stFeatureChanged.stVariant;
			PostMessage(WM_USER_FEATURECHANGED, (WPARAM)pstEvent->stFeatureChanged.uiFeatureId, 0);
			break;
		case	ecetExposureEnd:
			DispLog(L"  Event Signal[ExposureEnd] T%I64u", pstEvent->stSignal.uiTick64);
			break;
		case	ecetTriggerReady:
			DispLog(L"  Event Signal[TriggerReady] T%I64u", pstEvent->stSignal.uiTick64);
			PostMessage(WM_USER_TRIGGERREADY, 0, 0);
			break;
		case	ecetDeviceCapture:
			DispLog(L"  Event Signal[DeviceCapture] T%I64u", pstEvent->stSignal.uiTick64);
			break;
		case	ecetAeStay:
			DispLog(L"  Event Signal[AeStay] T%I64u", pstEvent->stSignal.uiTick64);
			break;
		case	ecetAeRunning:
			DispLog(L"  Event Signal[AeRunning] T%I64u", pstEvent->stSignal.uiTick64);
			break;
		case	ecetAeDisable:
			DispLog(L"  Event Signal[AeDisable] T%I64u", pstEvent->stSignal.uiTick64);
			break;
		case	ecetTransError:
			DispLog(L"  Event TransError T%I64u USB=0x%08lx ",		pstEvent->stTransError.uiTick64,	pstEvent->stTransError.uiUsbErrorCode);
			DispLog(L"  Event TransError T%I64u Driver=0x%08lx ",	pstEvent->stTransError.uiTick64,	pstEvent->stTransError.uiDriverErrorCode);
			DispLog(L"  Event TransError T%I64u ReceivedSize=%d ",	pstEvent->stTransError.uiTick64,	pstEvent->stTransError.uiReceivedSize);
			DispLog(L"  Event TransError T%I64u SettingSize=%d ",	pstEvent->stTransError.uiTick64,	pstEvent->stTransError.uiSettingSize);
			break;
		case	ecetBusReset:
			DispLog(L"  Event BusReset T%I64u", pstEvent->stBusReset.uiTick64);
			PostMessage(WM_USER_BUSRESET, (WPARAM)pstEvent->stBusReset.eBusResetCode, (LPARAM)pstEvent->stBusReset.bImageCleared);
			break;
		default:
			DispLog(L"  Event Unknown EventType=%d ", pstEvent->eEventType);
			break;
	}
}
	
//	Receive image thread ---------------------------------------------

DWORD CDlgCamera::_GetImageThread(LPVOID p)
{
	lx_result			lResult = LX_OK;
	lx_uint32			uiRemained;
	CString				strText;
	CAM_Image			stImage;
	CAM_ImageInfoEx		stImageInfoEx;
	CAM_ImageInfo*		pstInfo;

    CDlgCamera*			pDlg = (CDlgCamera*)p;

	stImage.pDataBuffer = new BYTE[CAM_FEA_FRAME_SIZE_MAX];
	if ( !stImage.pDataBuffer ) {
		return 0;
	}

	//	Get image -------------------------------------------------------
	while( !pDlg->m_bStopGetImageThread ) {
		::WaitForSingleObject(pDlg->m_hGetImageEvent, INFINITE);
		::ResetEvent(pDlg->m_hGetImageEvent);

		//	Abort!!
		if ( pDlg->m_bStopGetImageThread ) {
			break;
		}

		if ( pDlg->m_stFrameSize.uiFrameSize == 0 ) {
			continue;
		}

		stImage.uiDataBufferSize = pDlg->m_stFrameSize.uiFrameSize;

		lResult = CAM_GetImage(pDlg->m_uiCameraHandle, true, stImage, uiRemained);

		if ( lResult != LX_OK ) {
			continue;
		}

		//	Abort!!
		if ( pDlg->m_bStopGetImageThread ) {
			break;
		}

		//	Make draw data
		if ( !pDlg->MakeImageTable((lx_uchar8*)stImage.pDataBuffer, stImage.uiImageSize) ) {
			break;
		}

		//	Abort!!
		if ( pDlg->m_bStopGetImageThread ) {
			break;
		}

		//	Extract image info
		pstInfo = stImageInfoEx.GetInfo(stImage);
		strText.Format(L"No.%u", pstInfo->usFrameNo);
		pDlg->SetDlgItemText(IDC_STC_FRAMENO, strText);

		pDlg->RedrawWindow(pDlg->m_rectPaint);

		if ( uiRemained > 0 ) {
			::SetEvent(pDlg->m_hGetImageEvent);
		}
	}

	delete [] stImage.pDataBuffer;

	return 0;
}

BOOL CDlgCamera::StartGetImageThread()
{
	if ( m_hGetImageThread ) {
		return FALSE;
	}
	m_hGetImageEvent = ::CreateEvent(NULL, TRUE, FALSE, NULL);
	if ( m_hGetImageEvent ) {
		::ResetEvent(m_hGetImageEvent);
	}
	m_bStopGetImageThread = FALSE;
	m_hGetImageThread = ::CreateThread(NULL, 0, _GetImageThread, this, 0, &m_dwGetImageThreadId);
	if ( !m_hGetImageThread ) {
		::CloseHandle(m_hGetImageEvent);
		m_hGetImageEvent = NULL;
		return FALSE;
	}
	return TRUE;
}

BOOL CDlgCamera::StopGetImageThread()
{
	if ( !m_hGetImageThread ) {
		return FALSE;
	}

	m_bStopGetImageThread = TRUE;
	::SetEvent(m_hGetImageEvent);

	AtlWaitWithMessageLoop(m_hGetImageThread);
	::CloseHandle(m_hGetImageThread);
	m_hGetImageThread = NULL;
	m_dwGetImageThreadId = 0;

	::CloseHandle(m_hGetImageEvent);
	m_hGetImageEvent = NULL;
	return TRUE;
}

//	Camera ---------------------------------------------

void CDlgCamera::OpenCamera()
{
	DispLog(L"OpenCamera start");

	lx_result	lResult = LX_OK;
	lx_wchar	szError[CAM_ERRMSG_MAX];

	ZeroMemory(szError, sizeof(szError));

	lResult = CAM_Open(m_uiDeviceIndex, m_uiCameraHandle, countof(szError), szError);
	if ( lResult != LX_OK ) {
		DispLog(L"Open Error.  [%s]", szError);
		return;
	}

	lResult = CAM_SetEventCallback(m_uiCameraHandle, (FCAM_EventCallback)fCAM_EventCallback, m_ptrEventTransData);
	if ( lResult != LX_OK ) {
		DispLog(L"Open Error.  [%s]", szError);
		return;
	}

	//	Disp feature list
	m_lstFeature.DeleteAllItems();
	GetAllFeatures();
	GetAllFeaturesDesc();
	DispAllFeaturesName();
	DispAllFeaturesValue();

	StartGetImageThread();

	m_isOpened = TRUE;

	DispLog(L"OpenCamera end");
}

void CDlgCamera::CloseCamera()
{
	DispLog(L"CloseCamera start");

	lx_result	lResult = LX_OK;

	if ( m_isOpened ) {
		StopGetImageThread();
		ClearImage();

		lResult = CAM_Close(m_uiCameraHandle);
		if ( lResult != LX_OK ) {
			DispLog(L"Close Error.");
			return;
		}

		m_lstFeature.DeleteAllItems();
		Free_Vector_CAM_FeatureValue(m_vectFeatureValue);
		Free_CAM_FeatureDesc();
		m_uiDeviceIndex = 0;
		m_uiCameraHandle = 0;

		m_isOpened = FALSE;
	}

	DispLog(L"CloseCamera end");
}

void CDlgCamera::Capture(BOOL isStart)
{
	if (isStart && m_iCaptureState != CAPTURE_STATE_OFF) {
		return;
	}
	else if (!isStart && m_iCaptureState == CAPTURE_STATE_OFF) {
		return;
	}

	if (!isStart) {
		if (m_iCaptureState == CAPTURE_STATE_WAIT_IMAGE) {
			Command(CAM_CMD_ONEPUSH_TRIGGERCANCEL);
			Command(CAM_CMD_STOP_FRAMETRANSFER);
			SetTriggerMode(ectmOff);
		}
		else if (m_iCaptureState == CAPTURE_STATE_WAIT_READY || m_iCaptureState == CAPTURE_STATE_RECEIVED_IMAGE) {
			Command(CAM_CMD_STOP_FRAMETRANSFER);
			SetTriggerMode(ectmOff);
		}
		m_iCaptureState = CAPTURE_STATE_OFF;
	}
	else {
		if (SetTriggerMode(ectmSoft)) {
			m_iCaptureState = CAPTURE_STATE_WAIT_READY;
			Command(CAM_CMD_START_FRAMETRANSFER);
		}
	}
}


//	Feature ---------------------------------------------

void CDlgCamera::GetAllFeatures()
{
	DispLog(L"GetAllFeatures start");

	lx_result	lResult = LX_OK;
	lx_uint32 i;

	Vector_CAM_FeatureValue		vectFeatureValue;

	if (m_vectFeatureValue.uiCountUsed > 0) {
		vectFeatureValue.uiCapacity = CAM_FEA_CAPACITY;
		vectFeatureValue.pstFeatureValue = new CAM_FeatureValue[vectFeatureValue.uiCapacity];
		if (vectFeatureValue.pstFeatureValue == NULL) {
			DispLog(L"GetAllFeatures work memory allocate Error.");
			return;
		}
		vectFeatureValue = m_vectFeatureValue;
	}

	Free_Vector_CAM_FeatureValue(m_vectFeatureValue);
	m_vectFeatureValue.uiCapacity = CAM_FEA_CAPACITY;
	m_vectFeatureValue.pstFeatureValue = new CAM_FeatureValue[m_vectFeatureValue.uiCapacity];
	if ( !m_vectFeatureValue.pstFeatureValue ) {
		DispLog(L"GetAllFeatures memory allocate Error.");
		Free_Vector_CAM_FeatureValue(vectFeatureValue);
		return;
	}

	lResult = CAM_GetAllFeatures(m_uiCameraHandle, m_vectFeatureValue);
	if ( lResult != LX_OK ) {
		DispLog(L"GetAllFeatures get Error. result=%d", lResult);
		Free_Vector_CAM_FeatureValue(vectFeatureValue);
		return;
	}

	if (m_vectFeatureValue.uiCountUsed == vectFeatureValue.uiCountUsed) {
		for (i = 0; i < m_vectFeatureValue.uiCountUsed; i++) {
			if (m_vectFeatureValue.pstFeatureValue[i].uiFeatureId != vectFeatureValue.pstFeatureValue[i].uiFeatureId) {
				continue;
			}

			switch (m_vectFeatureValue.pstFeatureValue[i].uiFeatureId) {
			case eFormat:
				if (m_vectFeatureValue.pstFeatureValue[i].stVariant.stFormat.eMode == ecfmUnknown ||
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stFormat.eColor == ecfcUnknown) {
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stFormat = vectFeatureValue.pstFeatureValue[i].stVariant.stFormat;
				}
				break;
			case eRoiSize:
				if (m_vectFeatureValue.pstFeatureValue[i].stVariant.stSize.uiWidth == 0 ||
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stSize.uiHeight == 0) {
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stSize = vectFeatureValue.pstFeatureValue[i].stVariant.stSize;
				}
				break;
			case eRoiPosition:
				if (m_vectFeatureValue.pstFeatureValue[i].stVariant.stPosition.uiX == 0 ||
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stPosition.uiY == 0) {
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stPosition = vectFeatureValue.pstFeatureValue[i].stVariant.stPosition;
				}
				break;
			case eMeteringArea:
				if (m_vectFeatureValue.pstFeatureValue[i].stVariant.stArea.uiLeft == 0 ||
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stArea.uiTop == 0 ||
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stArea.uiWidth == 0 ||
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stArea.uiHeight == 0) {
					m_vectFeatureValue.pstFeatureValue[i].stVariant.stArea = vectFeatureValue.pstFeatureValue[i].stVariant.stArea;
				}
				break;
			}
		}
	}
	Free_Vector_CAM_FeatureValue(vectFeatureValue);

	DispLog(L"GetAllFeatures end");
}

void CDlgCamera::GetAllFeaturesDesc()
{
	DispLog(L"GetAllFeaturesDesc start");

	lx_result	lReturn = LX_OK;
	lx_uint32	uiFeatureId;
	CString		strValue;

	Free_CAM_FeatureDesc();
	m_mapFeatureIndexPlus.clear();

	m_pFeatureDesc = new CAM_FeatureDesc[m_vectFeatureValue.uiCountUsed];
	if ( !m_pFeatureDesc ) {
		DispLog(L"GetAllFeaturesDesc memory allocate Error.");
		return;
	}

	lx_uint32 i;
	for( i=0; i<m_vectFeatureValue.uiCountUsed; i++ ) {
		uiFeatureId = m_vectFeatureValue.pstFeatureValue[i].uiFeatureId;
		m_mapFeatureIndexPlus.insert(std::make_pair(uiFeatureId, i + 1));

		strValue = GetFeatureDispString(&m_vectFeatureValue.pstFeatureValue[i]);

		lx_result lResult = CAM_GetFeatureDesc(m_uiCameraHandle, uiFeatureId, m_pFeatureDesc[i]);
		if ( lResult != LX_OK ) {
			DispLog(L"GetAllFeatures(%s) get Error. result=%d", strValue, lResult);
			return;
		}
	}

	DispLog(L"GetAllFeaturesDesc end");
}

void CDlgCamera::SetFeature(lx_uint32 uiFeatureId)
{
	lx_result					lResult = LX_OK;
	lx_int32					iIndex;
	CString						strValue, strName;
	Vector_CAM_FeatureValue		vectFeatureValue;

	iIndex = m_mapFeatureIndexPlus[uiFeatureId] - 1;
	if (iIndex < 0) {
		DispLog(L"SetFeature(Feature=%u) feature ID Error.", uiFeatureId);
		return;
	}

	strValue = GetFeatureDispString(&m_vectFeatureValue.pstFeatureValue[iIndex]);

	vectFeatureValue.uiCountUsed = 1;
	vectFeatureValue.uiCapacity = 1;
	vectFeatureValue.uiPauseTransfer = 0;
	vectFeatureValue.pstFeatureValue = new CAM_FeatureValue[1];
	if (vectFeatureValue.pstFeatureValue == NULL) {
		DispLog(L"SetFeature(%s) memory allocate Error.", strValue);
		return;
	}
	strName = g_util.ConvFeatureIdToName(uiFeatureId);

	DispLog(L"SetFeature(%s=%s) start", strName, strValue);

	vectFeatureValue.pstFeatureValue[0] = m_vectFeatureValue.pstFeatureValue[iIndex];

	lResult = CAM_SetFeatures(m_uiCameraHandle, vectFeatureValue);
	if ( lResult == LX_OK ) {
		DispFeatureValue(uiFeatureId);

		if (uiFeatureId == eFormat || uiFeatureId == eRoiSize) {
			PostMessage(WM_USER_FEATURECHANGED, (WPARAM)eMeteringArea, 0);
			PostMessage(WM_USER_FEATURECHANGED, (WPARAM)eRoiPosition, 0);
			PostMessage(WM_USER_FEATURECHANGED, (WPARAM)eRoiSize, 0);
			PostMessage(WM_USER_FEATURECHANGED, (WPARAM)eTriggerMode, 0);
		}
	}
	else {
		DispLog(L"SetFeature(%s=%s) set Error. result=%d", strName, strValue, lResult);
	}

	Free_Vector_CAM_FeatureValue(vectFeatureValue);

	DispLog(L"SetFeature(%s=%s) end", strName, strValue);
}

CString CDlgCamera::GetFeatureDispString(CAM_FeatureValue* pstFeatureValue)
{
	lx_int32	iIndex;
	CString		strValue;

	strValue = L"(unknown)";

	iIndex = m_mapFeatureIndexPlus[pstFeatureValue->uiFeatureId] - 1;
	if (iIndex < 0) {
		return strValue;
	}
	CAM_FeatureDesc* pFeatureDesc = &m_pFeatureDesc[iIndex];

	switch( pFeatureDesc->eFeatureDescType ) {
		case edesc_ElementList:
			{
				lx_uint32 i;
				for (i = 0; i < pFeatureDesc->uiListCount; i++) {
					if (pFeatureDesc->stElementList[i].varValue == pstFeatureValue->stVariant) {
						strValue = pFeatureDesc->stElementList[i].wszComment;
						break;
					}
				}
			}
			break;
		case edesc_Range:
			{
				switch (pstFeatureValue->stVariant.eVarType) {
					case evrt_int32:
						strValue.Format(L"%d", pstFeatureValue->stVariant.i32Value);
						break;
					case evrt_uint32:
						strValue.Format(L"%d", pstFeatureValue->stVariant.ui32Value);
						break;
					case evrt_MultiExposureTime:
						strValue.Format(L"%d", pstFeatureValue->stVariant.stMultiExposureTime.uiNum);

						if (pstFeatureValue->stVariant.stMultiExposureTime.uiNum > 0) {
							strValue += L"(";
							lx_uint32 i;
							for (i = 0; i < pstFeatureValue->stVariant.stMultiExposureTime.uiNum; i++) {
								if (i != 0)
									strValue += L",";
								CString strTemp;
								strTemp.Format(L"%d", pstFeatureValue->stVariant.stMultiExposureTime.uiExposureTime[i]);
								strValue += strTemp;
							}
							strValue += L")";
						}
						break;
				}
			}
			break;
		case edesc_Area:
			{
				strValue.Format(L"%d,%d,%d,%d",
					pstFeatureValue->stVariant.stArea.uiLeft,
					pstFeatureValue->stVariant.stArea.uiTop,
					pstFeatureValue->stVariant.stArea.uiWidth,
					pstFeatureValue->stVariant.stArea.uiHeight);
			}
			break;
		case edesc_Position:
			{
				strValue.Format(L"%d,%d",
					pstFeatureValue->stVariant.stPosition.uiX,
					pstFeatureValue->stVariant.stPosition.uiY);
			}
			break;
		case edesc_Size:
			{
				strValue.Format(L"%d,%d",
					pstFeatureValue->stVariant.stSize.uiWidth,
					pstFeatureValue->stVariant.stSize.uiHeight);
			}
			break;
		case edesc_TriggerOption:
			{
				strValue.Format(L"%d,%d",
					pstFeatureValue->stVariant.stTriggerOption.uiFrameCount,
					pstFeatureValue->stVariant.stTriggerOption.iDelayTime);
			}
			break;
		case edesc_FormatList:
			{
				lx_uint32 i;
				for (i = 0; i < pFeatureDesc->uiListCount; i++) {
					if (pFeatureDesc->stFormatList[i].stFormat == pstFeatureValue->stVariant.stFormat) {
						strValue = pFeatureDesc->stFormatList[i].wszComment;
						break;
					}
				}
			}
			break;
	}

	return strValue;
}

BOOL CDlgCamera::SetTriggerMode(ECamTriggerMode ectm)
{
	lx_result					lResult = LX_OK;
	Vector_CAM_FeatureValue		vectFeatureValue;

	vectFeatureValue.uiCountUsed = 1;
	vectFeatureValue.uiCapacity = 1;
	vectFeatureValue.uiPauseTransfer = 0;
	vectFeatureValue.pstFeatureValue = new CAM_FeatureValue[vectFeatureValue.uiCountUsed];
	if (vectFeatureValue.pstFeatureValue == NULL) {
		DispLog(L"SetTriggerMode memory allocate Error.");
		return FALSE;
	}
	vectFeatureValue.pstFeatureValue[0].uiFeatureId = eTriggerMode;
	vectFeatureValue.pstFeatureValue[0].stVariant.eVarType = evrt_uint32;
	vectFeatureValue.pstFeatureValue[0].stVariant.ui32Value = ectm;

	lResult = CAM_SetFeatures(m_uiCameraHandle, vectFeatureValue);
	Free_Vector_CAM_FeatureValue(vectFeatureValue);
	if (lResult != LX_OK) {
		DispLog(L"SetTriggerMode(%d)  Error. result=%d", ectm, lResult);
		return FALSE;
	}
	return TRUE;
}

void CDlgCamera::DispAllFeaturesName()
{
	lx_uint32	i;
	CString		strName;
	for (i = 0; i < m_vectFeatureValue.uiCountUsed; i++) {
		strName = g_util.ConvFeatureIdToName(m_vectFeatureValue.pstFeatureValue[i].uiFeatureId);
		SetCell(strName, i, 0);
	}
}

void CDlgCamera::DispAllFeaturesValue()
{
	lx_uint32	i;
	for (i = 0; i < m_vectFeatureValue.uiCountUsed; i++) {
		DispFeatureValue(m_vectFeatureValue.pstFeatureValue[i].uiFeatureId);
	}
}

void CDlgCamera::DispFeatureValue(lx_uint32 uiFeatureId)
{
	lx_uint32	iIndex;
	CString		strValue;

	iIndex = m_mapFeatureIndexPlus[uiFeatureId] - 1;
	if (iIndex < 0) {
		return;
	}

	strValue = GetFeatureDispString(&m_vectFeatureValue.pstFeatureValue[iIndex]);
	SetCell(strValue, iIndex, 1);
}

void CDlgCamera::SetCell(const lx_wchar* wszText, int nRow, int nCol)
{
	lx_wchar	wszString[256];
	wsprintf(wszString, wszText, 0);

	LVITEM lvItem;
	lvItem.mask = LVIF_TEXT;
	lvItem.iItem = nRow;
	lvItem.pszText = wszString;
	lvItem.iSubItem = nCol;

	if ( nCol > 0 ) {
		m_lstFeature.SetItem(&lvItem);
	}
	else {
		m_lstFeature.InsertItem(&lvItem);
	}
}

//	Command ---------------------------------------------

BOOL CDlgCamera::Command(const lx_wchar* wszCommand)
{
	DispLog(L"Command(%s) start", wszCommand);

	lx_result		lResult = LX_OK;

	if ( !_wcsicmp(wszCommand, CAM_CMD_START_FRAMETRANSFER) ) {
		CAM_CMD_StartFrameTransfer		stCmd;

		//	Prepare receive image
		if ( !PrepareReceiveImage() ) {
			DispLog(L"  Command(%s) PrepareReceiveImage Error.", wszCommand);
			return FALSE;
		}

		//	Start frame
		stCmd.uiImageBufferNum = DEF_DRIVER_BUFFER_NUM;
		lResult = CAM_Command(m_uiCameraHandle, CAM_CMD_START_FRAMETRANSFER, &stCmd);
		if (lResult != LX_OK) {
			DispLog(L"  Command(%s) Error. result=%d", wszCommand, lResult);
			return FALSE;
		}

		//	Frame rate calc start
		FrameRateStart();
	}
	else {
		lResult = CAM_Command(m_uiCameraHandle, wszCommand, NULL);
		if (lResult != LX_OK) {
			DispLog(L"  Command(%s) Error. result=%d", wszCommand, lResult);
			return FALSE;
		}
	}

	DispLog(L"Command(%s) end", wszCommand);
	return TRUE;
}

//	Draw image ---------------------------------------------

BOOL CDlgCamera::PrepareReceiveImage()
{
	lx_result			lResult = LX_OK;
	lx_int32			iIndex;
	lx_uint32			i, uiWidth, uiHeight;
	CAM_FeatureValue*	pFeatureValue;

	ClearImage();
	SetDlgItemText(IDC_STC_FRAMENO, L"");
	SetDlgItemText(IDC_STC_FRAMERATE, L"");
	RedrawWindow(m_rectImage);

	//	Check frame size
	lResult = CAM_Command(m_uiCameraHandle, CAM_CMD_GET_FRAMESIZE, &m_stFrameSize);
	if ( lResult != LX_OK ) {
		DispLog(L"GetFrameSize Error. result=%d", lResult);
		return FALSE;
	}

	//	Get format desc
	iIndex = m_mapFeatureIndexPlus[eFormat] - 1;
	if (iIndex < 0) {
		return FALSE;
	}
	for( i=0; i<m_pFeatureDesc[iIndex].uiListCount; i++ ) {
		if ( m_pFeatureDesc[iIndex].stFormatList[i].stFormat == m_vectFeatureValue.pstFeatureValue[iIndex].stVariant.stFormat ) {
			m_stDescFormat = m_pFeatureDesc[iIndex].stFormatList[i];
			break;
		}
	}

	if (m_dlgFov.IsFovMode()) {
		CAM_CMD_FovRoi stRoi;
		m_dlgFov.GetFovRoi(stRoi);
		uiWidth = stRoi.stSize.uiWidth;
		uiHeight = stRoi.stSize.uiHeight;
	}
	else {
		iIndex = m_mapFeatureIndexPlus[eRoiSize] - 1;
		if (iIndex >= 0) {
			pFeatureValue = &m_vectFeatureValue.pstFeatureValue[iIndex];
			uiWidth = pFeatureValue->stVariant.stSize.uiWidth;
			uiHeight = pFeatureValue->stVariant.stSize.uiHeight;
		}
		else {
			uiWidth = m_stDescFormat.uiImageWidth;
			uiHeight = m_stDescFormat.uiImageHeight;
		}
	}

	//	Set bitmap info
	memset(&m_stBmi, NULL, sizeof(m_stBmi));
	m_stBmi.bmiHeader.biSize			= sizeof(m_stBmi.bmiHeader);
	m_stBmi.bmiHeader.biPlanes			= 1;
	m_stBmi.bmiHeader.biBitCount		= m_stDescFormat.uiBitPerPixel;
	if ( m_stDescFormat.stFormat.eColor == ecfcMono16 || m_stDescFormat.stFormat.eColor == ecfcY16 || m_stDescFormat.stFormat.eColor == ecfcRaw16 ) {
		//	Mono16,Y16,Raw16 -> Mono8
		m_stBmi.bmiHeader.biBitCount /= 2;
	}
	else if (m_stDescFormat.stFormat.eColor == ecfcRgb48) {
		//	RGB48 -> RGB24
		m_stBmi.bmiHeader.biBitCount /= 2;
	}
	m_stBmi.bmiHeader.biCompression		= BI_RGB;
	m_stBmi.bmiHeader.biWidth			= uiWidth;
	if ( m_stBmi.bmiHeader.biWidth % 4 ) {
		//	Adjust 4 pixel
		m_stBmi.bmiHeader.biWidth		= (m_stBmi.bmiHeader.biWidth / 4 + 1) * 4;
	}
	m_stBmi.bmiHeader.biHeight			= uiHeight;
	m_stBmi.bmiHeader.biSizeImage		= m_stBmi.bmiHeader.biWidth * (m_stBmi.bmiHeader.biBitCount / 8) * m_stBmi.bmiHeader.biHeight;

	GetPaintRect(uiWidth, uiHeight);
	RedrawWindow();

	return TRUE;
}

void CDlgCamera::ClearImage()
{
	m_csImage.Lock();
	{
		m_iNow = -1;
		m_iNext = 0;
	}
	m_csImage.Unlock();
}

void CDlgCamera::GetPaintRect(lx_uint32 uiWidth, lx_uint32 uiHeight)
{
	double		dX, dY, dW, dH;

	m_rectPaint = m_rectImage;
	dW = uiWidth;
	dH = uiHeight;
	dX = m_rectPaint.Width() / dW;
	dY = m_rectPaint.Height() / dH;
	if ( dX > dY )			dX = dY;
	else if ( dX < dY )		dY = dX;
	m_rectPaint.right = m_rectPaint.left + (int)(dW * dX);
	m_rectPaint.bottom = m_rectPaint.top + (int)(dH * dY);
}

BOOL CDlgCamera::MakeImageTable(lx_uchar8* pDataBuffer, lx_uint32 uiImageSize)
{
	lx_int32		iNow;
	lx_uint32		uiWidth, uiHeight;
	IMAGE_TABLE*	pTable;
	CAM_ImageInfo*	pInfo;

	pTable = &m_stImageTable[m_iNext];

	if ( pTable->bCreated && uiImageSize != pTable->uiOrginalSize ) {
		pTable->bCreated = FALSE;
	}

	pInfo = (CAM_ImageInfo*)&pDataBuffer[uiImageSize];
	uiWidth = pInfo->usImageWidth;
	uiHeight = pInfo->usImageHeight;

	if ( !pTable->bCreated ) {
		pTable->bmi								= m_stBmi;
		pTable->pBmiPaint->bmiHeader			= pTable->bmi.bmiHeader;
#ifndef DEBUG_REVERSE_IMAGE
		pTable->pBmiPaint->bmiHeader.biHeight	= -pTable->pBmiPaint->bmiHeader.biHeight;
#endif
		pTable->pBmiPaint->bmiHeader.biClrUsed	= 0;
		pTable->uiOrginalSize					= uiImageSize;
		pTable->uiOrginalWidth					= uiWidth;
		pTable->uiOrginalHeight					= uiHeight;

		if ( m_stDescFormat.stFormat.eColor == ecfcMono16 || m_stDescFormat.stFormat.eColor == ecfcY16 || m_stDescFormat.stFormat.eColor == ecfcRaw16) {
			pTable->pBmiPaint->bmiHeader.biClrUsed = DEF_IMAGE_RGBQUAD_NUM;
			memcpy(pTable->pBmiPaint->bmiColors, m_stRgbQuad, sizeof(RGBQUAD) * DEF_IMAGE_RGBQUAD_NUM);
		}

		pTable->bCreated = TRUE;
	}

	memcpy((BYTE*)&pTable->stInfo, (BYTE*)pInfo, CAM_IMG_INFO_SIZE);

	ConvertDrawImage(pTable, pDataBuffer);

	if (m_dlgFov.IsOpened()) {
		m_dlgFov.SetFullImage(pTable);
	}

	iNow = m_iNow;
	m_csImage.Lock();
	{
		m_iNow = m_iNext;
		m_iNext++;
		if ( m_iNext >= DEF_IMAGE_MAX ) {
			m_iNext = 0;
		}

	}
	m_csImage.Unlock();

	return TRUE;
}

void CDlgCamera::ConvertDrawImage(IMAGE_TABLE* pTable, lx_uchar8* pImage)
{
	lx_int32		y, u, v, r, g, b, iShift;
	lx_uint32		i, j, m, channel, w1, w2, y1, y2;
	lx_uint32		X, Y, XP, YP, X48P, Y48P;
	lx_ushort16		us;

	if (pTable->stInfo.ucImageColor == ecfcMono16) {
		//	Mono16 -> Mono8
		channel = 2;
		iShift = 2;
		if (pTable->bmi.bmiHeader.biWidth == pTable->uiOrginalWidth && pTable->bmi.bmiHeader.biHeight == pTable->uiOrginalHeight) {
			for (m = 0; m<pTable->uiOrginalSize / channel; m++) {
				us = *((lx_ushort16*)&pImage[m * channel]);
				us <<= iShift;
				pTable->pImage[m] = (lx_uchar8)(us >> 8);
			}
		}
		else {
			//	Adjust 4 pixel
			memset(pTable->pImage, 0x80, pTable->bmi.bmiHeader.biSizeImage);
			for (i = 0; i<pTable->uiOrginalHeight; i++) {
				y1 = pTable->bmi.bmiHeader.biWidth * i;
				y2 = pTable->uiOrginalWidth * channel * i;
				for (m = 0; m<pTable->uiOrginalWidth; m++) {
					us = *((lx_ushort16*)&pImage[y2 + m * channel]);
					us <<= iShift;
					pTable->pImage[y1 + m] = (lx_uchar8)(us >> 8);
				}
			}
		}
	}
	else if (pTable->stInfo.ucImageColor == ecfcYuv444) {
		//	YUV444 -> RGB24
		if (pTable->bmi.bmiHeader.biWidth != pTable->uiOrginalWidth || pTable->bmi.bmiHeader.biHeight != pTable->uiOrginalHeight) {
			memset(pTable->pImage, 0x80, pTable->bmi.bmiHeader.biSizeImage);
		}
		for (i = 0, j = 0, Y = 0; Y < pTable->uiOrginalHeight; Y++) {
			for (X = 0; X < pTable->uiOrginalWidth; X++, i++, j++) {
				w1 = j * 3;
				w2 = i * 3;
				y = (lx_int32)pImage[w2];
				u = (lx_int32)pImage[w2 + 1] - 128;
				v = (lx_int32)pImage[w2 + 2] - 128;
				r = (256 * y + DEF_IMG_YUV444_A * v) >> 8;
				g = (256 * y - DEF_IMG_YUV444_B * v - DEF_IMG_YUV444_C * u) >> 8;
				b = (256 * y + DEF_IMG_YUV444_D * u) >> 8;
				r = g_util.ToRange(r, 0, 255);
				g = g_util.ToRange(g, 0, 255);
				b = g_util.ToRange(b, 0, 255);
				pTable->pImage[w1 + 2] = (lx_uchar8)r;
				pTable->pImage[w1 + 1] = (lx_uchar8)g;
				pTable->pImage[w1] = (lx_uchar8)b;
			}
			if (pTable->bmi.bmiHeader.biWidth != pTable->uiOrginalWidth) {
				j += (pTable->bmi.bmiHeader.biWidth - pTable->uiOrginalWidth);
			}
		}
	}
	else if (pTable->stInfo.ucImageColor == ecfcRgb48) {
		//	RGB48 -> RGB24
		if (pTable->bmi.bmiHeader.biWidth != pTable->uiOrginalWidth || pTable->bmi.bmiHeader.biHeight != pTable->uiOrginalHeight) {
			memset(pTable->pImage, 0x80, pTable->bmi.bmiHeader.biSizeImage);
		}
		for (Y = 0; Y < (lx_uint32)pTable->bmi.bmiHeader.biHeight; Y++) {
			YP = pTable->bmi.bmiHeader.biWidth * 3 * Y;
			Y48P = pTable->uiOrginalWidth * 6 * Y;
			for (X = 0; X < (lx_uint32)pTable->bmi.bmiHeader.biWidth; X++) {
				XP = YP + X * 3;
				X48P = Y48P + (X * 6);
				us = *((lx_ushort16*)&pImage[X48P]);
				us |= *((lx_ushort16*)&pImage[X48P + 1]) << 8;
				us = us >> 6;
				pTable->pImage[XP] = (lx_uchar8)g_util.ToRangeU(us * 0xFF / 0x03FF, 0x00, 0xFF);
				us = *((lx_ushort16*)&pImage[X48P + 2]);
				us |= *((lx_ushort16*)&pImage[X48P + 3]) << 8;
				us = us >> 6;
				pTable->pImage[XP + 1] = (lx_uchar8)g_util.ToRangeU(us * 0xFF / 0x03FF, 0x00, 0xFF);
				us = *((lx_ushort16*)&pImage[X48P + 4]);
				us |= *((lx_ushort16*)&pImage[X48P + 5]) << 8;
				us = us >> 6;
				pTable->pImage[XP + 2] = (lx_uchar8)g_util.ToRangeU(us * 0xFF / 0x03FF, 0x00, 0xFF);
			}
		}
	}
	else if (pTable->stInfo.ucImageColor == ecfcY16 || pTable->stInfo.ucImageColor == ecfcRaw16) {
		//	Y16,Raw16 -> Mono8
		channel = 2;
		if (pTable->bmi.bmiHeader.biWidth == pTable->uiOrginalWidth && pTable->bmi.bmiHeader.biHeight == pTable->uiOrginalHeight) {
			for (m = 0; m<pTable->uiOrginalSize / channel; m++) {
				us = *((lx_ushort16*)&pImage[m * channel]);
				pTable->pImage[m] = (lx_uchar8)(us >> 8);
			}
		}
		else {
			//	Adjust 4 pixel
			memset(pTable->pImage, 0x80, pTable->bmi.bmiHeader.biSizeImage);
			for (i = 0; i<pTable->uiOrginalHeight; i++) {
				y1 = pTable->bmi.bmiHeader.biWidth * i;
				y2 = pTable->uiOrginalWidth * channel * i;
				for (m = 0; m<pTable->uiOrginalWidth; m++) {
					us = *((lx_ushort16*)&pImage[y2 + m * channel]);
					pTable->pImage[y1 + m] = (lx_uchar8)(us >> 8);
				}
			}
		}
	}
	else {
		//	RGB24
		if (pTable->bmi.bmiHeader.biWidth == pTable->uiOrginalWidth && pTable->bmi.bmiHeader.biHeight == pTable->uiOrginalHeight) {
			memcpy(pTable->pImage, pImage, pTable->bmi.bmiHeader.biSizeImage);
		}
		else {
			//	Adjust 4 pixel
			channel = pTable->bmi.bmiHeader.biBitCount / 8;
			memset(pTable->pImage, 0x80, pTable->bmi.bmiHeader.biSizeImage);
			w1 = pTable->bmi.bmiHeader.biWidth * channel;
			w2 = pTable->uiOrginalWidth * channel;
			for (i = 0; i<pTable->uiOrginalHeight; i++) {
				memcpy(&pTable->pImage[w1 * i], &pImage[w2 * i], w2);
			}
		}
	}
}

//	FrameRate ---------------------------------------------

void CDlgCamera::FrameRateStart()
{
	m_dStartTick = g_util.GetTickUsec();
	m_dStartTickAve = 0.0;
	m_ulCount = 0;
	m_ullCountAve = 0;
}

void CDlgCamera::FrameRate()
{
	double	dFrameRate, dAve, dElapsed, dNow;
	CString	strText;

	dNow = g_util.GetTickUsec();

	++m_ulCount;
	if ( m_dStartTickAve ) {
		++m_ullCountAve;
	}

	dElapsed = dNow - m_dStartTick;
	if ( dElapsed >= 1.0 ) {
		dFrameRate = (double)m_ulCount / dElapsed;
		if ( m_dStartTickAve > DEF_GOSA ) {
			dAve = (double)m_ullCountAve / (dNow - m_dStartTickAve);
		}
		else {
			m_dStartTickAve = dNow;
			m_ullCountAve = 0;
			dAve = 0.0;
		}

		if ( dFrameRate > DEF_GOSA ) {
			strText.Format(L"%.2lf fps", dFrameRate);
			SetDlgItemText(IDC_STC_FRAMERATE, strText);
		}

		m_dStartTick = dNow;
		m_ulCount = 0;
	}
}

//	Log ---------------------------------------------

void CDlgCamera::DispLog(const lx_wchar* wszFormat, ...)
{
	int			i, count;
	lx_wchar	wszMsg[1024];
	CString		strText;

	va_list ap = 0;
	va_start(ap, wszFormat);
	_vstprintf_s(wszMsg, wszFormat, ap);
	va_end(ap);

	strText.Format(L"%s", wszMsg);
	strText.MakeLower();
	if ( strText.Find(L"error") >= 0 ) {
		strText.Format(L"x %s", wszMsg);
	}
	else {
		strText.Format(L"  %s", wszMsg);
	}
	m_lstLog.InsertString(0, strText);

	count = m_lstLog.GetCount();
	if ( count > DEF_LOG_MAX ) {
		for( i=count-1; i>=DEF_LOG_MAX; i-- ) {
			m_lstLog.DeleteString(i);
		}
	}
}


IMPLEMENT_DYNAMIC(CDlgCamera, CDialog)

CDlgCamera::CDlgCamera(CWnd* pParent /*=NULL*/)
	: CDialog(CDlgCamera::IDD, pParent)
{
	lx_uint32		i;

	m_hGetImageThread = NULL;
	m_dwGetImageThreadId = 0;
	m_bStopGetImageThread = TRUE;
	m_hGetImageEvent = NULL;

	m_isOpened = FALSE;
	m_iCaptureState = CAPTURE_STATE_OFF;
	m_uiDeviceIndex = 0;
	m_uiCameraHandle = 0;
	m_ptrEventTransData = NULL;
	m_pFeatureDesc = NULL;

	for( i=0; i<DEF_IMAGE_MAX; i++ ) {
		m_stImageTable[i].bCreated	= FALSE;
		m_stImageTable[i].pImage	= NULL;
		m_stImageTable[i].pBmiPaint	= NULL;
	}
	memset(&m_stBmi, 0, sizeof(m_stBmi));
	m_iNow = -1;
	m_iNext = 0;

	for( i=0; i<DEF_IMAGE_RGBQUAD_NUM; i++) {
		m_stRgbQuad[i].rgbBlue		= i;
		m_stRgbQuad[i].rgbGreen		= i;
		m_stRgbQuad[i].rgbRed		= i;
		m_stRgbQuad[i].rgbReserved	= 0;
	}

	m_dStartTick = 0.0;
	m_dStartTickAve = 0.0;
	m_ulCount = 0;
	m_ullCountAve = 0;
}

CDlgCamera::~CDlgCamera()
{
}

void CDlgCamera::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
	DDX_Control(pDX, IDC_LST_FEATURE, m_lstFeature);
	DDX_Control(pDX, IDC_LST_LOG, m_lstLog);
}


BEGIN_MESSAGE_MAP(CDlgCamera, CDialog)
	ON_WM_DESTROY()
	ON_WM_CLOSE()
	ON_WM_PAINT()
	ON_WM_ERASEBKGND()
	ON_WM_CTLCOLOR()
	ON_NOTIFY(NM_CLICK, IDC_LST_FEATURE, &CDlgCamera::OnNMClickLstFeature)
	ON_LBN_SELCHANGE(IDC_LST_LOG, &CDlgCamera::OnLbnSelchangeLstLog)
	ON_BN_CLICKED(IDC_BTN_STARTTRANS, &CDlgCamera::OnBnClickedBtnStarttrans)
	ON_BN_CLICKED(IDC_BTN_STOPTRANS, &CDlgCamera::OnBnClickedBtnStoptrans)
	ON_BN_CLICKED(IDC_BTN_TRIGGER_FIRE, &CDlgCamera::OnBnClickedBtnTriggerFire)
	ON_BN_CLICKED(IDC_BTN_TRIGGER_CANCEL, &CDlgCamera::OnBnClickedBtnTriggerCancel)
	ON_BN_CLICKED(IDC_BTN_AE, &CDlgCamera::OnBnClickedBtnAe)
	ON_BN_CLICKED(IDC_BTN_WB, &CDlgCamera::OnBnClickedBtnWb)
	ON_MESSAGE(WM_USER_RECEIVEIMAGE, OnUserReceiveImage)
	ON_MESSAGE(WM_USER_FEATURECHANGED, OnUserFeatureChanged)
	ON_MESSAGE(WM_USER_TRIGGERREADY, OnUserTriggerReady)
	ON_MESSAGE(WM_USER_BUSRESET, OnUserBusReset)
	ON_MESSAGE(WM_USER_LIVE, OnUserLive)
	ON_MESSAGE(WM_USER_CAPTURE, OnUserCapture)
	ON_MESSAGE(WM_USER_FIRETRIGGER, OnUserFireTrigger)
END_MESSAGE_MAP()


// CDlgCamera message handler

BOOL CDlgCamera::OnInitDialog()
{
	CDialog::OnInitDialog();

	lx_uint32	i, w;
	CString		strTitle, strDeviceName;
	CRect		rect;

	g_pDlg = this;

	m_colBack = RGB(228, 232, 208);
	m_hbr = CreateSolidBrush(m_colBack);

	//	Allocate image buffer
	for( i=0; i<DEF_IMAGE_MAX; i++ ) {
		m_stImageTable[i].pImage = new lx_uchar8[CAM_FEA_FRAME_SIZE_MAX];
		if ( !m_stImageTable[i].pImage ) {
			return FALSE;
		}
		m_stImageTable[i].pBmiPaint = static_cast<LPBITMAPINFO>(::malloc(sizeof(BITMAPINFOHEADER) + (sizeof(RGBQUAD) * 256)));
		if ( !m_stImageTable[i].pBmiPaint ) {
			return FALSE;
		}
	}

	//	Set dialog title
	switch(m_stDevice.eCamDeviceType) {
		case eRi2:					strDeviceName.Format(L"DS-Ri2");				break;
		case eRi2_Simulator:		strDeviceName.Format(L"DS-Ri2(Sim)");			break;
		case eQi2:					strDeviceName.Format(L"DS-Qi2");				break;
		case eQi2_Simulator:		strDeviceName.Format(L"DS-Qi2(Sim)");			break;
		case eFi3:					strDeviceName.Format(L"DS-Fi3");				break;
		case eFi3_Simulator:		strDeviceName.Format(L"DS-Fi3(Sim)");			break;
		case eDS10:					strDeviceName.Format(L"Digital Sight 10");		break;
		case eDS10_Simulator:		strDeviceName.Format(L"Digital Sight 10(Sim)");	break;
		default:					strDeviceName.Format(L"Unknown");				break;
	}
	strTitle.Format(L"%s    [FW=%s FPGA=%s USB-DC=%s USB=%s DRIVER=%s]",
						strDeviceName,
						m_stDevice.wszFwVersion,
						m_stDevice.wszFpgaVersion,
						m_stDevice.wszUsbDcVersion,
						m_stDevice.wszUsbVersion,
						m_stDevice.wszDriverVersion);
	SetWindowText(strTitle);

	//	Initial feature list
	ListView_SetExtendedListViewStyle(m_lstFeature.m_hWnd, LVS_EX_FULLROWSELECT | LVS_EX_GRIDLINES); 
	m_lstFeature.GetClientRect(rect);
	w = rect.Width() * 3 / 7;
	m_lstFeature.InsertColumn(0, L"Feature", LVCFMT_LEFT, w);
	m_lstFeature.InsertColumn(1, L"Value", LVCFMT_LEFT, rect.Width() - w);

	//	Prepare image position
	GetDlgItem(IDC_STC_IMAGE)->GetWindowRect(m_rectImage);
	this->ScreenToClient(&m_rectImage);
	g_util.MakeDarkColor(m_colBack, m_colImage);

	//	Clear frame info
	SetDlgItemText(IDC_STC_FRAMENO, L"");
	SetDlgItemText(IDC_STC_FRAMERATE, L"");

	if (IsDS10()) {
		SetDlgItemText(IDC_BTN_WB, L"FOV");
		m_dlgFov.Create(CDlgFov::IDD, this);
		m_dlgFov.SetParent(this);
	}

	OpenCamera();

	ShowWindow(SW_SHOW);

	return TRUE;
}

void CDlgCamera::OnDestroy()
{
	CDialog::OnDestroy();

	lx_uint32		i;

	if (m_dlgFov.IsOpened()) {
		m_dlgFov.Close();
	}

	CloseCamera();

	//	Release image buffer
	for( i=0; i<DEF_IMAGE_MAX; i++ ) {
		if ( m_stImageTable[i].pImage ) {
			delete [] m_stImageTable[i].pImage;
			m_stImageTable[i].pImage = NULL;
		}
		if ( m_stImageTable[i].pBmiPaint ) {
			free(m_stImageTable[i].pBmiPaint);
			m_stImageTable[i].pBmiPaint = NULL;
		}
		m_stImageTable[i].bCreated = FALSE;
	}

	if ( m_hbr ) {
		DeleteObject(m_hbr);
		m_hbr = NULL;
	}
}

void CDlgCamera::OnClose()
{
	CloseCamera();

	GetParent()->PostMessage(WM_USER_CLOSEDLGCAMERA, 0, 0);

	CDialog::OnClose();
}

void CDlgCamera::OnPaint()
{
	CPaintDC dc(this); // device context for painting

	lx_int32		nRet;
	CSize			sizeText;
	CString			strText;
	CRect			rectPaint, rectClient, rectWork;
	IMAGE_TABLE*	pTable;

	m_csImage.Lock();
	if ( m_iNow < 0 ) {
		dc.FillSolidRect(&m_rectImage, m_colImage);

		m_csImage.Unlock();
		SetBkMode(dc.m_hDC, TRANSPARENT);
		strText = L"(( No image ))";
		sizeText = dc.GetOutputTextExtent(strText);
		TextOut(dc.m_hDC,
				m_rectImage.left + (m_rectImage.Width() / 2) - (sizeText.cx / 2),
				m_rectImage.top + (m_rectImage.Height() / 2) - (sizeText.cy / 2),
				strText,
				strText.GetLength());
	}
	else {
		//	Draw image
		pTable = &m_stImageTable[m_iNow];

//	High quality is more slow.
#ifndef DEBUG_HIGH_QUALITY
		nRet = ::SetStretchBltMode(dc.m_hDC, COLORONCOLOR);
#else
		nRet = ::SetStretchBltMode(dc.m_hDC, HALFTONE);
		if ( nRet ) {
			::SetBrushOrgEx(dc.m_hDC, 0, 0, NULL);
		}
#endif

		nRet = ::StretchDIBits(dc.m_hDC,
								m_rectPaint.left,
								m_rectPaint.top,
								m_rectPaint.Width(),
								m_rectPaint.Height(),
								0,
								0,
								pTable->uiOrginalWidth,
#ifndef DEBUG_REVERSE_IMAGE
								-pTable->pBmiPaint->bmiHeader.biHeight,
#else
								pTable->pBmiPaint->bmiHeader.biHeight,
#endif
								pTable->pImage,
								pTable->pBmiPaint,
								DIB_RGB_COLORS,
								SRCCOPY );

		m_csImage.Unlock();
	}

	//	Draw back
	GetClientRect(rectClient);
	//		left
	rectWork.SetRect(rectClient.left, rectClient.top, m_rectImage.left, rectClient.bottom);
	dc.FillSolidRect(&rectWork, m_colBack);
	//		right
	rectWork.SetRect(m_rectImage.right, rectClient.top, rectClient.right, rectClient.bottom);
	dc.FillSolidRect(&rectWork, m_colBack);
	//		top
	rectWork.SetRect(m_rectImage.left, rectClient.top, m_rectImage.right, m_rectImage.top);
	dc.FillSolidRect(&rectWork, m_colBack);
	//		bottom
	rectWork.SetRect(m_rectImage.left, m_rectImage.bottom, m_rectImage.right, rectClient.bottom);
	dc.FillSolidRect(&rectWork, m_colBack);

	//	Draw space
	if (!m_rectPaint.IsRectEmpty()) {
		//		right
		if (m_rectPaint.right < m_rectImage.right) {
			rectWork.SetRect(m_rectPaint.right, m_rectImage.top, m_rectImage.right, m_rectPaint.bottom);
			dc.FillSolidRect(&rectWork, m_colImage);
		}
		//		bottom
		if (m_rectPaint.bottom < m_rectImage.bottom) {
			rectWork.SetRect(m_rectPaint.left, m_rectPaint.bottom, m_rectImage.right, m_rectImage.bottom);
			dc.FillSolidRect(&rectWork, m_colImage);
		}
	}
}

BOOL CDlgCamera::OnEraseBkgnd(CDC* pDC)
{
//	return CDialog::OnEraseBkgnd(pDC);
	return TRUE;
}

HBRUSH CDlgCamera::OnCtlColor(CDC* pDC, CWnd* pWnd, UINT nCtlColor)
{
	HBRUSH hbr = CDialog::OnCtlColor(pDC, pWnd, nCtlColor);

	if ( nCtlColor == CTLCOLOR_STATIC || nCtlColor == CTLCOLOR_BTN ) {
		if ( m_hbr ) {
			pDC->SetBkMode(TRANSPARENT);
			hbr = m_hbr;
		}
	}
	return hbr;
}

void CDlgCamera::OnNMClickLstFeature(NMHDR *pNMHDR, LRESULT *pResult)
{
	LPNMITEMACTIVATE pNMItemActivate = reinterpret_cast<LPNMITEMACTIVATE>(pNMHDR);

	if ( pNMItemActivate->iItem < 0 || pNMItemActivate->iItem >= (int)m_vectFeatureValue.uiCountUsed || pNMItemActivate->iSubItem != 1 ) {
		*pResult = 0;
		return;
	}

	lx_int32			iIndex;
	lx_uint32			uiFeatureIndex;
	CString				strTitle;
	CAM_FeatureValue*	pFeatureValue;

	uiFeatureIndex = pNMItemActivate->iItem;
	pFeatureValue = &m_vectFeatureValue.pstFeatureValue[uiFeatureIndex];
	strTitle = g_util.ConvFeatureIdToName(pFeatureValue->uiFeatureId);

	switch(m_pFeatureDesc[uiFeatureIndex].eFeatureDescType) {
		case edesc_Range:
			switch(pFeatureValue->stVariant.eVarType) {
				case evrt_MultiExposureTime:
					{
						CDlgEditMulti	dlg;
						iIndex = m_mapFeatureIndexPlus[eExposureTime] - 1;
						if (iIndex < 0) {
							break;
						}
						dlg.SetData(strTitle, &m_pFeatureDesc[uiFeatureIndex], &m_pFeatureDesc[iIndex], pFeatureValue);
						if ( dlg.DoModal() == IDOK ) {
							SetFeature(pFeatureValue->uiFeatureId);
						}
					}
					break;
				default:
					{
						CDlgEditRange	dlg;
						dlg.SetData(strTitle, &m_pFeatureDesc[uiFeatureIndex], pFeatureValue);
						if ( dlg.DoModal() == IDOK ) {
							SetFeature(pFeatureValue->uiFeatureId);
						}
					}
					break;
			}
			break;
		case edesc_Area:
			{
				CDlgEditArea	dlg;
				dlg.SetData(strTitle, &m_pFeatureDesc[uiFeatureIndex], pFeatureValue);
				if ( dlg.DoModal() == IDOK ) {
					SetFeature(pFeatureValue->uiFeatureId);
				}
			}
			break;
		case edesc_Position:
			{
				CDlgEditPosition	dlg;
				dlg.SetData(strTitle, &m_pFeatureDesc[uiFeatureIndex], pFeatureValue);
				if ( dlg.DoModal() == IDOK ) {
					SetFeature(pFeatureValue->uiFeatureId);
				}
			}
			break;
		case edesc_Size:
			{
				CDlgEditSize	dlg;
				dlg.SetData(strTitle, &m_pFeatureDesc[uiFeatureIndex], pFeatureValue);
				if ( dlg.DoModal() == IDOK ) {
					SetFeature(pFeatureValue->uiFeatureId);
				}
			}
			break;
		case edesc_TriggerOption:
			{
				CDlgEditTriggerOption	dlg;
				dlg.SetData(strTitle, &m_pFeatureDesc[uiFeatureIndex], pFeatureValue);
				if ( dlg.DoModal() == IDOK ) {
					SetFeature(pFeatureValue->uiFeatureId);
				}
			}
			break;
		case edesc_ElementList:
			{
				CDlgSelectList	dlg;
				dlg.SetData(FALSE, strTitle, &m_pFeatureDesc[uiFeatureIndex], pFeatureValue);
				if ( dlg.DoModal() == IDOK ) {
					SetFeature(pFeatureValue->uiFeatureId);
				}
			}
			break;
		case edesc_FormatList:
			{
				CDlgSelectList	dlg;
				dlg.SetData(TRUE, strTitle, &m_pFeatureDesc[uiFeatureIndex], pFeatureValue);
				if ( dlg.DoModal() == IDOK ) {
					SetFeature(pFeatureValue->uiFeatureId);
				}
			}
			break;
	}

	*pResult = 0;
}

void CDlgCamera::OnLbnSelchangeLstLog()
{
	lx_uint32	sel;
	CString		strText;

	sel = m_lstLog.GetCurSel();
	if ( sel < 0 ) {
		return;
	}

	m_lstLog.GetText(sel, strText);
	SetDlgItemText(IDC_EDT_LOG, strText);
}

void CDlgCamera::OnBnClickedBtnStarttrans()
{
	Command(CAM_CMD_START_FRAMETRANSFER);
}

void CDlgCamera::OnBnClickedBtnStoptrans()
{
	Command(CAM_CMD_STOP_FRAMETRANSFER);
}

void CDlgCamera::OnBnClickedBtnTriggerFire()
{
	Command(CAM_CMD_ONEPUSH_SOFTTRIGGER);
}

void CDlgCamera::OnBnClickedBtnTriggerCancel()
{
	Command(CAM_CMD_ONEPUSH_TRIGGERCANCEL);
}

void CDlgCamera::OnBnClickedBtnAe()
{
	Command(CAM_CMD_ONEPUSH_AE);
}

void CDlgCamera::OnBnClickedBtnWb()
{
	if (!IsDS10()) {
		Command(CAM_CMD_ONEPUSH_WHITEBALANCE);
		return;
	}

	//	FOV mode is only DS10

	CRect			rect;
	CPoint			point;
	IMAGE_TABLE*	pTable;

	if (m_dlgFov.IsOpened()) {
		m_dlgFov.Close();
		return;
	}

	m_csImage.Lock();
	if (m_iNow >= 0) {
		pTable = &m_stImageTable[m_iNow];
		m_dlgFov.SetFullImage(pTable);
	}
	m_csImage.Unlock();

	GetWindowRect(rect);
	point.x = rect.right - 440;
	point.y = rect.top + 240;
	GetDesktopWindow()->GetClientRect(rect);
	rect.left += 6;
	rect.right -= 420;
	rect.top += 6;
	rect.bottom -= 420;
	if (!rect.PtInRect(point)) {
		point.x = g_util.ToRange(point.x, rect.left, rect.right);
		point.y = g_util.ToRange(point.y, rect.top, rect.bottom);
	}
	m_dlgFov.Open(m_uiCameraHandle, point);
}

////	User message handler

LRESULT CDlgCamera::OnUserReceiveImage(WPARAM wp, LPARAM lp)
{
	FrameRate();

	DispLog(L"  Event ImageReceived FrameNo=%d Remained=%d", wp, lp);

	if ( m_hGetImageEvent && !m_bStopGetImageThread ) {
		::SetEvent(m_hGetImageEvent);
	}

	if (m_iCaptureState == CAPTURE_STATE_WAIT_IMAGE) {
		m_iCaptureState = CAPTURE_STATE_RECEIVED_IMAGE;
		Capture(FALSE);
	}

	return 0;
}

LRESULT CDlgCamera::OnUserFeatureChanged(WPARAM wp, LPARAM lp)
{
	lx_result		lResult = LX_OK;
	lx_int32		iIndex;
	lx_uint32		uiFeatureId;
	CString			strValue, strName;

	uiFeatureId = (lx_uint32)wp;
	iIndex = m_mapFeatureIndexPlus[uiFeatureId] - 1;
	if (iIndex < 0) {
		return 0;
	}

	//	Disp log
	strValue = GetFeatureDispString(&m_vectFeatureValue.pstFeatureValue[iIndex]);
	strName = g_util.ConvFeatureIdToName(uiFeatureId);
	DispLog(L"  Event FeatureChanged %s=%s", strName, strValue);

	DispFeatureValue(uiFeatureId);

	//	Get new desc
	lResult = CAM_GetFeatureDesc(m_uiCameraHandle, uiFeatureId, m_pFeatureDesc[iIndex]);
	if ( lResult != LX_OK ) {
		DispLog(L"  Event FeatureChanged GetDesc(%s) Error. result=%d", strName, lResult);
	}

	return 0;
}

LRESULT CDlgCamera::OnUserTriggerReady(WPARAM wp, LPARAM lp)
{
	if (m_iCaptureState == CAPTURE_STATE_WAIT_READY) {
		PostMessage(WM_USER_FIRETRIGGER);
	}
	return 0;
}

LRESULT CDlgCamera::OnUserBusReset(WPARAM wp, LPARAM lp)
{
	CString			strMode;

	Capture(FALSE);

	switch(wp) {
		case	ecebrcHappened:		strMode = L"Happened";	break;
		case	ecebrcRestored:		strMode = L"Restored";	break;
		case	ecebrcFailed:		strMode = L"Failed";	break;
		default:					strMode = L"Unknown";	break;
	}
	DispLog(L"########################################");
	DispLog(L"####  BusReset [%s] %s", strMode, (lp) ? L"ImageCleared" : L"NotImageCleared");
	DispLog(L"########################################");

	//	Application mast call GetAllFeatures().
	if ( wp == ecebrcRestored ) {
		GetAllFeatures();
		DispAllFeaturesValue();
	}

	return 0;
}

LRESULT CDlgCamera::OnUserLive(WPARAM wp, LPARAM lp)
{
	lx_result					lResult = LX_OK;
	CAM_CMD_IsTransferStarted	stData;

	Capture(FALSE);

	//	Check started
	lResult = CAM_Command(m_uiCameraHandle, CAM_CMD_IS_TRANSFER_STARTED, &stData);
	if (lResult != LX_OK) {
		DispLog(L"Is started Error. result=%d", lResult);
		return FALSE;
	}

	if (stData.bStarted) {
		return 0;
	}

	Command(CAM_CMD_START_FRAMETRANSFER);
	return 0;
}

LRESULT CDlgCamera::OnUserCapture(WPARAM wp, LPARAM lp)
{
	Capture(TRUE);
	return 0;
}


LRESULT CDlgCamera::OnUserFireTrigger(WPARAM wp, LPARAM lp)
{
	if (m_iCaptureState == CAPTURE_STATE_WAIT_READY) {
		m_iCaptureState = CAPTURE_STATE_WAIT_IMAGE;
		if (!Command(CAM_CMD_ONEPUSH_SOFTTRIGGER)) {
			m_iCaptureState = CAPTURE_STATE_WAIT_READY;
			Capture(FALSE);
			return 0;
		}
	}
	return 0;
}

