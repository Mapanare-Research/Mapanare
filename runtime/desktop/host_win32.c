// Win32 host for the desktop::window Mapanare module.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include "mapanare_core.h"

static HWND window_handle;
static HWND controls[256];

static wchar_t *utf8_to_wide(MnString text) {
    if (!text.data || text.len > INT_MAX) return NULL;
    int chars = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS,
                                    text.data, (int)text.len, NULL, 0);
    if (chars <= 0) return NULL;
    wchar_t *result = (wchar_t *)calloc((size_t)chars + 1, sizeof(wchar_t));
    if (!result) return NULL;
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS,
                            text.data, (int)text.len, result, chars) != chars) {
        free(result);
        return NULL;
    }
    return result;
}

static LRESULT CALLBACK window_proc(HWND hwnd, UINT message, WPARAM wparam, LPARAM lparam) {
    (void)lparam;
    if (message == WM_COMMAND && HIWORD(wparam) == BN_CLICKED) {
        PostMessageW(hwnd, WM_APP + 1, LOWORD(wparam), 0);
        return 0;
    }
    if (message == WM_DESTROY) {
        window_handle = NULL;
        memset(controls, 0, sizeof(controls));
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, message, wparam, lparam);
}

int64_t mn_window_open(MnString title, int64_t width, int64_t height) {
    if (window_handle || width < 1 || height < 1 || width > INT_MAX || height > INT_MAX)
        return 0;
    HINSTANCE instance = GetModuleHandleW(NULL);
    WNDCLASSW cls = {0};
    cls.lpfnWndProc = window_proc;
    cls.hInstance = instance;
    cls.lpszClassName = L"MapanareDesktopWindow";
    cls.hCursor = LoadCursorW(NULL, MAKEINTRESOURCEW(32512));
    cls.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    if (!RegisterClassW(&cls) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS)
        return 0;
    wchar_t *wide_title = utf8_to_wide(title);
    if (!wide_title) return 0;
    window_handle = CreateWindowExW(0, cls.lpszClassName, wide_title,
                                    WS_OVERLAPPEDWINDOW, CW_USEDEFAULT, CW_USEDEFAULT,
                                    (int)width, (int)height, NULL, NULL, instance, NULL);
    free(wide_title);
    if (!window_handle) return 0;
    ShowWindow(window_handle, SW_SHOW);
    UpdateWindow(window_handle);
    return 1;
}

static int64_t add_control(int64_t id, MnString text,
                           int64_t x, int64_t y, int64_t width, int64_t height,
                           const wchar_t *class_name, DWORD style) {
    if (!window_handle || id < 0 || id >= 256 || controls[id] ||
        x < 0 || y < 0 || width < 1 || height < 1 ||
        x > INT_MAX || y > INT_MAX || width > INT_MAX || height > INT_MAX)
        return 0;
    wchar_t *wide_text = utf8_to_wide(text);
    if (!wide_text) return 0;
    HWND control = CreateWindowExW(0, class_name, wide_text,
                                    WS_CHILD | WS_VISIBLE | style,
                                    (int)x, (int)y, (int)width, (int)height,
                                    window_handle, (HMENU)(intptr_t)id,
                                    GetModuleHandleW(NULL), NULL);
    free(wide_text);
    if (!control) return 0;
    controls[id] = control;
    return 1;
}

int64_t mn_window_add_label(int64_t id, MnString text,
                            int64_t x, int64_t y, int64_t width, int64_t height) {
    return add_control(id, text, x, y, width, height,
                       L"STATIC", SS_RIGHT | SS_CENTERIMAGE);
}

int64_t mn_window_add_button(int64_t id, MnString text,
                             int64_t x, int64_t y, int64_t width, int64_t height) {
    return add_control(id, text, x, y, width, height,
                       L"BUTTON", BS_PUSHBUTTON | WS_TABSTOP);
}

int64_t mn_window_set_text(int64_t id, MnString text) {
    if (id < 0 || id >= 256 || !controls[id]) return 0;
    wchar_t *wide_text = utf8_to_wide(text);
    if (!wide_text) return 0;
    BOOL ok = SetWindowTextW(controls[id], wide_text);
    free(wide_text);
    return ok ? 1 : 0;
}

int64_t mn_window_next_event(void) {
    MSG message;
    while (GetMessageW(&message, NULL, 0, 0) > 0) {
        if (message.message == WM_APP + 1) return (int64_t)message.wParam;
        // Keep keyboard events outside the 0..255 control-ID range.
        if (message.message == WM_KEYDOWN) {
            if (message.wParam == VK_BACK) return 1024 + 8;
            if (message.wParam == VK_RETURN) return 1024 + 13;
            if (message.wParam == VK_ESCAPE) return 1024 + 27;
        }
        if (message.message == WM_CHAR &&
            message.wParam >= 32 && message.wParam <= 126)
            return 1024 + (int64_t)message.wParam;
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return -1;
}
