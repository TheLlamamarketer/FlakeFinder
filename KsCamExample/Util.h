#pragma once

class CUtil
{
public:
	CUtil(void);
	virtual ~CUtil(void);

	DWORD GetTickCountQuality();
	double GetTickUsec();
	lx_wchar* ConvFeatureIdToName(const lx_uint32 uiFeatureId);
	lx_int32 ToRange(lx_int32 target, lx_int32 min, lx_int32 max, lx_int32 pitch = 1);
	lx_uint32 ToRangeU(lx_uint32 target, lx_uint32 min, lx_uint32 max, lx_uint32 pitch = 1);
	BOOL IsInRange(lx_int32 target, lx_int32 min, lx_int32 max, lx_int32 pitch=1);
	BOOL IsInRangeU(lx_uint32 target, lx_uint32 min, lx_uint32 max, lx_uint32 pitch=1);
	BOOL IsInRange(lx_int32 iTarget, CAM_FeatureDescRange& stRange);
	BOOL IsInRangeU(lx_uint32 uiTarget, CAM_FeatureDescRange& stRange);
	BOOL IsInRangeFloat(float target, float min, float max);
	BOOL CheckValidColumn(lx_uint32 uiValue, lx_uint32 uiColumn=3);
	lx_uint32 AdjustValidColumn(lx_uint32 uiValue, lx_uint32 uiColumn = 3, lx_uint32 uiMin = 100, lx_uint32 uiPitch = 100);
	void ColorParse(COLORREF col, int rgb[3]);
	void MakeDarkColor(COLORREF col, COLORREF& colDark, int iBase=16);
	void MakeLightColor(COLORREF col, COLORREF& colLight, int iBase = 16);
	int ParseUint32Value(CString& strText, lx_uint32* pValue, const lx_uint32 uiCapacity);
	int ParseUint32Value(LPCTSTR szText, lx_uint32* pValue, const lx_uint32 uiCapacity);
	void DrawTextCenter(CDC& dc, CRect& rect, CString strText, COLORREF colText);
	void DrawTextLeft(CDC& dc, CRect& rect, CString strText, COLORREF colText);
	void DrawLine(CDC& dc, CPoint point[], int num, int pentype, COLORREF colLine, int iWide);
	void DrawFrame(CDC& dc, CRect rect, int pentype, COLORREF colLine, int iWide);
};

class CCamCriticalSection
{
public:
	void Lock() { ::EnterCriticalSection(&m_sec); }
	void Unlock() { ::LeaveCriticalSection(&m_sec); }
	CCamCriticalSection() { ::InitializeCriticalSection(&m_sec); }
	~CCamCriticalSection() { ::DeleteCriticalSection(&m_sec); }
	CRITICAL_SECTION m_sec;
};
