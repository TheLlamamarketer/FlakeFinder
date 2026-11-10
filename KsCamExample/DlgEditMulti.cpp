// DlgEditMulti.cpp
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgEditMulti.h"

const UINT g_uiResId[CAM_FEA_MULTIEXPOSURETIME_MAX] = {
	IDC_EDT_EXPTIME01, 	IDC_EDT_EXPTIME02, 	IDC_EDT_EXPTIME03, 	IDC_EDT_EXPTIME04, 	IDC_EDT_EXPTIME05,
	IDC_EDT_EXPTIME06, 	IDC_EDT_EXPTIME07, 	IDC_EDT_EXPTIME08, 	IDC_EDT_EXPTIME09, 	IDC_EDT_EXPTIME10,
	IDC_EDT_EXPTIME11, 	IDC_EDT_EXPTIME12, 	IDC_EDT_EXPTIME13, 	IDC_EDT_EXPTIME14, 	IDC_EDT_EXPTIME15
};

// CDlgEditMulti Dialog

void CDlgEditMulti::DispRange(CAM_FeatureDesc* pDesc)
{
	CString		strWork;

	strWork.Format(L"%d -> %d (step=%d)",
					pDesc->stRange.stMin.ui32Value,
					pDesc->stRange.stMax.ui32Value,
					pDesc->stRange.stRes.ui32Value);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}


IMPLEMENT_DYNAMIC(CDlgEditMulti, CDialog)

CDlgEditMulti::CDlgEditMulti(CWnd* pParent /*=NULL*/)
	: CDialog(CDlgEditMulti::IDD, pParent)
{

}

CDlgEditMulti::~CDlgEditMulti()
{
}

void CDlgEditMulti::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
}


BEGIN_MESSAGE_MAP(CDlgEditMulti, CDialog)
ON_EN_SETFOCUS(IDC_EDT_NUM, &CDlgEditMulti::OnEnSetfocusEdtNum)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME01, &CDlgEditMulti::OnEnSetfocusEdtExptime01)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME02, &CDlgEditMulti::OnEnSetfocusEdtExptime02)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME03, &CDlgEditMulti::OnEnSetfocusEdtExptime03)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME04, &CDlgEditMulti::OnEnSetfocusEdtExptime04)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME05, &CDlgEditMulti::OnEnSetfocusEdtExptime05)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME06, &CDlgEditMulti::OnEnSetfocusEdtExptime06)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME07, &CDlgEditMulti::OnEnSetfocusEdtExptime07)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME08, &CDlgEditMulti::OnEnSetfocusEdtExptime08)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME09, &CDlgEditMulti::OnEnSetfocusEdtExptime09)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME10, &CDlgEditMulti::OnEnSetfocusEdtExptime10)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME11, &CDlgEditMulti::OnEnSetfocusEdtExptime11)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME12, &CDlgEditMulti::OnEnSetfocusEdtExptime12)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME13, &CDlgEditMulti::OnEnSetfocusEdtExptime13)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME14, &CDlgEditMulti::OnEnSetfocusEdtExptime14)
ON_EN_SETFOCUS(IDC_EDT_EXPTIME15, &CDlgEditMulti::OnEnSetfocusEdtExptime15)
ON_BN_CLICKED(IDOK, &CDlgEditMulti::OnBnClickedOk)
END_MESSAGE_MAP()


// CDlgEditMulti message handler

BOOL CDlgEditMulti::OnInitDialog()
{
	CDialog::OnInitDialog();

	lx_uint32	i;
	CString		strWork;

	SetWindowText(m_strTitle);

	strWork.Format(L"%u", m_pFeatureValue->stVariant.stMultiExposureTime.uiNum);
	SetDlgItemText(IDC_EDT_NUM, strWork);

	for( i=0; i<CAM_FEA_MULTIEXPOSURETIME_MAX; i++ ) {
		strWork.Format(L"%u", m_pFeatureValue->stVariant.stMultiExposureTime.uiExposureTime[i]);
		SetDlgItemText(g_uiResId[i], strWork);
	}

	GetDlgItem(IDC_EDT_NUM)->SetFocus();

	return TRUE;
}

void CDlgEditMulti::OnEnSetfocusEdtNum()
{
	DispRange(m_pFeatureDesc);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime01()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime02()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime03()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime04()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime05()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime06()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime07()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime08()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime09()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime10()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime11()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime12()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime13()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime14()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnEnSetfocusEdtExptime15()
{
	DispRange(m_pFeatureDescExpsureTime);
}

void CDlgEditMulti::OnBnClickedOk()
{
	lx_uint32	i, uiValue;
	CString		strWork;
	CUtil		util;

	GetDlgItemText(IDC_EDT_NUM, strWork);
	uiValue = _wtoi(strWork);
	if ( !util.IsInRangeU(uiValue, m_pFeatureDesc->stRange) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_NUM)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stMultiExposureTime.uiNum = uiValue;

	for( i=0; i<m_pFeatureValue->stVariant.stMultiExposureTime.uiNum; i++ ) {
		GetDlgItemText(g_uiResId[i], strWork);
		uiValue = _wtoi(strWork);
		if ( !util.IsInRangeU(uiValue, m_pFeatureDescExpsureTime->stRange) ) {
			AfxMessageBox(L"Out of range.");
			GetDlgItem(g_uiResId[i])->SetFocus();
			return;
		}
		if ( !util.CheckValidColumn(uiValue) ) {
			if ( AfxMessageBox(L"Fill the bottom from three columns of the top in ZERO.\nShall I adjust it to correct value?", MB_YESNO) == IDNO ) {
				GetDlgItem(g_uiResId[i])->SetFocus();
				return;
			}
			uiValue = util.AdjustValidColumn(uiValue);
		}
		m_pFeatureValue->stVariant.stMultiExposureTime.uiExposureTime[i] = uiValue;
	}
	for( ; i<CAM_FEA_MULTIEXPOSURETIME_MAX; i++ ) {
		m_pFeatureValue->stVariant.stMultiExposureTime.uiExposureTime[i] = m_pFeatureDescExpsureTime->stRange.stDef.ui32Value;
	}

	OnOK();
}
