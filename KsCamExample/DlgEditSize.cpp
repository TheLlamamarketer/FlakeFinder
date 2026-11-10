// DlgEditSize.cpp : 実装ファイル
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgEditSize.h"
#include "afxdialogex.h"


// CDlgEditSize ダイアログ

IMPLEMENT_DYNAMIC(CDlgEditSize, CDialog)

CDlgEditSize::CDlgEditSize(CWnd* pParent /*=NULL*/)
	: CDialog(IDD_EDIT_SIZE, pParent)
{

}

CDlgEditSize::~CDlgEditSize()
{
}

void CDlgEditSize::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
}


BEGIN_MESSAGE_MAP(CDlgEditSize, CDialog)
	ON_EN_SETFOCUS(IDC_EDT_WIDTH, &CDlgEditSize::OnEnSetfocusEdtWidth)
	ON_EN_SETFOCUS(IDC_EDT_HEIGHT, &CDlgEditSize::OnEnSetfocusEdtHeight)
	ON_BN_CLICKED(IDOK, &CDlgEditSize::OnBnClickedOk)
END_MESSAGE_MAP()


// CDlgEditSize message handler

BOOL CDlgEditSize::OnInitDialog()
{
	CDialog::OnInitDialog();

	CString		strWork;

	SetWindowText(m_strTitle);

	strWork.Format(L"%u", m_pFeatureValue->stVariant.stSize.uiWidth);
	SetDlgItemText(IDC_EDT_WIDTH, strWork);
	strWork.Format(L"%u", m_pFeatureValue->stVariant.stSize.uiHeight);
	SetDlgItemText(IDC_EDT_HEIGHT, strWork);

	GetDlgItem(IDC_EDT_WIDTH)->SetFocus();

	return TRUE;
}

void CDlgEditSize::OnEnSetfocusEdtWidth()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stSize.stMin.uiWidth,
					m_pFeatureDesc->stSize.stMax.uiWidth,
					m_pFeatureDesc->stSize.stRes.uiWidth);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditSize::OnEnSetfocusEdtHeight()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stSize.stMin.uiHeight,
					m_pFeatureDesc->stSize.stMax.uiHeight,
					m_pFeatureDesc->stSize.stRes.uiHeight);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditSize::OnBnClickedOk()
{
	CString		strWork;
	lx_uint32	uiValue;
	CUtil		util;

	GetDlgItemText(IDC_EDT_WIDTH, strWork);
	uiValue = _wtoi(strWork);
	if (!util.IsInRangeU(uiValue, m_pFeatureDesc->stSize.stMin.uiWidth, m_pFeatureDesc->stSize.stMax.uiWidth, m_pFeatureDesc->stSize.stRes.uiWidth)) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_WIDTH)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stSize.uiWidth = uiValue;

	GetDlgItemText(IDC_EDT_HEIGHT, strWork);
	uiValue = _wtoi(strWork);
	if (!util.IsInRangeU(uiValue, m_pFeatureDesc->stSize.stMin.uiHeight, m_pFeatureDesc->stSize.stMax.uiHeight, m_pFeatureDesc->stSize.stRes.uiHeight)) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_HEIGHT)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stSize.uiHeight = uiValue;

	OnOK();
}
