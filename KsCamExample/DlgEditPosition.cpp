// DlgEditPosition.cpp
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgEditPosition.h"


// CDlgEditPosition Dialog

IMPLEMENT_DYNAMIC(CDlgEditPosition, CDialog)

CDlgEditPosition::CDlgEditPosition(CWnd* pParent /*=NULL*/)
	: CDialog(CDlgEditPosition::IDD, pParent)
{

}

CDlgEditPosition::~CDlgEditPosition()
{
}

void CDlgEditPosition::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
}


BEGIN_MESSAGE_MAP(CDlgEditPosition, CDialog)
	ON_EN_SETFOCUS(IDC_EDT_X, &CDlgEditPosition::OnEnSetfocusEdtX)
	ON_EN_SETFOCUS(IDC_EDT_Y, &CDlgEditPosition::OnEnSetfocusEdtY)
	ON_BN_CLICKED(IDOK, &CDlgEditPosition::OnBnClickedOk)
END_MESSAGE_MAP()


// CDlgEditPosition message handler

BOOL CDlgEditPosition::OnInitDialog()
{
	CDialog::OnInitDialog();

	CString		strWork;

	SetWindowText(m_strTitle);

	strWork.Format(L"%u", m_pFeatureValue->stVariant.stPosition.uiX);
	SetDlgItemText(IDC_EDT_X, strWork);
	strWork.Format(L"%u", m_pFeatureValue->stVariant.stPosition.uiY);
	SetDlgItemText(IDC_EDT_Y, strWork);

	GetDlgItem(IDC_EDT_X)->SetFocus();

	return TRUE;
}

void CDlgEditPosition::OnEnSetfocusEdtX()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stPosition.stMin.uiX,
					m_pFeatureDesc->stPosition.stMax.uiX,
					m_pFeatureDesc->stPosition.stRes.uiX);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditPosition::OnEnSetfocusEdtY()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stPosition.stMin.uiY,
					m_pFeatureDesc->stPosition.stMax.uiY,
					m_pFeatureDesc->stPosition.stRes.uiY);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditPosition::OnBnClickedOk()
{
	CString		strWork;
	lx_uint32	uiValue;
	CUtil		util;

	GetDlgItemText(IDC_EDT_X, strWork);
	uiValue = _wtoi(strWork);
	if ( !util.IsInRangeU(uiValue, m_pFeatureDesc->stPosition.stMin.uiX, m_pFeatureDesc->stPosition.stMax.uiX, m_pFeatureDesc->stPosition.stRes.uiX) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_X)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stPosition.uiX = uiValue;

	GetDlgItemText(IDC_EDT_Y, strWork);
	uiValue = _wtoi(strWork);
	if ( !util.IsInRangeU(uiValue, m_pFeatureDesc->stPosition.stMin.uiY, m_pFeatureDesc->stPosition.stMax.uiY, m_pFeatureDesc->stPosition.stRes.uiY) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_Y)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stPosition.uiY = uiValue;

	OnOK();
}
