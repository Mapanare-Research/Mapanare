#include <windows.h>
#include <shellapi.h>
#include <stdint.h>
#include <stdlib.h>
#include <wchar.h>

typedef int64_t Int;
extern Int vela_start(void), vela_draw(Int width, Int height), vela_action(Int action);

typedef struct { HWND window; COLORREF bg, ink; int text_size; } Widget;
typedef struct { POINT points[3]; COLORREF shade; } Sail;
static HWND frame, documents[2];
static Widget widgets[64];
static Sail sails[16];
static Int slots[32];
static HBRUSH edit_brush;
static HFONT edit_font;
static COLORREF backdrop, edit_bg, edit_ink;
static int widget_count, sail_count, needs_background, scale_dpi = 96;

static int px(Int n) { return MulDiv((int)n, scale_dpi, 96); }
static COLORREF rgb(Int n) { return RGB(n >> 16, n >> 8, n); }
static HFONT font_at(int size) {
    return CreateFontW(-px(size),0,0,0,size >= 17 ? FW_SEMIBOLD : FW_NORMAL,0,0,0,
        DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH,L"Segoe UI");
}
static wchar_t *wide(const char *bytes, Int length) {
    if (length < 0 || length > INT_MAX) return NULL;
    int count = MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,bytes,(int)length,NULL,0);
    if (length && !count) return NULL;
    wchar_t *str = calloc((size_t)count + 1,sizeof *str);
    if (str && count) MultiByteToWideChar(CP_UTF8,0,bytes,(int)length,str,count);
    return str;
}
Int read_slot(Int key) { return key >= 0 && key < 32 ? slots[key] : 0; }
// This host opens external apps in the system browser (capability slot 20 is zero).
Int host_describe_app(Int id, Int role, const char *title, Int title_len, const char *binary, Int binary_len,
                      const char *wm_class, Int class_len, const char *url, Int url_len) {
    (void)id; (void)role; (void)title; (void)title_len; (void)binary; (void)binary_len;
    (void)wm_class; (void)class_len; (void)url; (void)url_len;
    return 0;
}
Int app_surface(Int id, Int x, Int y, Int w, Int h) {
    (void)id; (void)x; (void)y; (void)w; (void)h; return 0;
}
Int write_slot(Int key, Int value) { if (key >= 0 && key < 32) slots[key] = value; return 0; }
Int host_open_url(const char *bytes, Int length) {
    wchar_t *url = wide(bytes,length);
    if (url && wcsncmp(url,L"http://127.0.0.1:",17) == 0)
        ShellExecuteW(frame,L"open",url,NULL,NULL,SW_SHOWNORMAL);
    free(url);
    return 0;
}
Int host_element(Int id, Int x, Int y, Int w, Int h, Int bg, Int fg, Int size, const char *bytes, Int length) {
    if (needs_background && !id && !size && x == 0 && y == 0) {
        needs_background = 0;
        backdrop = rgb(bg);
        return 0;
    }
    if (widget_count >= (int)(sizeof widgets / sizeof *widgets)) return 0;
    wchar_t *caption = wide(bytes,length);
    Widget *item = &widgets[widget_count++];
    item->bg = bg < 0 ? CLR_INVALID : rgb(bg);
    item->ink = rgb(fg);
    item->text_size = (int)size;
    item->window = CreateWindowExW(0,id ? L"BUTTON" : L"STATIC",caption ? caption : L"",
        WS_CHILD | (id ? WS_TABSTOP | BS_OWNERDRAW : SS_OWNERDRAW),
        px(x),px(y),px(w),px(h),frame,(HMENU)(INT_PTR)id,GetModuleHandleW(NULL),NULL);
    free(caption);
    if (item->window) {
        SetWindowLongPtrW(item->window,GWLP_USERDATA,(LONG_PTR)item);
        SetWindowPos(item->window,HWND_TOP,0,0,0,0,SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE|SWP_SHOWWINDOW);
    }
    return 0;
}
Int sail(Int x1, Int y1, Int x2, Int y2, Int x3, Int y3, Int color) {
    if (sail_count < (int)(sizeof sails / sizeof *sails)) {
        Sail shape = {{{px(x1),px(y1)},{px(x2),px(y2)},{px(x3),px(y3)}},rgb(color)};
        sails[sail_count++] = shape;
    }
    return 0;
}
Int editor(Int doc, Int x, Int y, Int w, Int h, Int bg, Int ink) {
    if (doc < 0 || doc > 1) return 0;
    HWND *edit = &documents[doc];
    if (!*edit) {
        *edit = CreateWindowExW(0,L"EDIT",L"",WS_CHILD|WS_TABSTOP|ES_MULTILINE|ES_AUTOVSCROLL|ES_WANTRETURN|WS_VSCROLL,
            0,0,0,0,frame,(HMENU)(INT_PTR)(100+doc),GetModuleHandleW(NULL),NULL);
        SendMessageW(*edit,WM_SETFONT,(WPARAM)edit_font,FALSE);
        SendMessageW(*edit,EM_SETLIMITTEXT,0,0);
        SendMessageW(*edit,EM_SETMARGINS,EC_LEFTMARGIN|EC_RIGHTMARGIN,MAKELPARAM(px(12),px(12)));
    }
    edit_bg=rgb(bg); edit_ink=rgb(ink);
    if (edit_brush) DeleteObject(edit_brush);
    edit_brush=CreateSolidBrush(edit_bg);
    SetWindowPos(*edit,HWND_TOP,px(x),px(y),px(w),px(h),SWP_NOACTIVATE|SWP_SHOWWINDOW);
    return 0;
}

static void render(void) {
    HWND focused=GetFocus();
    int focus_id=focused && focused != frame ? GetDlgCtrlID(focused) : 0;
    for (int i=0;i<widget_count;i++) DestroyWindow(widgets[i].window);
    for (int i=0;i<2;i++) if (documents[i]) ShowWindow(documents[i],SW_HIDE);
    widget_count=0; sail_count=0; needs_background=1;
    RECT r;
    GetClientRect(frame,&r);
    vela_draw(MulDiv(r.right,96,scale_dpi),MulDiv(r.bottom,96,scale_dpi));
    HWND next=focus_id > 0 ? GetDlgItem(frame,focus_id) : NULL;
    if (next && IsWindowVisible(next)) SetFocus(next);
    else if (focus_id > 0) SetFocus(GetDlgItem(frame,1));
    RedrawWindow(frame,NULL,NULL,RDW_INVALIDATE|RDW_ALLCHILDREN|RDW_UPDATENOW);
}
static void draw_control(DRAWITEMSTRUCT *draw) {
    Widget *item = (Widget *)GetWindowLongPtrW(draw->hwndItem,GWLP_USERDATA);
    if (!item) return;
    HDC dc=draw->hDC;
    RECT r=draw->rcItem;
    if (item->bg != CLR_INVALID) {
        HBRUSH brush=CreateSolidBrush(item->bg); FillRect(dc,&r,brush); DeleteObject(brush);
    }
    if (item->text_size) {
        wchar_t caption[256]; GetWindowTextW(draw->hwndItem,caption,256);
        HFONT font=font_at(item->text_size);
        HGDIOBJ old=SelectObject(dc,font);
        SetTextColor(dc,item->ink); SetBkMode(dc,TRANSPARENT);
        UINT flags=DT_VCENTER|DT_SINGLELINE|DT_NOPREFIX;
        if (draw->CtlType == ODT_BUTTON) flags |= DT_CENTER;
        else r.left += px(12);
        DrawTextW(dc,caption,-1,&r,flags);
        SelectObject(dc,old); DeleteObject(font);
    }
    if (draw->itemState & ODS_FOCUS) { InflateRect(&r,-3,-3); DrawFocusRect(dc,&r); }
}
static LRESULT CALLBACK events(HWND wnd,UINT msg,WPARAM wp,LPARAM lp) {
    switch(msg) {
        case WM_CREATE: frame=wnd; return 0;
        case WM_GETMINMAXINFO:
            ((MINMAXINFO *)lp)->ptMinTrackSize=(POINT){px(380),px(370)}; return 0;
        case WM_SIZE: if (wp != SIZE_MINIMIZED) render(); return 0;
        case WM_COMMAND:
            if (HIWORD(wp)==BN_CLICKED && LOWORD(wp)>0 && (LOWORD(wp)<100 || LOWORD(wp)>=1000)) {
                vela_action(LOWORD(wp)); render(); return 0;
            }
            break;
        case WM_CTLCOLOREDIT:
            SetTextColor((HDC)wp,edit_ink); SetBkColor((HDC)wp,edit_bg); return (LRESULT)edit_brush;
        case WM_DRAWITEM: draw_control((DRAWITEMSTRUCT *)lp); return TRUE;
        case WM_PAINT: {
            PAINTSTRUCT paint; HDC dc=BeginPaint(wnd,&paint);
            HBRUSH brush=CreateSolidBrush(backdrop); FillRect(dc,&paint.rcPaint,brush); DeleteObject(brush);
            HGDIOBJ pen=SelectObject(dc,GetStockObject(NULL_PEN));
            for (int i=0;i<sail_count;i++) {
                brush=CreateSolidBrush(sails[i].shade); HGDIOBJ old=SelectObject(dc,brush);
                Polygon(dc,sails[i].points,3); SelectObject(dc,old); DeleteObject(brush);
            }
            SelectObject(dc,pen); EndPaint(wnd,&paint); return 0;
        }
        case WM_DESTROY: PostQuitMessage(0); return 0;
    }
    return DefWindowProcW(wnd,msg,wp,lp);
}
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE previous,LPWSTR command,int show) {
    (void)previous; (void)command;
    SetProcessDPIAware();
    HDC dc=GetDC(NULL); scale_dpi=GetDeviceCaps(dc,LOGPIXELSX); ReleaseDC(NULL,dc);
    edit_font=font_at(16);
    WNDCLASSW wc={0}; wc.hInstance=instance; wc.lpfnWndProc=events; wc.lpszClassName=L"VelaMapanareDesktop";
    wc.hCursor=LoadCursorW(NULL,IDC_ARROW);
    if (!RegisterClassW(&wc)) return 1;
    vela_start();
    HWND wnd=CreateWindowExW(WS_EX_CONTROLPARENT,wc.lpszClassName,L"Vela",WS_OVERLAPPEDWINDOW|WS_CLIPCHILDREN,
        CW_USEDEFAULT,CW_USEDEFAULT,px(960),px(640),NULL,NULL,instance,NULL);
    if (!wnd) return 1;
    ShowWindow(wnd,show); UpdateWindow(wnd);
    MSG msg;
    while (GetMessageW(&msg,NULL,0,0)>0) {
        if (!IsDialogMessageW(wnd,&msg)) { TranslateMessage(&msg); DispatchMessageW(&msg); }
    }
    DeleteObject(edit_font); if (edit_brush) DeleteObject(edit_brush);
    return (int)msg.wParam;
}
