#pragma once


// CDlgEditRange Dialog

class CDlgEditRange : public CDialog
{
	DECLARE_DYNAMIC(CDlgEditRange)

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
	CDlgEditRange(CWnd* pParent = NULL);
	virtual ~CDlgEditRange();

// Dialog data
	enum { IDD = IDD_EDIT_RANGE };

protected:
	virtual void DoDataExchange(CDataExchange* pDX);
	virtual BOOL OnInitDialog();

	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnEnSetfocusEdtValue();
	afx_msg void OnBnClickedOk();
};
