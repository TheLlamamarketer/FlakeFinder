#pragma once


// CDlgEditSize ダイアログ

class CDlgEditSize : public CDialog
{
	DECLARE_DYNAMIC(CDlgEditSize)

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
	CDlgEditSize(CWnd* pParent = NULL);   // 標準コンストラクター
	virtual ~CDlgEditSize();

// ダイアログ データ
#ifdef AFX_DESIGN_TIME
	enum { IDD = IDD_EDIT_SIZE };
#endif

protected:
	virtual void DoDataExchange(CDataExchange* pDX);    // DDX/DDV サポート
	virtual BOOL OnInitDialog();

	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnEnSetfocusEdtWidth();
	afx_msg void OnEnSetfocusEdtHeight();
	afx_msg void OnBnClickedOk();
};
