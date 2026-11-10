#pragma once
#include "afxwin.h"
#include "afxcmn.h"

#include "DlgFov.h"

// CDlgCamera dialog

class CDlgCamera : public CDialog
{
	DECLARE_DYNAMIC(CDlgCamera)

public:
	void SetDeviceInfo(lx_uint32 uiDeviceIndex, CAM_Device& stDevice);
	void DoEvent(const lx_uint32 uiCameraHandle, CAM_Event* pstEvent, void* pTransData);

	//	Receive image thread ---------------------------------------------
	static DWORD WINAPI _GetImageThread(LPVOID p);
	BOOL StartGetImageThread();
	BOOL StopGetImageThread();
	HANDLE					m_hGetImageThread;
	DWORD					m_dwGetImageThreadId;
	BOOL					m_bStopGetImageThread;
	HANDLE					m_hGetImageEvent;

private:
	BOOL			m_isOpened;
	int				m_iCaptureState;
	COLORREF		m_colBack;
	HBRUSH			m_hbr;

	//	Device ---------------------------------------------
	lx_uint32		m_uiDeviceIndex;
	CAM_Device		m_stDevice;

	//	Camera ---------------------------------------------
	lx_uint32		m_uiCameraHandle;

	void OpenCamera();
	void CloseCamera();
	void Capture(BOOL isStart);
	inline BOOL IsDS10() { return ((m_stDevice.eCamDeviceType == eDS10 || m_stDevice.eCamDeviceType == eDS10_Simulator) ? TRUE : FALSE); }


	//	Callback ---------------------------------------------
	void* m_ptrEventTransData;

	//	Feature ---------------------------------------------
	Vector_CAM_FeatureValue			m_vectFeatureValue;
	CAM_FeatureDesc*				m_pFeatureDesc;
	CAM_FeatureDescFormat			m_stDescFormat;
	std::map<lx_uint32, lx_int32>	m_mapFeatureIndexPlus;

	void GetAllFeatures();
	void GetAllFeaturesDesc();
	void SetFeature(lx_uint32 uiFeatureId);
	BOOL SetTriggerMode(ECamTriggerMode ectm);
	void DispAllFeaturesName();
	void DispAllFeaturesValue();
	void DispFeatureValue(lx_uint32 uiFeatureId);
	CString GetFeatureDispString(CAM_FeatureValue* pstFeatureValue);
	void SetCell(const lx_wchar* wszText, int nRow, int nCol);

	inline void Free_Vector_CAM_FeatureValue(Vector_CAM_FeatureValue& vectFeatureValue)
	{
		if (vectFeatureValue.pstFeatureValue != NULL) {
			delete [] vectFeatureValue.pstFeatureValue;
			ZeroMemory(&vectFeatureValue, sizeof(Vector_CAM_FeatureValue));
		}
	}
	inline void Free_CAM_FeatureDesc()
	{
		if (m_pFeatureDesc != NULL) {
			delete [] m_pFeatureDesc;
			m_pFeatureDesc = NULL;
		}
	}

	//	Command ---------------------------------------------
	BOOL Command(const lx_wchar* wszCommand);

	//	Draw image ---------------------------------------------
	CAM_CMD_GetFrameSize		m_stFrameSize;
	CCamCriticalSection			m_csImage;
	IMAGE_TABLE					m_stImageTable[DEF_IMAGE_MAX];
	RGBQUAD						m_stRgbQuad[DEF_IMAGE_RGBQUAD_NUM];
	BITMAPINFO					m_stBmi;
	lx_int32					m_iNow;
	lx_int32					m_iNext;
	CRect						m_rectImage;
	CRect						m_rectPaint;
	COLORREF					m_colImage;

	BOOL PrepareReceiveImage();
	void ClearImage();
	void GetPaintRect(lx_uint32 uiWidth, lx_uint32 uiHeight);
	BOOL MakeImageTable(lx_uchar8* pDataBuffer, lx_uint32 uiImageSize);
	void ConvertDrawImage(IMAGE_TABLE* pTable, lx_uchar8* pImage);

	//	FrameRate ---------------------------------------------
	double		m_dStartTick;
	double		m_dStartTickAve;
	lx_int32	m_ulCount;
	lx_int64	m_ullCountAve;

	void FrameRateStart();
	void FrameRate();

	//	Log ---------------------------------------------
	void DispLog(const lx_wchar* wszFormat, ...);

	//	FOV ---------------------------------------------
	CDlgFov					m_dlgFov;


public:
	CDlgCamera(CWnd* pParent = NULL);
	virtual ~CDlgCamera();

// Dialog data
	enum { IDD = IDD_CAMERA };

protected:
	CListCtrl m_lstFeature;
	CListBox m_lstLog;

	virtual void OnOK() {}

	virtual void DoDataExchange(CDataExchange* pDX);    // DDX/DDV support
	virtual BOOL OnInitDialog();

	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnDestroy();
	afx_msg void OnClose();
	afx_msg void OnPaint();
	afx_msg BOOL OnEraseBkgnd(CDC* pDC);
	afx_msg HBRUSH OnCtlColor(CDC* pDC, CWnd* pWnd, UINT nCtlColor);
	afx_msg void OnNMClickLstFeature(NMHDR *pNMHDR, LRESULT *pResult);
	afx_msg void OnLbnSelchangeLstLog();
	afx_msg void OnBnClickedBtnStarttrans();
	afx_msg void OnBnClickedBtnStoptrans();
	afx_msg void OnBnClickedBtnTriggerFire();
	afx_msg void OnBnClickedBtnTriggerCancel();
	afx_msg void OnBnClickedBtnAe();
	afx_msg void OnBnClickedBtnWb();

	afx_msg LRESULT OnUserReceiveImage(WPARAM wp, LPARAM lp);
	afx_msg LRESULT OnUserFeatureChanged(WPARAM wp, LPARAM lp);
	afx_msg LRESULT OnUserTriggerReady(WPARAM wp, LPARAM lp);
	afx_msg LRESULT OnUserBusReset(WPARAM wp, LPARAM lp);
	afx_msg LRESULT OnUserLive(WPARAM wp, LPARAM lp);
	afx_msg LRESULT OnUserCapture(WPARAM wp, LPARAM lp);
	afx_msg LRESULT OnUserFireTrigger(WPARAM wp, LPARAM lp);
};
