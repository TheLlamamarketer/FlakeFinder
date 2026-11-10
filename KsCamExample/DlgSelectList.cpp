// DlgSelectList.cpp
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgSelectList.h"


// CDlgSelectList Dialog

IMPLEMENT_DYNAMIC(CDlgSelectList, CDialog)

CDlgSelectList::CDlgSelectList(CWnd* pParent /*=NULL*/)
	: CDialog(CDlgSelectList::IDD, pParent)
{

}

CDlgSelectList::~CDlgSelectList()
{
}

void CDlgSelectList::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
	DDX_Control(pDX, IDC_LST_VALUE, m_lstValue);
}


BEGIN_MESSAGE_MAP(CDlgSelectList, CDialog)
	ON_BN_CLICKED(IDOK, &CDlgSelectList::OnBnClickedOk)
	ON_LBN_DBLCLK(IDC_LST_VALUE, &CDlgSelectList::OnLbnDblclkLstValue)
END_MESSAGE_MAP()


// CDlgSelectList message handler

BOOL CDlgSelectList::OnInitDialog()
{
	CDialog::OnInitDialog();

	int			sel;
	lx_uint32	i;
	CString		strWork;

	SetWindowText(m_strTitle);

	sel = -1;
	for( i=0; i<m_pFeatureDesc->uiListCount; i++ ) {
		if ( m_isFormat ) {
			if ( m_pFeatureValue->stVariant.stFormat == m_pFeatureDesc->stFormatList[i].stFormat ) {
				sel = i;
			}
			strWork = m_pFeatureDesc->stFormatList[i].wszComment;
		}
		else {
			switch(m_pFeatureValue->stVariant.eVarType) {
				case	evrt_int32:
					if ( m_pFeatureValue->stVariant.i32Value == m_pFeatureDesc->stElementList[i].varValue.i32Value ) {
						sel = i;
					}
					break;
				case	evrt_uint32:
					if ( m_pFeatureValue->stVariant.ui32Value == m_pFeatureDesc->stElementList[i].varValue.ui32Value ) {
						sel = i;
					}
					break;
				case	evrt_bool:
					if ( m_pFeatureValue->stVariant.bValue == m_pFeatureDesc->stElementList[i].varValue.bValue ) {
						sel = i;
					}
					break;
			}
			strWork = m_pFeatureDesc->stElementList[i].wszComment;
		}
		m_lstValue.AddString(strWork);
	}

	if ( sel >= 0 ) {
		m_lstValue.SetCurSel(sel);
	}

	return TRUE;
}

void CDlgSelectList::OnBnClickedOk()
{
	int			sel;

	sel = m_lstValue.GetCurSel();
	if ( sel < 0 ) {
		AfxMessageBox(L"Not selected.");
		m_lstValue.SetFocus();
		return;
	}

	if ( m_isFormat ) {
		m_pFeatureValue->stVariant.stFormat = m_pFeatureDesc->stFormatList[sel].stFormat;
	}
	else {
		switch(m_pFeatureValue->stVariant.eVarType) {
			case	evrt_int32:
				m_pFeatureValue->stVariant.i32Value = m_pFeatureDesc->stElementList[sel].varValue.i32Value;
				break;
			case	evrt_uint32:
				m_pFeatureValue->stVariant.ui32Value = m_pFeatureDesc->stElementList[sel].varValue.ui32Value;
				break;
			case	evrt_bool:
				m_pFeatureValue->stVariant.bValue = m_pFeatureDesc->stElementList[sel].varValue.bValue;
				break;
		}
	}

	OnOK();
}

void CDlgSelectList::OnLbnDblclkLstValue()
{
	OnBnClickedOk();
}
