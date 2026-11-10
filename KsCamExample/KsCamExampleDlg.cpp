
// KsCamExampleDlg.cpp : implementation file
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "KsCamExampleDlg.h"

#ifdef _DEBUG
#define new DEBUG_NEW
#endif


// CKsCamExampleDlg dialog

void CKsCamExampleDlg::SearchDevices()
{
	lx_result	lResult = LX_OK;
	lx_uint32	i;
	CString		strText;

	m_lstDevices.ResetContent();
	GetDlgItem(IDC_BTN_OPENCAMERA)->EnableWindow(FALSE);
	SetDlgItemText(IDC_STC_MESSAGE, L"");

	if ( m_uiDeviceCount > 0 ) {
		lResult = CAM_CloseDevices();
		if (lResult != LX_OK ) {
			SetDlgItemText(IDC_STC_MESSAGE, L"Close device error!");
			return;
		}

		m_pstDevice = NULL;
		m_uiDeviceCount = 0;
	}

	lResult = CAM_OpenDevices(m_uiDeviceCount, &m_pstDevice);
	if (lResult != LX_OK ) {
		SetDlgItemText(IDC_STC_MESSAGE, L"Search device error!");
		return;
	}

	if ( m_uiDeviceCount < 0 ) {
		SetDlgItemText(IDC_STC_MESSAGE, L"Device is not connected.");
		return;
	}

	for( i=0; i<m_uiDeviceCount; i++ ) {
		strText.Format(L"  %d   :  %s", i + 1, m_pstDevice[i].wszCameraName);
		m_lstDevices.AddString(strText);
	}

	m_lstDevices.SetCurSel(0);
	SelectedDevice();
	GetDlgItem(IDC_BTN_OPENCAMERA)->EnableWindow(TRUE);
}

void CKsCamExampleDlg::OpenDevice()
{
	lx_uint32	sel;

	m_pdlgCamera = new CDlgCamera;
	if ( !m_pdlgCamera ) {
		SetDlgItemText(IDC_STC_MESSAGE, L"Open device memory error!");
		return;
	}

	sel = m_lstDevices.GetCurSel();
	m_pdlgCamera->SetDeviceInfo(sel, m_pstDevice[sel]);
	m_pdlgCamera->Create(CDlgCamera::IDD, this);

	ShowWindow(SW_HIDE);
}

void CKsCamExampleDlg::SelectedDevice()
{
	lx_uint32	sel;
	CString		strText, strWork;

	sel = m_lstDevices.GetCurSel();
	if ( sel >= 0 ) {
		strText.Format(L"  FW=%s FPGA=%s USB-DC=%s USB=%s DRIVER=%s",
						m_pstDevice[sel].wszFwVersion,
						m_pstDevice[sel].wszFpgaVersion,
						m_pstDevice[sel].wszUsbDcVersion,
						m_pstDevice[sel].wszUsbVersion,
						m_pstDevice[sel].wszDriverVersion);
		GetDlgItem(IDC_BTN_OPENCAMERA)->EnableWindow(TRUE);
	}
	else {
		strText.Empty();
		GetDlgItem(IDC_BTN_OPENCAMERA)->EnableWindow(FALSE);
	}
	SetDlgItemText(IDC_STC_MESSAGE, strText);
}


CKsCamExampleDlg::CKsCamExampleDlg(CWnd* pParent /*=NULL*/)
	: CDialog(CKsCamExampleDlg::IDD, pParent)
{
	m_hIcon = AfxGetApp()->LoadIcon(IDI_KSCAMEXAMPLE);

	m_pstDevice = NULL;
	m_uiDeviceCount = 0;
	m_pdlgCamera = NULL;
}

void CKsCamExampleDlg::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
	DDX_Control(pDX, IDC_LST_DEVICES, m_lstDevices);
}

BEGIN_MESSAGE_MAP(CKsCamExampleDlg, CDialog)
	ON_WM_DESTROY()
	ON_WM_PAINT()
	ON_WM_QUERYDRAGICON()
	//}}AFX_MSG_MAP
	ON_LBN_SELCHANGE(IDC_LST_DEVICES, &CKsCamExampleDlg::OnLbnSelchangeLstDevices)
	ON_LBN_DBLCLK(IDC_LST_DEVICES, &CKsCamExampleDlg::OnLbnDblclkLstDevices)
	ON_BN_CLICKED(IDC_BTN_OPENDEVICES, &CKsCamExampleDlg::OnBnClickedBtnOpendevices)
	ON_BN_CLICKED(IDC_BTN_OPENCAMERA, &CKsCamExampleDlg::OnBnClickedBtnOpencamera)
	ON_MESSAGE(WM_USER_CLOSEDLGCAMERA, OnUserCloseDlgCamera)
END_MESSAGE_MAP()


// CKsCamExampleDlg message handlers

BOOL CKsCamExampleDlg::OnInitDialog()
{
	CDialog::OnInitDialog();

	// Set the icon for this dialog.  The framework does this automatically
	//  when the application's main window is not a dialog
	SetIcon(m_hIcon, TRUE);			// Set big icon
	SetIcon(m_hIcon, FALSE);		// Set small icon

	// TODO: Add extra initialization here

	SearchDevices();

	return TRUE;  // return TRUE  unless you set the focus to a control
}

void CKsCamExampleDlg::OnDestroy()
{
	CDialog::OnDestroy();

	if ( m_pdlgCamera ) {
		m_pdlgCamera->DestroyWindow();
		delete m_pdlgCamera;
		m_pdlgCamera = NULL;
	}

	CAM_CloseDevices();
}

// If you add a minimize button to your dialog, you will need the code below
//  to draw the icon.  For MFC applications using the document/view model,
//  this is automatically done for you by the framework.

void CKsCamExampleDlg::OnPaint()
{
	if (IsIconic())
	{
		CPaintDC dc(this); // device context for painting

		SendMessage(WM_ICONERASEBKGND, reinterpret_cast<WPARAM>(dc.GetSafeHdc()), 0);

		// Center icon in client rectangle
		int cxIcon = GetSystemMetrics(SM_CXICON);
		int cyIcon = GetSystemMetrics(SM_CYICON);
		CRect rect;
		GetClientRect(&rect);
		int x = (rect.Width() - cxIcon + 1) / 2;
		int y = (rect.Height() - cyIcon + 1) / 2;

		// Draw the icon
		dc.DrawIcon(x, y, m_hIcon);
	}
	else
	{
		CDialog::OnPaint();
	}
}

// The system calls this function to obtain the cursor to display while the user drags
//  the minimized window.
HCURSOR CKsCamExampleDlg::OnQueryDragIcon()
{
	return static_cast<HCURSOR>(m_hIcon);
}


void CKsCamExampleDlg::OnLbnSelchangeLstDevices()
{
	SelectedDevice();
}

void CKsCamExampleDlg::OnLbnDblclkLstDevices()
{
	lx_uint32	sel;

	sel = m_lstDevices.GetCurSel();
	if ( sel < 0 ) {
		return;
	}

	OpenDevice();
}

void CKsCamExampleDlg::OnBnClickedBtnOpendevices()
{
	SearchDevices();
}

void CKsCamExampleDlg::OnBnClickedBtnOpencamera()
{
	OpenDevice();
}

LRESULT CKsCamExampleDlg::OnUserCloseDlgCamera(WPARAM wp, LPARAM lp)
{
	if ( m_pdlgCamera ) {
		m_pdlgCamera->DestroyWindow();
		delete m_pdlgCamera;
		m_pdlgCamera = NULL;
	}

	ShowWindow(SW_SHOW);

	return 0;
}
