#pragma once


// CDlgEditMulti Dialog

class CDlgEditMulti : public CDialog
{
	DECLARE_DYNAMIC(CDlgEditMulti)

public:
	void SetData(LPCTSTR lpszTitle, CAM_FeatureDesc* pFeatureDesc, CAM_FeatureDesc* pFeatureDescExpsureTime, CAM_FeatureValue* pFeatureValue)
	{
		m_strTitle = lpszTitle;
		m_pFeatureDesc = pFeatureDesc;
		m_pFeatureDescExpsureTime = pFeatureDescExpsureTime;
		m_pFeatureValue = pFeatureValue;
	}

private:
	CString				m_strTitle;
	CAM_FeatureDesc*	m_pFeatureDesc;
	CAM_FeatureDesc*	m_pFeatureDescExpsureTime;
	CAM_FeatureValue*	m_pFeatureValue;

	void DispRange(CAM_FeatureDesc* pDesc);


public:
	CDlgEditMulti(CWnd* pParent = NULL);
	virtual ~CDlgEditMulti();

// Dialog data
	enum { IDD = IDD_EDIT_MULTI };

protected:
	virtual void DoDataExchange(CDataExchange* pDX);
	virtual BOOL OnInitDialog();

	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnEnSetfocusEdtNum();
	afx_msg void OnEnSetfocusEdtExptime01();
	afx_msg void OnEnSetfocusEdtExptime02();
	afx_msg void OnEnSetfocusEdtExptime03();
	afx_msg void OnEnSetfocusEdtExptime04();
	afx_msg void OnEnSetfocusEdtExptime05();
	afx_msg void OnEnSetfocusEdtExptime06();
	afx_msg void OnEnSetfocusEdtExptime07();
	afx_msg void OnEnSetfocusEdtExptime08();
	afx_msg void OnEnSetfocusEdtExptime09();
	afx_msg void OnEnSetfocusEdtExptime10();
	afx_msg void OnEnSetfocusEdtExptime11();
	afx_msg void OnEnSetfocusEdtExptime12();
	afx_msg void OnEnSetfocusEdtExptime13();
	afx_msg void OnEnSetfocusEdtExptime14();
	afx_msg void OnEnSetfocusEdtExptime15();
	afx_msg void OnBnClickedOk();
};
