#pragma once


// CDlgEditArea Dialog

class CDlgEditArea : public CDialog
{
	DECLARE_DYNAMIC(CDlgEditArea)

public:
	void SetData(LPCTSTR lpszTitle, CAM_FeatureDesc* pFeatureDesc, CAM_FeatureValue* pFeatureValue)
	{
		m_strTitle = lpszTitle;
		m_pFeatureDesc = pFeatureDesc;
		m_pFeatureValue = pFeatureValue;
	}

private:
	CString				m_strTitle;
	CAM_FeatureDesc*	m_pFeatureDesc;
	CAM_FeatureValue*	m_pFeatureValue;


public:
	CDlgEditArea(CWnd* pParent = NULL);
	virtual ~CDlgEditArea();

// Dialog data
	enum { IDD = IDD_EDIT_AREA };

protected:
	virtual void DoDataExchange(CDataExchange* pDX);
	virtual BOOL OnInitDialog();

	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnEnSetfocusEdtLeft();
	afx_msg void OnEnSetfocusEdtTop();
	afx_msg void OnEnSetfocusEdtWidth();
	afx_msg void OnEnSetfocusEdtHeight();
	afx_msg void OnBnClickedOk();
};
