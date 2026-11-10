#include "StdAfx.h"
#include "Util.h"

CUtil::CUtil(void)
{
}

CUtil::~CUtil(void)
{
}

DWORD CUtil::GetTickCountQuality()
{
	DWORD			dwTick;
	LARGE_INTEGER	li_freq, li_count;

	if ( QueryPerformanceFrequency(&li_freq) ) {
		QueryPerformanceCounter(&li_count);
		dwTick = (DWORD)(li_count.QuadPart * (DEF_UNIT / li_freq.QuadPart));
	}
	else {
		dwTick = GetTickCount();
		dwTick *= 1000;
	}

	return dwTick;
}

//	return double : [sec . msec usec]
double CUtil::GetTickUsec()
{
	double			dTick;
	LARGE_INTEGER	li_freq, li_count;
	if ( QueryPerformanceFrequency(&li_freq) ) {
		QueryPerformanceCounter(&li_count);
		dTick = li_count.QuadPart * (DEF_UNIT / li_freq.QuadPart) / DEF_UNIT;
	}
	else {
		dTick = (double)GetTickCount64() / 1000.0;
	}
	return dTick;
}

lx_wchar* CUtil::ConvFeatureIdToName(const lx_uint32 uiFeatureId)
{
	lx_wchar*		pwszName;
	lx_uint32		i;

	for ( i=0; ; i++ ) {
		if ( stFeatureNameRef[i].uiFeatureId == eUnknown ) {
			break;
		}
		if ( stFeatureNameRef[i].uiFeatureId == uiFeatureId ) {
			break;
		}
	}
	pwszName = (lx_wchar*)stFeatureNameRef[i].wszName;
	return pwszName;
}

//	関数名	：	ToRange
//	概要　	：	int値を範囲内に調整します。
//	引数	：	IN lx_int32 target	：	元の値
//				IN lx_int32 min		：	最低値
//				IN lx_int32 max		：	最大値
//				IN lx_int32 pitch	：	ピッチ
//	戻り値	：	lx_int32	：	調整後の値
lx_int32 CUtil::ToRange(IN lx_int32 target, IN lx_int32 min, IN lx_int32 max, IN lx_int32 pitch/*=1*/)
{
	lx_int32	rest;

	if (target < min)		return min;
	if (target > max)		return max;
	if (pitch > 1) {
		rest = (target - min) % pitch;
		if (rest != 0) {
			target -= rest;
			if (target < min)		return min;
		}
	}
	return target;
}

//	関数名	：	ToRangeU
//	概要　	：	unsigned int値を範囲内に調整します。
//	引数	：	IN lx_uint32 target	：	元の値
//				IN lx_uint32 min	：	最低値
//				IN lx_uint32 max	：	最大値
//				IN lx_uint32 pitch	：	ピッチ
//	戻り値	：	lx_uint32	：	調整後の値
lx_uint32 CUtil::ToRangeU(IN lx_uint32 target, IN lx_uint32 min, IN lx_uint32 max, IN lx_uint32 pitch/*=1*/)
{
	lx_uint32	rest;

	if (target < min)		return min;
	if (target > max)		return max;
	if (pitch > 1) {
		rest = (target - min) % pitch;
		if (rest != 0) {
			target -= rest;
			if (target < min)		return min;
		}
	}
	return target;
}

BOOL CUtil::IsInRange(lx_int32 target, lx_int32 min, lx_int32 max, lx_int32 pitch/*=1*/)
{
	if ( target < min ) {
		return FALSE;
	}
	if ( target > max ) {
		return FALSE;
	}
	if ( pitch != 0 && pitch != 1 && ((target - min) % pitch) != 0 ) {
		return FALSE;
	}
	return TRUE;
}

BOOL CUtil::IsInRangeU(lx_uint32 target, lx_uint32 min, lx_uint32 max, lx_uint32 pitch/*=1*/)
{
	if ( target < min )		return FALSE;
	if ( target > max )		return FALSE;
	if ( pitch != 0 && pitch != 1 && ((target - min) % pitch) != 0 )	return FALSE;
	return TRUE;
}

BOOL CUtil::IsInRange(lx_int32 iTarget, CAM_FeatureDescRange& stRange)
{
	return IsInRange(iTarget, stRange.stMin.i32Value, stRange.stMax.i32Value, stRange.stRes.i32Value);
}

BOOL CUtil::IsInRangeU(lx_uint32 uiTarget, CAM_FeatureDescRange& stRange)
{
	return IsInRangeU(uiTarget, stRange.stMin.ui32Value, stRange.stMax.ui32Value, stRange.stRes.ui32Value);
}

BOOL CUtil::CheckValidColumn(lx_uint32 uiValue, lx_uint32 uiColumn)
{
	lx_uint32	len;
	CString		strValue;
	strValue.Format(L"%d", uiValue);
	len = (lx_uint32)strValue.GetLength();
	if (len < uiColumn) {
		return FALSE;
	}
	strValue.TrimRight(L'0');
	len = (lx_uint32)strValue.GetLength();
	if (len > uiColumn) {
		return FALSE;
	}
	return TRUE;
}

lx_uint32 CUtil::AdjustValidColumn(lx_uint32 uiValue, lx_uint32 uiColumn, lx_uint32 uiMin, lx_uint32 uiPitch)
{
	lx_uint32	len, i, val, mag;
	CString		strValue;

	if (uiValue < uiMin) {
		return uiMin;
	}

	strValue.Format(L"%u", uiValue);
	len = (lx_uint32)strValue.GetLength();
	strValue = strValue.Left(uiColumn);
	val = _wtoi(strValue);
	mag = 1;
	for (i = 0; i < len - uiColumn; i++) {
		mag *= 10;
	}
	if (mag > 1) {
		val *= mag;
	}

	if (uiPitch > 1) {
		val = val / uiPitch * uiPitch;
	}
	return val;
}

void CUtil::ColorParse(COLORREF col, int rgb[3])
{
	DWORD	dwCol = (DWORD)col;

	rgb[0] = dwCol & 0xFF;				//	赤	R
	rgb[1] = (dwCol >> 8) & 0xFF;		//	緑	G
	rgb[2] = (dwCol >> 16) & 0xFF;		//	青	B
}

//	iBase : range 1 - 32
void CUtil::MakeDarkColor(COLORREF col, COLORREF& colDark, int iBase)
{
	int		i, rgb[3];

	ColorParse(col, rgb);
	for( i=0; i<3; i++ ) {
		if ( rgb[i] >= 128 ) {
			rgb[i] -= (iBase * 2);
		}
		else if ( rgb[i] >= iBase ) {
			rgb[i] -= iBase;
		}
	}
	colDark = RGB(rgb[0], rgb[1], rgb[2]);
}

//	iBase : range 1 - 32
void CUtil::MakeLightColor(COLORREF col, COLORREF& colLight, int iBase)
{
	int		i, rgb[3];

	ColorParse(col, rgb);
	for (i = 0; i<3; i++) {
		if (rgb[i] <= 128) {
			rgb[i] += (iBase * 2);
		}
		else if (rgb[i] <= 255 - iBase) {
			rgb[i] += iBase;
		}
	}
	colLight = RGB(rgb[0], rgb[1], rgb[2]);
}

//	関数名	：	ParseInt32Value
//	概要　	：	カンマ区切りの文字列をパースします。
//	引数	：	IN CString& strText				：	文字列
//				OUT lx_uint32* pValue			：	パース後の格納エリア
//				IN const lx_uint32 uiCapacity	：	パース後の格納エリアの保存最大数
//	戻り値	：	int	：	保存数
int CUtil::ParseUint32Value(IN CString& strText, OUT lx_uint32* pValue, IN const lx_uint32 uiCapacity)
{
	CString strValue(strText);
	lx_uint32 i = 0;
	int iFind = -1;
	while ((iFind = strValue.Find(_T(","))) != -1) {
		pValue[i] = (lx_uint32)_ttol(strValue.Left(iFind));
		strValue = strValue.Right(strValue.GetLength() - iFind - 1);
		i++;
		if (i == uiCapacity)
			break;
	}
	if (i < uiCapacity) {
		pValue[i] = (lx_uint32)_ttol(strValue);
		i++;
	}
	return i;
}

//	関数名	：	ParseUint32Value
//	概要　	：	カンマ区切りの文字列をパースします。
//	引数	：	IN LPCTSTR szText				：	文字列
//				OUT lx_uint32* pValue			：	パース後の格納エリア
//				IN const lx_uint32 uiCapacity	：	パース後の格納エリアの保存最大数
//	戻り値	：	int	：	保存数
int CUtil::ParseUint32Value(IN LPCTSTR szText, OUT lx_uint32* pValue, IN const lx_uint32 uiCapacity)
{
	CString strValue(szText);
	return ParseUint32Value(strValue, pValue, uiCapacity);
}

void CUtil::DrawTextCenter(CDC& dc, CRect& rect, CString strText, COLORREF colText)
{
	int				len;
	CSize			sizeText;

	len = strText.GetLength();
	if (len <= 0) {
		return;
	}

	sizeText = dc.GetOutputTextExtent(strText);
	SetBkMode(dc.m_hDC, TRANSPARENT);
	SetTextColor(dc.m_hDC, colText);
	TextOut(dc.m_hDC,
		rect.left + (rect.Width() / 2) - (sizeText.cx / 2),
		rect.top + (rect.Height() / 2) - (sizeText.cy / 2),
		strText,
		len);
}

void CUtil::DrawTextLeft(CDC& dc, CRect& rect, CString strText, COLORREF colText)
{
	int				len;
	CSize			sizeText;

	len = strText.GetLength();
	if (len <= 0) {
		return;
	}

	sizeText = dc.GetOutputTextExtent(strText);
	SetBkMode(dc.m_hDC, TRANSPARENT);
	SetTextColor(dc.m_hDC, colText);
	TextOut(dc.m_hDC, rect.left, rect.top, strText, len);
}

void CUtil::DrawLine(CDC& dc, CPoint point[], int num, int pentype, COLORREF colLine, int iWide)
{
	int			i;
	CPen		oPen, *oldPen;

	oPen.CreatePen(pentype, iWide, colLine);
	oldPen = dc.SelectObject(&oPen);
	dc.MoveTo(point[0].x, point[0].y);
	for (i = 1; i<num; i++) {
		dc.LineTo(point[i].x, point[i].y);
	}
	dc.SelectObject(oldPen);
	oPen.DeleteObject();
}

void CUtil::DrawFrame(CDC& dc, CRect rect, int pentype, COLORREF colLine, int iWide)
{
	CPoint		point[5];

	point[0].SetPoint(rect.left, rect.top);
	point[1].SetPoint(rect.right - 1, rect.top);
	point[2].SetPoint(rect.right - 1, rect.bottom - 1);
	point[3].SetPoint(rect.left, rect.bottom - 1);
	point[4].SetPoint(rect.left, rect.top);
	DrawLine(dc, point, 5, pentype, colLine, iWide);
}
