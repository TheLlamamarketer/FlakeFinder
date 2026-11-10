#pragma once
#include "afxwin.h"
#include "afxcmn.h"


// CDlgFov Dialog  in EXE

class CDlgFov : public CDialog
{
public:
	void SetFullImage(IMAGE_TABLE* pImageTable);
	void ClearImage();
	void Open(lx_uint32 uiCameraHandle, CPoint& point);
	void Close();

	inline void SetParent(CWnd* pParent)	{ m_pParent = pParent; }
	inline BOOL IsOpened()					{ return ((m_uiCameraHandle > 0) ? TRUE : FALSE); }

	inline BOOL IsFovMode()								{ return (m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) ? FALSE : TRUE; }
	inline void GetFovSize(CAM_CMD_FovSize& stSize)		{ stSize = m_stFovSize; }
	inline void GetFovRoi(CAM_CMD_FovRoi& stRoi)		{ stRoi = m_stFovRoi; }

private:
	void DispItem();
	void DispImage();
	void PaintDescText(CDC& dc, CRect& rectPaint, COLORREF col);
	BOOL CheckEdit(UINT uiResId);
	BOOL UpdateEdit(BOOL isDisp);
	BOOL IsRoiDefault();
	void DoCrop(BOOL isFire);
	void RedrawFrame(CRect& rect);
	void GetViewRect(CRect& rect);
	void GetPaintRect(CRect& rect);

	lx_uint32		m_uiCameraHandle;
	CWnd*			m_pParent;
	BOOL			m_isOpened;
	CRect			m_rectWindow;
	WINDOWPLACEMENT	m_placeStretch;
	WINDOWPLACEMENT	m_placePaintDesc;
	CFont			m_fontPaint;

	COLORREF		m_colView;
	COLORREF		m_colBack;
	HBRUSH			m_hbr;

	IMAGE_TABLE		m_stTable;
	CSize			m_sizeImage;

	CAM_CMD_FovSize	m_stFovSize;
	CAM_CMD_FovRoi	m_stFovRoi;
	CAM_CMD_FovRoi	m_stFovRoiWork;

	BOOL			m_bFovFreeRoi;
	BOOL			m_bFovStretch;
	BOOL			m_bFovPaintDesc;

	BOOL			m_bWaitImage;

	CPoint			m_pointCrop[2];
	CRect			m_rectCrop;
	CRect			m_rectCropCamera;
	BOOL			m_isCrop;

public:
	DECLARE_DYNAMIC(CDlgFov)

public:
	CDlgFov(CWnd* pParent = NULL);
	virtual ~CDlgFov();

// Dialog data
	enum { IDD = IDD_FOV };

protected:
	virtual void DoDataExchange(CDataExchange* pDX);    // DDX/DDV support
	virtual void OnOK()		{ /*Close();*/ }
	virtual void OnCancel()	{ Close(); }

	DECLARE_MESSAGE_MAP()

public:
	virtual BOOL OnInitDialog();
	afx_msg void OnDestroy();
	afx_msg void OnSize(UINT nType, int cx, int cy);
	afx_msg void OnGetMinMaxInfo(MINMAXINFO* lpMMI);
	afx_msg void OnPaint();
	afx_msg HBRUSH OnCtlColor(CDC* pDC, CWnd* pWnd, UINT nCtlColor);
	afx_msg BOOL OnEraseBkgnd(CDC* pDC);
	afx_msg void OnLButtonDown(UINT nFlags, CPoint point);
	afx_msg void OnLButtonUp(UINT nFlags, CPoint point);
	afx_msg void OnRButtonDown(UINT nFlags, CPoint point);
	afx_msg void OnMouseMove(UINT nFlags, CPoint point);
	afx_msg void OnCbnSelchangeCmbFovType();
	afx_msg void OnBnClickedBtnFovApply();
	afx_msg void OnBnClickedChkFovFree();
	afx_msg void OnBnClickedChkFovStretch();
	afx_msg void OnBnClickedChkFovPaintDesc();
	afx_msg void OnEnKillfocusEdtFovRoisize();
	afx_msg void OnEnKillfocusEdtFovRoiposition();
	afx_msg void OnEnKillfocusEdtFovMeteringarea();

	afx_msg LRESULT OnUserChangeMode(WPARAM wp, LPARAM lp);
};
