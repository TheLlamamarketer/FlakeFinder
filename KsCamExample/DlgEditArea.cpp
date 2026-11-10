// DlgEditArea.cpp
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgEditArea.h"


// CDlgEditArea Dialog

IMPLEMENT_DYNAMIC(CDlgEditArea, CDialog)

CDlgEditArea::CDlgEditArea(CWnd* pParent /*=NULL*/)
	: CDialog(CDlgEditArea::IDD, pParent)
{

}

CDlgEditArea::~CDlgEditArea()
{
}

void CDlgEditArea::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
}


BEGIN_MESSAGE_MAP(CDlgEditArea, CDialog)
	ON_EN_SETFOCUS(IDC_EDT_LEFT, &CDlgEditArea::OnEnSetfocusEdtLeft)
	ON_EN_SETFOCUS(IDC_EDT_TOP, &CDlgEditArea::OnEnSetfocusEdtTop)
	ON_EN_SETFOCUS(IDC_EDT_WIDTH, &CDlgEditArea::OnEnSetfocusEdtWidth)
	ON_EN_SETFOCUS(IDC_EDT_HEIGHT, &CDlgEditArea::OnEnSetfocusEdtHeight)
	ON_BN_CLICKED(IDOK, &CDlgEditArea::OnBnClickedOk)
END_MESSAGE_MAP()


// CDlgEditArea message handler

BOOL CDlgEditArea::OnInitDialog()
{
	CDialog::OnInitDialog();

	CString		strWork;

	SetWindowText(m_strTitle);

	strWork.Format(L"%u", m_pFeatureValue->stVariant.stArea.uiLeft);
	SetDlgItemText(IDC_EDT_LEFT, strWork);
	strWork.Format(L"%u", m_pFeatureValue->stVariant.stArea.uiTop);
	SetDlgItemText(IDC_EDT_TOP, strWork);
	strWork.Format(L"%u", m_pFeatureValue->stVariant.stArea.uiWidth);
	SetDlgItemText(IDC_EDT_WIDTH, strWork);
	strWork.Format(L"%u", m_pFeatureValue->stVariant.stArea.uiHeight);
	SetDlgItemText(IDC_EDT_HEIGHT, strWork);

	GetDlgItem(IDC_EDT_LEFT)->SetFocus();

	return TRUE;
}

void CDlgEditArea::OnEnSetfocusEdtLeft()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stArea.stMin.uiLeft,
					m_pFeatureDesc->stArea.stMax.uiLeft,
					m_pFeatureDesc->stArea.stRes.uiLeft);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditArea::OnEnSetfocusEdtTop()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stArea.stMin.uiTop,
					m_pFeatureDesc->stArea.stMax.uiTop,
					m_pFeatureDesc->stArea.stRes.uiTop);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditArea::OnEnSetfocusEdtWidth()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stArea.stMin.uiWidth,
					m_pFeatureDesc->stArea.stMax.uiWidth,
					m_pFeatureDesc->stArea.stRes.uiWidth);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditArea::OnEnSetfocusEdtHeight()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stArea.stMin.uiHeight,
					m_pFeatureDesc->stArea.stMax.uiHeight,
					m_pFeatureDesc->stArea.stRes.uiHeight);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditArea::OnBnClickedOk()
{
	CString		strWork;
	lx_uint32	uiValue;
	CUtil		util;

	GetDlgItemText(IDC_EDT_LEFT, strWork);
	uiValue = _wtoi(strWork);
	if ( !util.IsInRangeU(uiValue, m_pFeatureDesc->stArea.stMin.uiLeft, m_pFeatureDesc->stArea.stMax.uiLeft, m_pFeatureDesc->stArea.stRes.uiLeft) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_LEFT)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stArea.uiLeft = uiValue;

	GetDlgItemText(IDC_EDT_TOP, strWork);
	uiValue = _wtoi(strWork);
	if ( !util.IsInRangeU(uiValue, m_pFeatureDesc->stArea.stMin.uiTop, m_pFeatureDesc->stArea.stMax.uiTop, m_pFeatureDesc->stArea.stRes.uiTop) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_LEFT)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stArea.uiTop = uiValue;

	GetDlgItemText(IDC_EDT_WIDTH, strWork);
	uiValue = _wtoi(strWork);
	if ( !util.IsInRangeU(uiValue, m_pFeatureDesc->stArea.stMin.uiWidth, m_pFeatureDesc->stArea.stMax.uiWidth, m_pFeatureDesc->stArea.stRes.uiWidth) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_LEFT)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stArea.uiWidth = uiValue;

	GetDlgItemText(IDC_EDT_HEIGHT, strWork);
	uiValue = _wtoi(strWork);
	if ( !util.IsInRangeU(uiValue, m_pFeatureDesc->stArea.stMin.uiHeight, m_pFeatureDesc->stArea.stMax.uiHeight, m_pFeatureDesc->stArea.stRes.uiHeight) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_LEFT)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stArea.uiHeight = uiValue;

	OnOK();
}
