#include <stdint.h>

typedef int64_t Int;
typedef Int (*Element)(Int, Int, Int, Int, Int, Int, Int, Int, const char *, Int);
typedef Int (*Sail)(Int, Int, Int, Int, Int, Int, Int);
typedef Int (*Editor)(Int, Int, Int, Int, Int, Int, Int);
typedef Int (*Surface)(Int, Int, Int, Int, Int);
typedef Int (*Register)(Int, const char *, Int, const char *, Int);
static Element paint_element;
static Sail paint_sail;
static Editor paint_editor;
static Surface place_surface;
static Register register_app;
static Int slots[32] = {[20] = 1};

void vela_bind(Element element, Sail sail, Editor editor, Surface surface, Register registration) {
    paint_element = element;
    paint_sail = sail;
    paint_editor = editor;
    place_surface = surface;
    register_app = registration;
}
Int host_describe_app(Int id, Int role, const char *title, Int title_len, const char *binary, Int binary_len,
                      const char *wm_class, Int class_len, const char *url, Int url_len) {
    (void)role; (void)title; (void)title_len; (void)url; (void)url_len;
    return register_app(id, binary, binary_len, wm_class, class_len);
}
Int read_slot(Int key) { return key >= 0 && key < 32 ? slots[key] : 0; }
Int write_slot(Int key, Int value) { if (key >= 0 && key < 32) slots[key] = value; return 0; }
Int host_element(Int id, Int x, Int y, Int w, Int h, Int bg, Int ink, Int size, const char *label, Int len) {
    return paint_element(id, x, y, w, h, bg, ink, size, label, len);
}
Int sail(Int ax, Int ay, Int bx, Int by, Int cx, Int cy, Int color) {
    return paint_sail(ax, ay, bx, by, cx, cy, color);
}
Int editor(Int id, Int x, Int y, Int w, Int h, Int bg, Int ink) {
    return paint_editor(id, x, y, w, h, bg, ink);
}
Int app_surface(Int id, Int x, Int y, Int w, Int h) { return place_surface(id, x, y, w, h); }
// The Linux host advertises managed native windows. No external URL action is needed.
Int host_open_url(const char *url, Int len) { (void)url; (void)len; return -1; }
