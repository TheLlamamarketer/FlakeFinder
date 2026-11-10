// DlgEditTriggerOption.cpp
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgEditTriggerOption.h"


// CDlgEditTriggerOption Dialog

IMPLEMENT_DYNAMIC(CDlgEditTriggerOption, CDialog)

CDlgEditTriggerOption::CDlgEditTriggerOption(CWnd* pParent /*=NULL*/)
	: CDialog(CDlgEditTriggerOption::IDD, pParent)
{

}

CDlgEditTriggerOption::~CDlgEditTriggerOption()
{
}

void CDlgEditTriggerOption::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
}


BEGIN_MESSAGE_MAP(CDlgEditTriggerOption, CDialog)
	ON_EN_SETFOCUS(IDC_EDT_FRAMECOUNT, &CDlgEditTriggerOption::OnEnSetfocusEdtFramecount)
	ON_EN_SETFOCUS(IDC_EDT_DELAYTIME, &CDlgEditTriggerOption::OnEnSetfocusEdtDelaytime)
	ON_BN_CLICKED(IDOK, &CDlgEditTriggerOption::OnBnClickedOk)
END_MESSAGE_MAP()


// CDlgEditTriggerOption message handler

BOOL CDlgEditTriggerOption::OnInitDialog()
{
	CDialog::OnInitDialog();

	CString		strWork;

	SetWindowText(m_strTitle);

	strWork.Format(L"%u", m_pFeatureValue->stVariant.stTriggerOption.uiFrameCount);
	SetDlgItemText(IDC_EDT_FRAMECOUNT, strWork);
	strWork.Format(L"%d", m_pFeatureValue->stVariant.stTriggerOption.iDelayTime);
	SetDlgItemText(IDC_EDT_DELAYTIME, strWork);

	GetDlgItem(IDC_EDT_FRAMECOUNT)->SetFocus();

	return TRUE;
}

void CDlgEditTriggerOption::OnEnSetfocusEdtFramecount()
{
	CString		strWork;

	strWork.Format(L"%u -> %u (step=%u)",
					m_pFeatureDesc->stTriggerOption.stRangeFrameCount.stMin.ui32Value,
					m_pFeatureDesc->stTriggerOption.stRangeFrameCount.stMax.ui32Value,
					m_pFeatureDesc->stTriggerOption.stRangeFrameCount.stRes.ui32Value);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditTriggerOption::OnEnSetfocusEdtDelaytime()
{
	CString		strWork;

	strWork.Format(L"%d -> %d (step=%d)",
					m_pFeatureDesc->stTriggerOption.stRangeDelayTime.stMin.i32Value,
					m_pFeatureDesc->stTriggerOption.stRangeDelayTime.stMax.i32Value,
					m_pFeatureDesc->stTriggerOption.stRangeDelayTime.stRes.i32Value);
	SetDlgItemText(IDC_STC_COMMENT, strWork);
}

void CDlgEditTriggerOption::OnBnClickedOk()
{
	lx_int32	iValue;
	CString		strWork;
	CUtil		util;

	GetDlgItemText(IDC_EDT_FRAMECOUNT, strWork);
	iValue = _wtoi(strWork);
	if ( !util.IsInRangeU(iValue, m_pFeatureDesc->stTriggerOption.stRangeFrameCount) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_FRAMECOUNT)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stTriggerOption.uiFrameCount = iValue;

	GetDlgItemText(IDC_EDT_DELAYTIME, strWork);
	iValue = _wtoi(strWork);
	if ( !util.IsInRange(iValue, m_pFeatureDesc->stTriggerOption.stRangeDelayTime) ) {
		AfxMessageBox(L"Out of range.");
		GetDlgItem(IDC_EDT_DELAYTIME)->SetFocus();
		return;
	}
	m_pFeatureValue->stVariant.stTriggerOption.iDelayTime = iValue;

	OnOK();
}
