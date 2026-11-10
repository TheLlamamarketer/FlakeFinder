// DlgEditRange.cpp
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgEditRange.h"


// CDlgEditRange Dialog

IMPLEMENT_DYNAMIC(CDlgEditRange, CDialog)

CDlgEditRange::CDlgEditRange(CWnd* pParent /*=NULL*/)
	: CDialog(CDlgEditRange::IDD, pParent)
{

}

CDlgEditRange::~CDlgEditRange()
{
}

void CDlgEditRange::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
}


BEGIN_MESSAGE_MAP(CDlgEditRange, CDialog)
	ON_EN_SETFOCUS(IDC_EDT_VALUE, &CDlgEditRange::OnEnSetfocusEdtValue)
	ON_BN_CLICKED(IDOK, &CDlgEditRange::OnBnClickedOk)
END_MESSAGE_MAP()


// CDlgEditRange message handler

BOOL CDlgEditRange::OnInitDialog()
{
	CDialog::OnInitDialog();

	CString		strWork;

	SetWindowText(m_strTitle);

	switch(m_pFeatureValue->stVariant.eVarType) {
		case	evrt_int32:
			strWork.Format(L"%d", m_pFeatureValue->stVariant.i32Value);
			break;
		case	evrt_uint32:
			strWork.Format(L"%u", m_pFeatureValue->stVariant.ui32Value);
			break;
		default:
			strWork = L"Unknown feature type";
	}
	SetDlgItemText(IDC_EDT_VALUE, strWork);

	GetDlgItem(IDC_EDT_VALUE)->SetFocus();

	return TRUE;
}

void CDlgEditRange::OnEnSetfocusEdtValue()
{
	CString		strWork;

	switch(m_pFeatureDesc->stRange.stMin.eVarType) {
		case	evrt_int32:
			strWork.Format(L"%d -> %d (step=%d)",
							m_pFeatureDesc->stRange.stMin.i32Value,
							m_pFeatureDesc->stRange.stMax.i32Value,
							m_pFeatureDesc->stRange.stRes.i32Value);
			break;
		case	evrt_uint32:
			strWork.Format(L"%u -> %u (step=%u)",
							m_pFeatureDesc->stRange.stMin.ui32Value,
							m_pFeatureDesc->stRange.stMax.ui32Value,
							m_pFeatureDesc->stRange.stRes.ui32Value);
			break;
		default:
			strWork = L"Unknown feature type";
	}
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditRange::OnBnClickedOk()
{
	CString		strWork;
	lx_int32	iValue;
	lx_uint32	uiValue;
	CUtil		util;

	GetDlgItemText(IDC_EDT_VALUE, strWork);
	switch(m_pFeatureValue->stVariant.eVarType) {
		case	evrt_int32:
			iValue = _wtoi(strWork);
			if ( !util.IsInRange(iValue, m_pFeatureDesc->stRange) ) {
				AfxMessageBox(L"Out of range.");
				GetDlgItem(IDC_EDT_VALUE)->SetFocus();
				return;
			}
			m_pFeatureValue->stVariant.i32Value = iValue;
			break;
		case	evrt_uint32:
			uiValue = _wtoi(strWork);
			if ( !util.IsInRangeU(uiValue, m_pFeatureDesc->stRange) ) {
				AfxMessageBox(L"Out of range.");
				GetDlgItem(IDC_EDT_VALUE)->SetFocus();
				return;
			}
			if (m_pFeatureValue->uiFeatureId == eExposureTime || m_pFeatureValue->uiFeatureId == eExposureTimeLimit) {
				if (!util.CheckValidColumn(uiValue)) {
					if (AfxMessageBox(L"Fill the bottom from three columns of the top in ZERO.\nShall I adjust it to correct value?", MB_YESNO) == IDNO) {
						GetDlgItem(IDC_EDT_VALUE)->SetFocus();
						return;
					}
					uiValue = util.AdjustValidColumn(uiValue);
				}
			}
			else if (m_pFeatureValue->uiFeatureId == eGain) {
				if (!util.CheckValidColumn(uiValue)) {
					if (AfxMessageBox(L"Fill the bottom from three columns of the top in ZERO.\nShall I adjust it to correct value?", MB_YESNO) == IDNO) {
						GetDlgItem(IDC_EDT_VALUE)->SetFocus();
						return;
					}
					uiValue = util.AdjustValidColumn(uiValue, 3, 100, 1);
				}
			}
			m_pFeatureValue->stVariant.ui32Value = uiValue;
			break;
	}

	OnOK();
}
