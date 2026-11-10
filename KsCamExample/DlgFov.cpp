// DlgFov.cpp  in EXE
//

#include "stdafx.h"
#include "KsCamExample.h"
#include "DlgFov.h"

// CDlgFov dialog

UINT	g_uiResEdtId[]		= { IDC_EDT_FOV_ROISIZE, IDC_EDT_FOV_ROIPOSITION, IDC_EDT_FOV_METERINGAREA, 0 };
UINT	g_uiResNgSignId[]	= { IDC_STC_FOV_ROISIZE_NG, IDC_STC_FOV_ROIPOSITION_NG, IDC_STC_FOV_METERINGAREA_NG, 0 };
wchar_t	*g_arrName[]		= { L"RoiSize", L"RoiPosition", L"MeteringArea", NULL };


void CDlgFov::SetFullImage(IMAGE_TABLE* pImageTable)
{
	if (!m_bWaitImage) {
		return;
	}

	if (pImageTable->uiOrginalWidth != m_stFovSize.stFovSize.uiWidth || pImageTable->uiOrginalHeight != m_stFovSize.stFovSize.uiHeight) {
		return;
	}

	m_bWaitImage = FALSE;

	ClearImage();

	m_stTable.pBmiPaint = static_cast<LPBITMAPINFO>(::malloc(sizeof(BITMAPINFOHEADER) + (sizeof(RGBQUAD) * 256)));
	if (!m_stTable.pBmiPaint) {
		return;
	}
	m_stTable.pImage = new lx_uchar8[pImageTable->pBmiPaint->bmiHeader.biSizeImage];
	if (!m_stTable.pImage) {
		free(m_stTable.pBmiPaint);
		m_stTable.pBmiPaint = NULL;
		return;
	}

	m_stTable.bCreated = TRUE;

	memcpy(m_stTable.pImage, pImageTable->pImage, pImageTable->pBmiPaint->bmiHeader.biSizeImage);
	memcpy(m_stTable.pBmiPaint, pImageTable->pBmiPaint, sizeof(BITMAPINFO));
	if (m_stTable.pBmiPaint->bmiHeader.biClrUsed == DEF_IMAGE_RGBQUAD_NUM) {
		//	Mono8
		memcpy(m_stTable.pBmiPaint->bmiColors, pImageTable->pBmiPaint->bmiColors, sizeof(RGBQUAD) * DEF_IMAGE_RGBQUAD_NUM);
	}

	m_sizeImage.SetSize(abs(m_stTable.pBmiPaint->bmiHeader.biWidth), abs(m_stTable.pBmiPaint->bmiHeader.biHeight));

	DispItem();
	DispImage();
}

void CDlgFov::ClearImage()
{
	if (!m_stTable.bCreated) {
		return;
	}

	free(m_stTable.pBmiPaint);
	m_stTable.pBmiPaint = NULL;
	delete[] m_stTable.pImage;
	m_stTable.pImage = NULL;
	m_stTable.bCreated = FALSE;

	SetDlgItemText(IDC_STC_FOV_MESSAGE, L"");
}

void CDlgFov::Open(lx_uint32 uiCameraHandle, CPoint& point)
{
	m_uiCameraHandle = uiCameraHandle;
	SetWindowPos(NULL, point.x, point.y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_SHOWWINDOW);
	DispItem();

	SetDlgItemText(IDC_STC_FOV_MESSAGE, L"");
}

void CDlgFov::Close()
{
	if ( m_uiCameraHandle == 0 || !m_hWnd ) {
		return;
	}
	if ( !IsWindowVisible() ) {
		return;
	}
	ShowWindow(SW_HIDE);
	m_uiCameraHandle = 0;
}

void CDlgFov::DispItem()
{
	BOOL		isEnable;
	CButton*	btn;
	CString		strText;

	if (m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) {
		isEnable = FALSE;
		SetDlgItemText(IDC_STC_FOV_SIZE, L"");
		SetDlgItemText(IDC_EDT_FOV_ROISIZE, L"");
		SetDlgItemText(IDC_EDT_FOV_ROIPOSITION, L"");
		SetDlgItemText(IDC_EDT_FOV_METERINGAREA, L"");
	}
	else {
		isEnable = TRUE;
		strText.Format(L"%ux%u", m_stFovSize.stFovSize.uiWidth, m_stFovSize.stFovSize.uiHeight);
		SetDlgItemText(IDC_STC_FOV_SIZE, strText);
		strText.Format(L"%u,%u", m_stFovRoiWork.stSize.uiWidth, m_stFovRoiWork.stSize.uiHeight);
		SetDlgItemText(IDC_EDT_FOV_ROISIZE, strText);
		strText.Format(L"%u,%u", m_stFovRoiWork.stPosition.uiX, m_stFovRoiWork.stPosition.uiY);
		SetDlgItemText(IDC_EDT_FOV_ROIPOSITION, strText);
		strText.Format(L"%u,%u,%u,%u", m_stFovRoiWork.stArea.uiLeft, m_stFovRoiWork.stArea.uiTop, m_stFovRoiWork.stArea.uiWidth, m_stFovRoiWork.stArea.uiHeight);
		SetDlgItemText(IDC_EDT_FOV_METERINGAREA, strText);
	}

	UpdateEdit(FALSE);

	btn = (CButton*)GetDlgItem(IDC_CHK_FOV_FREE);
	btn->SetCheck((m_bFovFreeRoi) ? 1 : 0);
	btn->EnableWindow((m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) ? TRUE : FALSE);

	GetDlgItem(IDC_EDT_FOV_ROISIZE)->EnableWindow(isEnable);
	GetDlgItem(IDC_EDT_FOV_ROIPOSITION)->EnableWindow(isEnable);
	GetDlgItem(IDC_EDT_FOV_METERINGAREA)->EnableWindow(isEnable);
}

void CDlgFov::DispImage()
{
	CRect	rect;
	GetViewRect(rect);
	rect.InflateRect(4, 4);
	RedrawWindow(rect);
}

void CDlgFov::PaintDescText(CDC& dc, CRect& rectPaint, COLORREF col)
{
	if (!m_bFovPaintDesc) {
		return;
	}

	CRect			rectWork;
	CString			strText;

	CFont* oldFont = dc.SelectObject(&m_fontPaint);

	rectWork = rectPaint;
	rectWork.left += DEF_FONT_PAINT_HEIGHT;
	rectWork.top = rectWork.bottom - (DEF_FONT_PAINT_HEIGHT * 9);

	rectWork.bottom = rectWork.top + DEF_FONT_PAINT_HEIGHT;
	strText.Format(L"Desc          min          max          def          res    ");
	g_util.DrawTextLeft(dc, rectWork, strText, col);

	rectWork.bottom = rectWork.bottom + (DEF_FONT_PAINT_HEIGHT);

	rectWork.top = rectWork.bottom - 2;
	rectWork.bottom = rectWork.top + DEF_FONT_PAINT_HEIGHT;
	strText.Format(L" RoiSize  |%4u,%4u|  |%4u,%4u|  |%4u,%4u|  |%4u,%4u|",
		m_stFovSize.stDeskSize.stMin.uiWidth, m_stFovSize.stDeskSize.stMin.uiHeight,
		m_stFovSize.stDeskSize.stMax.uiWidth, m_stFovSize.stDeskSize.stMax.uiHeight,
		m_stFovSize.stDeskSize.stDef.uiWidth, m_stFovSize.stDeskSize.stDef.uiHeight,
		m_stFovSize.stDeskSize.stRes.uiWidth, m_stFovSize.stDeskSize.stRes.uiHeight);
	g_util.DrawTextLeft(dc, rectWork, strText, col);

	rectWork.top = rectWork.bottom - 2;
	rectWork.bottom = rectWork.top + DEF_FONT_PAINT_HEIGHT;
	strText.Format(L"          |         |  |         |  |         |  |         |");
	g_util.DrawTextLeft(dc, rectWork, strText, col);

	rectWork.top = rectWork.bottom - 2;
	rectWork.bottom = rectWork.top + DEF_FONT_PAINT_HEIGHT;
	strText.Format(L" Position |%4u,%4u|  |%4u,%4u|  |%4u,%4u|  |%4u,%4u|",
		m_stFovSize.stDeskPosition.stMin.uiX, m_stFovSize.stDeskPosition.stMin.uiY,
		m_stFovSize.stDeskPosition.stMax.uiX, m_stFovSize.stDeskPosition.stMax.uiY,
		m_stFovSize.stDeskPosition.stDef.uiX, m_stFovSize.stDeskPosition.stDef.uiY,
		m_stFovSize.stDeskPosition.stRes.uiX, m_stFovSize.stDeskPosition.stRes.uiY);
	g_util.DrawTextLeft(dc, rectWork, strText, col);

	rectWork.top = rectWork.bottom - 2;
	rectWork.bottom = rectWork.top + DEF_FONT_PAINT_HEIGHT;
	strText.Format(L"          |         |  |         |  |         |  |         |");
	g_util.DrawTextLeft(dc, rectWork, strText, col);

	rectWork.top = rectWork.bottom - 2;
	rectWork.bottom = rectWork.top + DEF_FONT_PAINT_HEIGHT;
	strText.Format(L" Area-LT  |%4u,%4u|  |%4u,%4u|  |%4u,%4u|  |%4u,%4u|",
		m_stFovSize.stDeskArea.stMin.uiLeft, m_stFovSize.stDeskArea.stMin.uiTop,
		m_stFovSize.stDeskArea.stMax.uiLeft, m_stFovSize.stDeskArea.stMax.uiTop,
		m_stFovSize.stDeskArea.stDef.uiLeft, m_stFovSize.stDeskArea.stDef.uiTop,
		m_stFovSize.stDeskArea.stRes.uiLeft, m_stFovSize.stDeskArea.stRes.uiTop);
	g_util.DrawTextLeft(dc, rectWork, strText, col);

	rectWork.top = rectWork.bottom - 2;
	rectWork.bottom = rectWork.top + DEF_FONT_PAINT_HEIGHT;
	strText.Format(L"          |         |  |         |  |         |  |         |");
	g_util.DrawTextLeft(dc, rectWork, strText, col);

	rectWork.top = rectWork.bottom - 2;
	rectWork.bottom = rectWork.top + DEF_FONT_PAINT_HEIGHT;
	strText.Format(L" Area-WH  |%4u,%4u|  |%4u,%4u|  |%4u,%4u|  |%4u,%4u|",
		m_stFovSize.stDeskArea.stMin.uiWidth, m_stFovSize.stDeskArea.stMin.uiHeight,
		m_stFovSize.stDeskArea.stMax.uiWidth, m_stFovSize.stDeskArea.stMax.uiHeight,
		m_stFovSize.stDeskArea.stDef.uiWidth, m_stFovSize.stDeskArea.stDef.uiHeight,
		m_stFovSize.stDeskArea.stRes.uiWidth, m_stFovSize.stDeskArea.stRes.uiHeight);
	g_util.DrawTextLeft(dc, rectWork, strText, col);

	dc.SelectObject(oldFont);
}

BOOL CDlgFov::CheckEdit(UINT uiResId)
{
	lx_uint32		uiValues[5];
	CString			strText;

	GetDlgItemText(uiResId, strText);

	if (strText.IsEmpty()) {
		if (m_stFovSize.uiFovType != CAM_CMD_FOV_TYPE_OFF) {
			return FALSE;
		}
	}
	else {
		switch (uiResId) {
		case	IDC_EDT_FOV_ROISIZE:
			if (m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) {
				return FALSE;
			}
			if (g_util.ParseUint32Value(strText, uiValues, 5) != 2) {
				return FALSE;
			}
			if (!g_util.IsInRangeU(uiValues[0], m_stFovSize.stDeskSize.stMin.uiWidth, m_stFovSize.stDeskSize.stMax.uiWidth, m_stFovSize.stDeskSize.stRes.uiWidth)) {
				return FALSE;
			}
			if (!g_util.IsInRangeU(uiValues[1], m_stFovSize.stDeskSize.stMin.uiHeight, m_stFovSize.stDeskSize.stMax.uiHeight, m_stFovSize.stDeskSize.stRes.uiHeight)) {
				return FALSE;
			}
			m_stFovRoiWork.stSize.uiWidth = uiValues[0];
			m_stFovRoiWork.stSize.uiHeight = uiValues[1];
			break;
		case	IDC_EDT_FOV_ROIPOSITION:
			if (m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) {
				return FALSE;
			}
			if (g_util.ParseUint32Value(strText, uiValues, 5) != 2) {
				return FALSE;
			}
			if (!g_util.IsInRangeU(uiValues[0], m_stFovSize.stDeskPosition.stMin.uiX, m_stFovSize.stDeskPosition.stMax.uiX, m_stFovSize.stDeskPosition.stRes.uiX)) {
				return FALSE;
			}
			if (!g_util.IsInRangeU(uiValues[1], m_stFovSize.stDeskPosition.stMin.uiY, m_stFovSize.stDeskPosition.stMax.uiY, m_stFovSize.stDeskPosition.stRes.uiY)) {
				return FALSE;
			}
			m_stFovRoiWork.stPosition.uiX = uiValues[0];
			m_stFovRoiWork.stPosition.uiY = uiValues[1];
			break;
		case	IDC_EDT_FOV_METERINGAREA:
			if (m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) {
				return FALSE;
			}
			if (g_util.ParseUint32Value(strText, uiValues, 5) != 4) {
				return FALSE;
			}
			if (!g_util.IsInRangeU(uiValues[0], m_stFovSize.stDeskArea.stMin.uiLeft, m_stFovSize.stDeskArea.stMax.uiLeft, m_stFovSize.stDeskArea.stRes.uiLeft)) {
				return FALSE;
			}
			if (!g_util.IsInRangeU(uiValues[1], m_stFovSize.stDeskArea.stMin.uiTop, m_stFovSize.stDeskArea.stMax.uiTop, m_stFovSize.stDeskArea.stRes.uiTop)) {
				return FALSE;
			}
			if (!g_util.IsInRangeU(uiValues[2], m_stFovSize.stDeskArea.stMin.uiWidth, m_stFovSize.stDeskArea.stMax.uiWidth, m_stFovSize.stDeskArea.stRes.uiWidth)) {
				return FALSE;
			}
			if (!g_util.IsInRangeU(uiValues[3], m_stFovSize.stDeskArea.stMin.uiHeight, m_stFovSize.stDeskArea.stMax.uiHeight, m_stFovSize.stDeskArea.stRes.uiHeight)) {
				return FALSE;
			}
			m_stFovRoiWork.stArea.uiLeft = uiValues[0];
			m_stFovRoiWork.stArea.uiTop = uiValues[1];
			m_stFovRoiWork.stArea.uiWidth = uiValues[2];
			m_stFovRoiWork.stArea.uiHeight = uiValues[3];
			break;
		default:
			return FALSE;
		}
	}
	return TRUE;
}

BOOL CDlgFov::UpdateEdit(BOOL isDisp)
{
	SetDlgItemText(IDC_STC_FOV_MESSAGE, L"");

	int		i;
	BOOL	isAllCorrect, isCcorrect;
	CString	strMessage;

	isAllCorrect = TRUE;
	for (i = 0; ; i++) {
		if (g_uiResEdtId[i] == 0) {
			break;
		}

		isCcorrect = CheckEdit(g_uiResEdtId[i]);
		if (!isCcorrect) {
			isAllCorrect = FALSE;

			if (isDisp) {
				strMessage.Format(L"%s input error", g_arrName[i]);
				SetDlgItemText(IDC_STC_FOV_MESSAGE, strMessage);
			}
		}
		GetDlgItem(g_uiResNgSignId[i])->ShowWindow((isCcorrect) ? SW_HIDE : SW_SHOW);
	}

	if (isDisp && isAllCorrect) {
		DispItem();
		DispImage();
	}
	
	return isAllCorrect;
}

void CDlgFov::DoCrop(BOOL isFire)
{
	int				iValue, iRes;
	double			dX, dY, dMag;
	CRect			rectPaint;

	GetPaintRect(rectPaint);

	if ((m_sizeImage.cx > 0) && (m_sizeImage.cy > 0)) {
		dX = (double)rectPaint.Width() / m_sizeImage.cx;
		dY = (double)rectPaint.Height() / m_sizeImage.cy;
		dMag = fmin(dX, dY);
	}
	else {
		dMag = 1.0;
	}

	m_rectCrop.left = min(m_pointCrop[0].x, m_pointCrop[1].x);
	m_rectCrop.right = max(m_pointCrop[0].x, m_pointCrop[1].x);
	m_rectCrop.top = min(m_pointCrop[0].y, m_pointCrop[1].y);
	m_rectCrop.bottom = max(m_pointCrop[0].y, m_pointCrop[1].y);

	m_rectCropCamera.left = (int)((m_rectCrop.left - rectPaint.left) / dMag) + 1;
	m_rectCropCamera.right = (int)((m_rectCrop.right - rectPaint.left) / dMag) + 1;
	m_rectCropCamera.top = (int)((m_rectCrop.top - rectPaint.top) / dMag) + 1;
	m_rectCropCamera.bottom = (int)((m_rectCrop.bottom - rectPaint.top) / dMag) + 1;

	m_rectCropCamera.left = g_util.ToRange(m_rectCropCamera.left,
		m_stFovSize.stDeskPosition.stMin.uiX,
		m_stFovSize.stDeskPosition.stMax.uiX,
		m_stFovSize.stDeskPosition.stRes.uiX);
	m_rectCropCamera.right = g_util.ToRange(m_rectCropCamera.Width(),
		m_stFovSize.stDeskSize.stMin.uiWidth,
		m_stFovSize.stDeskSize.stMax.uiWidth,
		m_stFovSize.stDeskSize.stRes.uiWidth) + m_rectCropCamera.left;
	m_rectCropCamera.top = g_util.ToRange(m_rectCropCamera.top,
		m_stFovSize.stDeskPosition.stMin.uiY,
		m_stFovSize.stDeskPosition.stMax.uiY,
		m_stFovSize.stDeskPosition.stRes.uiY);
	m_rectCropCamera.bottom = g_util.ToRange(m_rectCropCamera.Height(),
		m_stFovSize.stDeskSize.stMin.uiHeight,
		m_stFovSize.stDeskSize.stMax.uiHeight,
		m_stFovSize.stDeskSize.stRes.uiHeight) + m_rectCropCamera.top;

	if (m_rectCropCamera.right <= m_rectCropCamera.left) {
		m_rectCropCamera.right = m_rectCropCamera.left + m_stFovSize.stDeskPosition.stRes.uiX;
	}
	if (m_rectCropCamera.right - 1 > (int)m_stFovSize.stDeskSize.stMax.uiWidth) {
		m_rectCropCamera.right = m_stFovSize.stDeskSize.stMax.uiWidth + 1;
	}
	if (m_rectCropCamera.bottom <= m_rectCropCamera.top) {
		m_rectCropCamera.bottom = m_rectCropCamera.top + m_stFovSize.stDeskPosition.stRes.uiY;
	}
	if (m_rectCropCamera.bottom - 1 > (int)m_stFovSize.stDeskSize.stMax.uiHeight) {
		m_rectCropCamera.bottom = m_stFovSize.stDeskSize.stMax.uiHeight + 1;
	}

	m_rectCrop.left = (int)((m_rectCropCamera.left - 1) * dMag) + rectPaint.left;
	m_rectCrop.right = (int)((m_rectCropCamera.right - 1) * dMag) + rectPaint.left;
	m_rectCrop.top = (int)((m_rectCropCamera.top - 1) * dMag) + rectPaint.top;
	m_rectCrop.bottom = (int)((m_rectCropCamera.bottom - 1) * dMag) + rectPaint.top;

	if (!isFire) {
		return;
	}

	m_stFovRoiWork.stSize.uiWidth	= m_rectCropCamera.Width();
	m_stFovRoiWork.stSize.uiHeight	= m_rectCropCamera.Height();
	m_stFovRoiWork.stPosition.uiX	= m_rectCropCamera.left;
	m_stFovRoiWork.stPosition.uiY	= m_rectCropCamera.top;
	m_stFovRoiWork.stArea.uiLeft	= m_stFovSize.stDeskArea.stMin.uiLeft;
	m_stFovRoiWork.stArea.uiTop		= m_stFovSize.stDeskArea.stMin.uiTop;
	m_stFovRoiWork.stArea.uiWidth	= m_stFovRoiWork.stSize.uiWidth;
	m_stFovRoiWork.stArea.uiHeight	= m_stFovRoiWork.stSize.uiHeight;


	iValue = (int)m_stFovRoiWork.stSize.uiWidth;
	iRes = (int)m_stFovSize.stDeskSize.stRes.uiWidth;
	m_stFovRoiWork.stSize.uiWidth = (lx_uint32)g_util.ToRange(iValue,
		m_stFovSize.stDeskSize.stMin.uiWidth, m_stFovSize.stDeskSize.stMax.uiWidth, m_stFovSize.stDeskSize.stRes.uiWidth);

	iValue = (int)m_stFovRoiWork.stSize.uiHeight;
	iRes = (int)m_stFovSize.stDeskSize.stRes.uiHeight;
	m_stFovRoiWork.stSize.uiHeight = g_util.ToRange(iValue,
		m_stFovSize.stDeskSize.stMin.uiHeight, m_stFovSize.stDeskSize.stMax.uiHeight, m_stFovSize.stDeskSize.stRes.uiHeight);

	iValue = (int)m_stFovRoiWork.stPosition.uiX;
	iRes = (int)m_stFovSize.stDeskPosition.stRes.uiX;
	m_stFovRoiWork.stPosition.uiX = g_util.ToRange(iValue,
		m_stFovSize.stDeskPosition.stMin.uiX, m_stFovSize.stDeskPosition.stMax.uiX, m_stFovSize.stDeskPosition.stRes.uiX);

	iValue = (int)m_stFovRoiWork.stPosition.uiY;
	iRes = (int)m_stFovSize.stDeskPosition.stRes.uiY;
	m_stFovRoiWork.stPosition.uiY = g_util.ToRange(iValue,
		m_stFovSize.stDeskPosition.stMin.uiY, m_stFovSize.stDeskPosition.stMax.uiY, m_stFovSize.stDeskPosition.stRes.uiY);

	iValue = (int)m_stFovRoiWork.stArea.uiWidth;
	iRes = (int)m_stFovSize.stDeskArea.stRes.uiWidth;
	m_stFovRoiWork.stArea.uiWidth = g_util.ToRange(iValue,
		m_stFovSize.stDeskArea.stMin.uiWidth, m_stFovSize.stDeskArea.stMax.uiWidth, m_stFovSize.stDeskArea.stRes.uiWidth);

	iValue = (int)m_stFovRoiWork.stArea.uiHeight;
	iRes = (int)m_stFovSize.stDeskArea.stRes.uiHeight;
	m_stFovRoiWork.stArea.uiHeight = g_util.ToRange(iValue,
		m_stFovSize.stDeskArea.stMin.uiHeight, m_stFovSize.stDeskArea.stMax.uiHeight, m_stFovSize.stDeskArea.stRes.uiHeight);

	DispItem();
	DispImage();
}


BOOL CDlgFov::IsRoiDefault()
{
	if (m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) {
		return FALSE;
	}
	if (m_stFovSize.stFovSize != m_stFovRoi.stSize) {
		return FALSE;
	}
	return TRUE;
}

void CDlgFov::RedrawFrame(CRect& rect)
{
	CRect	rectDraw;

	rectDraw.left = rect.left;
	rectDraw.right = rect.left;
	rectDraw.top = rect.top;
	rectDraw.bottom = rect.bottom;
	rectDraw.InflateRect(1, 1);
	RedrawWindow(rectDraw);

	rectDraw.left = rect.right;
	rectDraw.right = rect.right;
	rectDraw.top = rect.top;
	rectDraw.bottom = rect.bottom;
	rectDraw.InflateRect(1, 1);
	RedrawWindow(rectDraw);

	rectDraw.left = rect.left;
	rectDraw.right = rect.right;
	rectDraw.top = rect.top;
	rectDraw.bottom = rect.top;
	rectDraw.InflateRect(1, 1);
	RedrawWindow(rectDraw);

	rectDraw.left = rect.left;
	rectDraw.right = rect.right;
	rectDraw.top = rect.bottom;
	rectDraw.bottom = rect.bottom;
	rectDraw.InflateRect(1, 1);
	RedrawWindow(rectDraw);
}

void CDlgFov::GetViewRect(CRect& rect)
{
	GetClientRect(rect);
	rect.top += DEF_FOV_CONTROL_TOP;
	rect.left += DEF_FOV_CONTROL_LEFT;
	rect.right -= 7;
	rect.bottom -= 7;
}

void CDlgFov::GetPaintRect(CRect& rect)
{
	double			dX, dY, dMag;

	GetViewRect(rect);

	if ((m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) || (m_sizeImage.cx <= 0) || (m_sizeImage.cy <= 0)) {
		return;
	}

	if (!m_bFovStretch) {
		rect.right = rect.left + m_sizeImage.cx;
		rect.bottom = rect.top + m_sizeImage.cy;
		return;
	}

	dX = (double)rect.Width() / m_sizeImage.cx;
	dY = (double)rect.Height() / m_sizeImage.cy;
	dMag = fmin(dX, dY);
	rect.right = rect.left + (int)(m_sizeImage.cx * dMag);
	rect.bottom = rect.top + (int)(m_sizeImage.cy * dMag);
}


IMPLEMENT_DYNAMIC(CDlgFov, CDialog)

CDlgFov::CDlgFov(CWnd* pParent /*=NULL*/)
	: CDialog(CDlgFov::IDD, pParent)
{
	m_uiCameraHandle = 0;
	m_isOpened = FALSE;

	m_hbr = NULL;

	memset(&m_stTable, NULL, sizeof(m_stTable));
	memset(&m_sizeImage, 0x00, sizeof(m_sizeImage));

	memset(&m_stFovSize, 0x00, sizeof(m_stFovSize));
	memset(&m_stFovRoi, 0x00, sizeof(m_stFovRoi));

	m_stFovSize.uiFovType = CAM_CMD_FOV_TYPE_OFF;

	m_bFovFreeRoi = FALSE;
	m_bFovPaintDesc = TRUE;
	m_bFovStretch = TRUE;

	m_bWaitImage = FALSE;

	m_isCrop = FALSE;
}

CDlgFov::~CDlgFov()
{
}

void CDlgFov::DoDataExchange(CDataExchange* pDX)
{
	CDialog::DoDataExchange(pDX);
}


BEGIN_MESSAGE_MAP(CDlgFov, CDialog)
	ON_WM_DESTROY()
	ON_WM_SIZE()
	ON_WM_GETMINMAXINFO()
	ON_WM_PAINT()
	ON_WM_CTLCOLOR()
	ON_WM_ERASEBKGND()
	ON_WM_LBUTTONDOWN()
	ON_WM_LBUTTONUP()
	ON_WM_RBUTTONDOWN()
	ON_WM_MOUSEMOVE()
	ON_CBN_SELCHANGE(IDC_CMB_FOV_TYPE, &CDlgFov::OnCbnSelchangeCmbFovType)
	ON_BN_CLICKED(IDC_BTN_FOV_APPLY, &CDlgFov::OnBnClickedBtnFovApply)
	ON_BN_CLICKED(IDC_CHK_FOV_FREE, &CDlgFov::OnBnClickedChkFovFree)
	ON_BN_CLICKED(IDC_CHK_FOV_STRETCH, &CDlgFov::OnBnClickedChkFovStretch)
	ON_BN_CLICKED(IDC_CHK_FOV_PAINT_DESC, &CDlgFov::OnBnClickedChkFovPaintDesc)
	ON_EN_KILLFOCUS(IDC_EDT_FOV_ROISIZE, &CDlgFov::OnEnKillfocusEdtFovRoisize)
	ON_EN_KILLFOCUS(IDC_EDT_FOV_ROIPOSITION, &CDlgFov::OnEnKillfocusEdtFovRoiposition)
	ON_EN_KILLFOCUS(IDC_EDT_FOV_METERINGAREA, &CDlgFov::OnEnKillfocusEdtFovMeteringarea)
	ON_MESSAGE(WM_USER_CHANGEMODE, OnUserChangeMode)
END_MESSAGE_MAP()

// CDlgFov message handler

BOOL CDlgFov::OnInitDialog()
{
	CDialog::OnInitDialog();

	CButton*	btn;
	CComboBox*	cmb;

	GetWindowRect(m_rectWindow);

	g_util.MakeDarkColor(RGB(228, 232, 168), m_colBack, 24);
	m_hbr = CreateSolidBrush(m_colBack);

	m_fontPaint.CreateFont(DEF_FONT_PAINT_HEIGHT,
		0,
		0,
		0,
		FW_BOLD,//FW_BOLD,			// Bold : OFF
		0,							// Italic : OFF
		0,							// Under line : OFF
		0,							// Cancellation line : OFF
		DEFAULT_CHARSET,
		OUT_DEFAULT_PRECIS,
		CLIP_DEFAULT_PRECIS,
		DEFAULT_QUALITY,
		DEFAULT_PITCH | FF_DONTCARE,
		DEF_FONT_PAINT_NAME);

	btn = (CButton*)GetDlgItem(IDC_CHK_FOV_STRETCH);
	btn->SetCheck((m_bFovStretch) ? 1 : 0);
	btn->GetWindowPlacement(&m_placeStretch);

	btn = (CButton*)GetDlgItem(IDC_CHK_FOV_PAINT_DESC);
	btn->SetCheck((m_bFovPaintDesc) ? 1 : 0);
	btn->GetWindowPlacement(&m_placePaintDesc);

	cmb = (CComboBox*)GetDlgItem(IDC_CMB_FOV_TYPE);
	cmb->AddString(L"OFF");
	cmb->AddString(L"Full");
	cmb->AddString(L"HD");
	cmb->AddString(L"25 Phi");
	cmb->AddString(L"22 Phi");
	cmb->AddString(L"16 Phi");
	cmb->SetCurSel(m_stFovSize.uiFovType);

	DispItem();
	UpdateEdit(FALSE);

	m_isOpened = TRUE;

	return TRUE;
}

void CDlgFov::OnDestroy()
{
	CDialog::OnDestroy();

	ClearImage();

	m_fontPaint.DeleteObject();

	if ( m_hbr ) {
		DeleteObject(m_hbr);
		m_hbr = NULL;
	}
}

void CDlgFov::OnSize(UINT nType, int cx, int cy)
{
	CDialog::OnSize(nType, cx, cy);

	//	Window is not opened yet
	if (!m_isOpened) {
		return;
	}

	int					w, h;
	WINDOWPLACEMENT		place;
	CRect				rect;
	CWnd*				pWnd;

	GetWindowRect(rect);
	w = rect.Width() - m_rectWindow.Width();
	h = rect.Height() - m_rectWindow.Height();

	pWnd = GetDlgItem(IDC_CHK_FOV_STRETCH);
	place = m_placeStretch;
	place.rcNormalPosition.left += w;
	place.rcNormalPosition.right += w;
	pWnd->SetWindowPlacement(&place);

	pWnd = GetDlgItem(IDC_CHK_FOV_PAINT_DESC);
	place = m_placePaintDesc;
	place.rcNormalPosition.left += w;
	place.rcNormalPosition.right += w;
	pWnd->SetWindowPlacement(&place);

	RedrawWindow();
}

void CDlgFov::OnGetMinMaxInfo(MINMAXINFO* lpMMI)
{
	lpMMI->ptMinTrackSize.x = m_rectWindow.Width();
	lpMMI->ptMinTrackSize.y = m_rectWindow.Height();

	CDialog::OnGetMinMaxInfo(lpMMI);
}

void CDlgFov::OnPaint()
{
	CPaintDC dc(this); // device context for painting

	lx_int32		nRet;
	double			dX, dY, dMag;
	COLORREF		col;
	CRect			rectClient, rectPaint, rectView, rectWork;
	CString			strText;

	GetClientRect(rectClient);
	GetPaintRect(rectPaint);
	GetViewRect(rectView);

	//	DrawBack
	//		left
	rectWork.SetRect(rectClient.left, rectClient.top, rectView.left, rectClient.bottom);
	dc.FillSolidRect(&rectWork, m_colBack);
	//		right
	rectWork.SetRect(rectView.right, rectClient.top, rectClient.right, rectClient.bottom);
	dc.FillSolidRect(&rectWork, m_colBack);
	//		top
	rectWork.SetRect(rectView.left, rectClient.top, rectView.right, rectView.top);
	dc.FillSolidRect(&rectWork, m_colBack);
	//		bottom
	rectWork.SetRect(rectView.left, rectView.bottom, rectView.right, rectClient.bottom);
	dc.FillSolidRect(&rectWork, m_colBack);

	g_util.MakeLightColor(m_colBack, col);
	dc.FillSolidRect(&rectView, col);

	if (m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) {
		return;
	}

	if (!m_stTable.bCreated || (m_sizeImage.cx <= 0) || (m_sizeImage.cy <= 0)) {
		strText = L"(( No image ))";
		g_util.DrawTextCenter(dc, rectPaint, strText, COLOR_VIOLET);
	}
	else {
		::SetStretchBltMode(dc.m_hDC, COLORONCOLOR);
		nRet = ::StretchDIBits(dc.m_hDC,
			rectPaint.left,
			rectPaint.top,
			rectPaint.Width(),
			rectPaint.Height(),
			0,
			0,
			m_sizeImage.cx,
			m_sizeImage.cy,
			m_stTable.pImage,
			m_stTable.pBmiPaint,
			DIB_RGB_COLORS,
			SRCCOPY);
	}

	if (m_bFovStretch && (m_sizeImage.cx > 0) && (m_sizeImage.cy > 0)) {
		dX = (double)rectPaint.Width() / m_sizeImage.cx;
		dY = (double)rectPaint.Height() / m_sizeImage.cy;
		dMag = fmin(dX, dY);
	}
	else {
		dMag = 1.0;
	}

	//	Draw Roi frame
	if (m_stFovRoiWork.stSize.uiWidth > 0 && m_stFovRoiWork.stSize.uiHeight >= 0) {
		rectWork.left = rectPaint.left + (int)((m_stFovRoiWork.stPosition.uiX - 1) * dMag);
		rectWork.top = rectPaint.top + (int)((m_stFovRoiWork.stPosition.uiY - 1) * dMag);
		rectWork.right = (int)(rectWork.left + m_stFovRoiWork.stSize.uiWidth * dMag);
		rectWork.bottom = (int)(rectWork.top + m_stFovRoiWork.stSize.uiHeight * dMag);

		rectWork.InflateRect(1, 1);
		g_util.DrawFrame(dc, rectWork, PS_SOLID, COLOR_SKY, 1);

		rectWork.InflateRect(1, 1);
		g_util.DrawFrame(dc, rectWork, PS_SOLID, COLOR_SEA, 1);
	}

	//	Draw MeteringArea frame (Dot line)
	if (m_stFovRoiWork.stArea.uiWidth > 0 && m_stFovRoiWork.stArea.uiHeight >= 0) {
		rectWork.left = rectPaint.left + (int)(((m_stFovRoiWork.stPosition.uiX - 1) + (m_stFovRoiWork.stArea.uiLeft - 1)) * dMag);
		rectWork.top = rectPaint.top + (int)(((m_stFovRoiWork.stPosition.uiY - 1) + (m_stFovRoiWork.stArea.uiTop - 1)) * dMag);
		rectWork.right = (int)(rectWork.left + m_stFovRoiWork.stArea.uiWidth * dMag);
		rectWork.bottom = (int)(rectWork.top + m_stFovRoiWork.stArea.uiHeight * dMag);

		rectWork.InflateRect(1, 1);
		g_util.DrawFrame(dc, rectWork, PS_DOT, COLOR_HISUI, 1);
	}

	if (m_isCrop) {
		rectWork = m_rectCrop;
		if (rectWork.right > rectWork.left && rectWork.bottom > rectWork.top) {
			g_util.DrawFrame(dc, rectWork, PS_DOT, COLOR_BLUE, 1);
		}
	}

	if (m_stTable.bCreated && (m_sizeImage.cx > 0) && (m_sizeImage.cy > 0)) {
		col = COLOR_BLUE;
		PaintDescText(dc, rectView, col);
	}
}

HBRUSH CDlgFov::OnCtlColor(CDC* pDC, CWnd* pWnd, UINT nCtlColor)
{
	HBRUSH hbr = CDialog::OnCtlColor(pDC, pWnd, nCtlColor);
	if (m_hbr) {
		if (pWnd->GetDlgCtrlID() == IDC_CHK_FOV_FREE) {
			pDC->SetBkMode(TRANSPARENT);
			hbr = m_hbr;
		}
		if (nCtlColor == CTLCOLOR_STATIC || nCtlColor == CTLCOLOR_BTN) {
			pDC->SetBkMode(TRANSPARENT);
			hbr = m_hbr;
		}
	}

	return hbr;
}

BOOL CDlgFov::OnEraseBkgnd(CDC* pDC)
{
	//return CDialog::OnEraseBkgnd(pDC);
	return TRUE;
}

void CDlgFov::OnLButtonDown(UINT nFlags, CPoint point)
{
	CRect	rect;
	rect.SetRectEmpty();
	GetPaintRect(rect);
	if (rect.PtInRect(point)) {
		if (m_stFovSize.uiFovType != CAM_CMD_FOV_TYPE_OFF) {
			SetCapture();
			m_pointCrop[0] = point;
			m_pointCrop[1] = point;
			DoCrop(FALSE);
			m_isCrop = TRUE;
			RedrawFrame(m_rectCrop);
		}
	}
	CDialog::OnLButtonDown(nFlags, point);
}

void CDlgFov::OnLButtonUp(UINT nFlags, CPoint point)
{
	if (GetCapture() == this) {
		ReleaseCapture();
		if (m_isCrop) {
			DoCrop(TRUE);
			m_isCrop = FALSE;
			RedrawFrame(m_rectCrop);
		}
	}
	CDialog::OnLButtonUp(nFlags, point);
}

void CDlgFov::OnRButtonDown(UINT nFlags, CPoint point)
{
	if (GetCapture() == this) {
		if (m_isCrop) {
			ReleaseCapture();
			m_isCrop = FALSE;
			RedrawFrame(m_rectCrop);
		}
	}
	CDialog::OnRButtonDown(nFlags, point);
}

void CDlgFov::OnMouseMove(UINT nFlags, CPoint point)
{
	if (GetCapture() == this) {
		if (m_isCrop) {
			if (m_pointCrop[1] != point) {
				CRect rectBef;
				rectBef = m_rectCrop;
				m_pointCrop[1] = point;
				DoCrop(FALSE);
				RedrawFrame(rectBef);
				RedrawFrame(m_rectCrop);
			}
		}
	}
	CDialog::OnMouseMove(nFlags, point);
}



void CDlgFov::OnCbnSelchangeCmbFovType()
{
	lx_result			lResult = LX_OK;
	int					sel;
	CString				strCommand, strMessage;
	CRect				rect;
	CComboBox*			cmb;
	CAM_CMD_FovSize		stFovSize;

	cmb = (CComboBox*)GetDlgItem(IDC_CMB_FOV_TYPE);
	sel = cmb->GetCurSel();
	if (sel < 0) {
		return;
	}

	stFovSize.uiFovType = sel;
	stFovSize.bFreeRoi = (m_bFovFreeRoi) ? true : false;

	strCommand = CAM_CMD_FOV_SIZE;
	lResult = CAM_Command(m_uiCameraHandle, strCommand, &stFovSize);
	if (lResult != LX_OK) {
		strMessage.Format(L"Set type error(%d)", lResult);
		SetDlgItemText(IDC_STC_FOV_MESSAGE, strMessage);
		cmb->SetCurSel(m_stFovSize.uiFovType);
		return;
	}
	strMessage.Format(L"Set type OK");
	SetDlgItemText(IDC_STC_FOV_MESSAGE, strMessage);

	m_stFovSize.uiFovType = CAM_CMD_FOV_TYPE_OFF;
	ClearImage();
	RedrawWindow();

	m_stFovSize = stFovSize;

	m_bWaitImage = TRUE;
	PostMessage(WM_USER_CHANGEMODE);
}

void CDlgFov::OnBnClickedBtnFovApply()
{
	lx_result			lResult = LX_OK;
	int					i;
	CString				strCommand, strMessage;

	if (m_stFovSize.uiFovType == CAM_CMD_FOV_TYPE_OFF) {
		return;
	}
		
	for (i = 0; ; i++) {
		if (g_uiResNgSignId[i] == 0) {
			break;
		}
		if (GetDlgItem(g_uiResNgSignId[i])->IsWindowVisible()) {
			strMessage.Format(L"Any parameter is incorrect.");
			SetDlgItemText(IDC_STC_FOV_MESSAGE, strMessage);
			return;
		}
	}

	strCommand = CAM_CMD_FOV_ROI;
	lResult = CAM_Command(m_uiCameraHandle, strCommand, &m_stFovRoiWork);
	if (lResult != LX_OK) {
		strMessage.Format(L"Set parameter error(%d)", lResult);
		SetDlgItemText(IDC_STC_FOV_MESSAGE, strMessage);
		return;
	}
	strMessage.Format(L"Set parameter OK", strCommand);
	SetDlgItemText(IDC_STC_FOV_MESSAGE, strMessage);

	m_stFovRoi = m_stFovRoiWork;
}

void CDlgFov::OnBnClickedChkFovFree()
{
	SetDlgItemText(IDC_STC_FOV_MESSAGE, L"");
	m_bFovFreeRoi = (((CButton*)GetDlgItem(IDC_CHK_FOV_FREE))->GetCheck() == 1) ? true : false;
}

void CDlgFov::OnBnClickedChkFovStretch()
{
	SetDlgItemText(IDC_STC_FOV_MESSAGE, L"");
	m_bFovStretch = (((CButton*)GetDlgItem(IDC_CHK_FOV_STRETCH))->GetCheck() == 1) ? TRUE : FALSE;
	if (m_stFovSize.uiFovType != CAM_CMD_FOV_TYPE_OFF) {
		CRect		rectView;
		GetViewRect(rectView);
		RedrawWindow(rectView);
	}

}

void CDlgFov::OnBnClickedChkFovPaintDesc()
{
	SetDlgItemText(IDC_STC_FOV_MESSAGE, L"");
	m_bFovPaintDesc = (((CButton*)GetDlgItem(IDC_CHK_FOV_PAINT_DESC))->GetCheck() == 1) ? TRUE : FALSE;
	if (m_stFovSize.uiFovType != CAM_CMD_FOV_TYPE_OFF) {
		RedrawWindow();
	}
}

void CDlgFov::OnEnKillfocusEdtFovRoisize()
{
	UpdateEdit(TRUE);
}

void CDlgFov::OnEnKillfocusEdtFovRoiposition()
{
	UpdateEdit(TRUE);
}

void CDlgFov::OnEnKillfocusEdtFovMeteringarea()
{
	UpdateEdit(TRUE);
}


////	User message handler

LRESULT CDlgFov::OnUserChangeMode(WPARAM wp, LPARAM lp)
{
	m_stFovRoiWork.stSize = m_stFovSize.stDeskSize.stDef;
	m_stFovRoiWork.stPosition = m_stFovSize.stDeskPosition.stDef;
	m_stFovRoiWork.stArea = m_stFovSize.stDeskArea.stDef;
	m_stFovRoi = m_stFovRoiWork;
	m_sizeImage.SetSize(m_stFovSize.stFovSize.uiWidth, m_stFovSize.stFovSize.uiHeight);

	DispItem();
	DispImage();

	m_pParent->PostMessage(WM_USER_CAPTURE);
	return 0;
}
