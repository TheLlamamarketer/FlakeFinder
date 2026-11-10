
// KsCamExampleDlg.h : header file
//

#pragma once
#include "afxwin.h"

#include "DlgCamera.h"

// CKsCamExampleDlg dialog
class CKsCamExampleDlg : public CDialog
{
private:
	lx_uint32		m_uiDeviceCount;
	CAM_Device*		m_pstDevice;
	CDlgCamera*		m_pdlgCamera;

	void SearchDevices();
	void OpenDevice();
	void SelectedDevice();


// Construction
public:
	CKsCamExampleDlg(CWnd* pParent = NULL);	// standard constructor

// Dialog Data
	enum { IDD = IDD_KSCAMEXAMPLE_DIALOG };

	protected:
	virtual void DoDataExchange(CDataExchange* pDX);	// DDX/DDV support


// Implementation
protected:
	HICON m_hIcon;
	CListBox m_lstDevices;

	// Generated message map functions
	virtual BOOL OnInitDialog();
	afx_msg void OnDestroy();
	afx_msg void OnPaint();
	afx_msg HCURSOR OnQueryDragIcon();
	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnLbnSelchangeLstDevices();
	afx_msg void OnLbnDblclkLstDevices();
	afx_msg void OnBnClickedBtnOpendevices();
	afx_msg void OnBnClickedBtnOpencamera();
	afx_msg LRESULT OnUserCloseDlgCamera(WPARAM wp, LPARAM lp);
};
