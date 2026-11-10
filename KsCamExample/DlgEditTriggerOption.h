#pragma once


// CDlgEditTriggerOption Dialog

class CDlgEditTriggerOption : public CDialog
{
	DECLARE_DYNAMIC(CDlgEditTriggerOption)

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
	CDlgEditTriggerOption(CWnd* pParent = NULL);
	virtual ~CDlgEditTriggerOption();

// Dialog data
	enum { IDD = IDD_EDIT_TRIGGEROPTION };

protected:
	virtual void DoDataExchange(CDataExchange* pDX);
	virtual BOOL OnInitDialog();

	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnEnSetfocusEdtFramecount();
	afx_msg void OnEnSetfocusEdtDelaytime();
	afx_msg void OnBnClickedOk();
};
