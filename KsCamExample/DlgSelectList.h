#pragma once
#include "afxwin.h"


// CDlgSelectList Dialog

class CDlgSelectList : public CDialog
{
	DECLARE_DYNAMIC(CDlgSelectList)

public:
	void SetData(BOOL isFormat, LPCTSTR lpszTitle, CAM_FeatureDesc* pFeatureDesc, CAM_FeatureValue* pFeatureValue)
	{
		m_isFormat = isFormat;
		m_strTitle = lpszTitle;
		m_pFeatureDesc = pFeatureDesc;
		m_pFeatureValue = pFeatureValue;
	}

private:
	BOOL				m_isFormat;
	CString				m_strTitle;
	CAM_FeatureDesc*	m_pFeatureDesc;
	CAM_FeatureValue*	m_pFeatureValue;


public:
	CDlgSelectList(CWnd* pParent = NULL);
	virtual ~CDlgSelectList();

// Dialog data
	enum { IDD = IDD_SELECT_LIST };

protected:
	CListBox m_lstValue;

	virtual void DoDataExchange(CDataExchange* pDX);
	virtual BOOL OnInitDialog();

	DECLARE_MESSAGE_MAP()
public:
	afx_msg void OnBnClickedOk();
	afx_msg void OnLbnDblclkLstValue();
};
