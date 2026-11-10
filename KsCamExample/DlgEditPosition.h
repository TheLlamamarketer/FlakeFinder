#pragma once


// CDlgEditPosition Dialog

class CDlgEditPosition : public CDialog
{
	DECLARE_DYNAMIC(CDlgEditPosition)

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
	CDlgEditPosition(CWnd* pParent = NULL);
	virtual ~CDlgEditPosition();

// Dialog data
	enum { IDD = IDD_EDIT_POSITION };

protected:
	virtual void DoDataExchange(CDataExchange* pDX);
	virtual BOOL OnInitDialog();

	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnEnSetfocusEdtX();
	afx_msg void OnEnSetfocusEdtY();
	afx_msg void OnBnClickedOk();
};
